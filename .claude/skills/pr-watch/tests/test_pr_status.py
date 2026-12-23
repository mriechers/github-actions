import contextlib
import io
import json
import os
import subprocess
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

import pr_record  # noqa: E402
import pr_status  # noqa: E402

HEAD = "abcdef1234567890abcdef1234567890abcdef12"
OLD = "1" * 40


def record(sha=HEAD, outcome="approved", role="primary", at="2026-12-22T10:00:00Z"):
    return pr_record.serialize({
        "kind": "review", "id": f"rvw-{sha[:7]}-{at}", "request_id": "req-1",
        "role": role, "reviewer": "x", "dispatched_sha": sha, "reviewed_sha": sha,
        "outcome": outcome, "findings": [], "reviewed_at": at})


def request():
    return pr_record.serialize({
        "kind": "request", "id": "req-9", "trigger": "manual", "head_sha": HEAD,
        "requested_at": "2026-12-22T12:00:00Z", "selected_role": "primary"})


def run(name="tests", conclusion="SUCCESS", status="COMPLETED",
        event="pull_request", at="2026-12-22T10:00:00Z"):
    return {"__typename": "CheckRun", "name": name, "status": status,
            "conclusion": conclusion, "startedAt": at,
            "checkSuite": {"workflowRun": {"event": event, "workflow": {"name": "CI"}}}}


def pr(**changes):
    """A PR that is ready; each test breaks one thing."""
    base = {"state": "OPEN", "isDraft": False, "mergeable": "MERGEABLE",
            "mergeStateStatus": "CLEAN",
            "headRefOid": HEAD, "labels": ["review:approved"], "comments": [],
            "reviews": [{"body": record(), "submittedAt": "2026-12-22T10:00:00Z",
                         "state": "APPROVED", "commit": {"oid": HEAD}}],
            "checks": [run()]}
    base.update(changes)
    return base


def comment(body, at="2026-12-22T10:00:00Z"):
    return {"body": body, "createdAt": at}


class TestReady(unittest.TestCase):
    def blocked(self, needle, **changes):
        result = pr_status.evaluate(pr(**changes))
        self.assertFalse(result["ready"])
        self.assertTrue(any(needle in b for b in result["blocking"]), result["blocking"])
        return result

    def test_ready(self):
        result = pr_status.evaluate(pr())
        self.assertTrue(result["ready"], result["blocking"])

    def test_approved_with_red_ci(self):
        r = self.blocked("tests", checks=[run(conclusion="FAILURE")])
        self.assertEqual(r["label"], "review:approved")

    def test_approved_but_commits_landed_after(self):
        r = self.blocked("after the review", headRefOid=OLD)
        self.assertIn("fresh review", r["next"])

    def test_approved_with_no_record_of_the_commit(self):
        self.blocked("which commit", reviews=[])

    def test_label_and_newest_record_disagree(self):
        self.blocked("review:blocker", reviews=[
            {"body": record(outcome="blocker"), "submittedAt": "2026-12-22T10:00:00Z",
             "state": "CHANGES_REQUESTED", "commit": {"oid": HEAD}}])

    def test_draft_conflict_unknown_and_merged(self):
        self.blocked("draft", isDraft=True)
        self.blocked("conflict", mergeable="CONFLICTING")
        self.blocked("mergeability", mergeable="UNKNOWN")
        self.blocked("merged", state="MERGED")

    def test_branch_behind_a_base_that_must_be_current(self):
        r = self.blocked("behind", mergeStateStatus="BEHIND")
        self.assertIn("update the branch", r["next"])

    def test_a_finding_outranks_updating_the_branch(self):
        r = self.blocked("behind", mergeStateStatus="BEHIND", labels=["review:nits"],
                         reviews=[], comments=[comment(record(outcome="nits"))])
        self.assertIn("/ship-pr", r["next"])

    def test_two_review_labels_is_no_verdict(self):
        r = self.blocked("more than one", labels=["review:approved", "review:nits"])
        self.assertIsNone(r["label"])

    def test_retired_ship_ready_means_nothing(self):
        self.blocked("no review label", labels=["ship:ready"])

    def test_no_checks_is_not_green(self):
        self.blocked("no checks", checks=[])
        self.blocked("no checks", checks=[run(conclusion="SKIPPED")])

    def test_truncated_checks_are_not_green(self):
        self.blocked("unreadable", checks_truncated=True)


class TestNextStep(unittest.TestCase):
    def step(self, **changes):
        return pr_status.evaluate(pr(**changes))["next"]

    def test_inconclusive_is_not_sent_to_ship_pr(self):
        text = self.step(labels=["review:inconclusive"],
                         reviews=[], comments=[comment(record(outcome="inconclusive"))])
        self.assertIn("nobody has read", text)
        self.assertNotIn("ship-pr", text)

    def test_each_verdict(self):
        nits = [comment(record(outcome="nits"))]
        self.assertIn("/ship-pr", self.step(labels=["review:nits"], reviews=[], comments=nits))
        self.assertIn("working session", self.step(
            labels=["review:blocker"], reviews=[],
            comments=[comment(record(outcome="blocker"))]))
        self.assertIn("wait", self.step(labels=["review:re-review"]))
        self.assertIn("request a review", self.step(labels=[], reviews=[]))

    def test_record_without_a_label_still_counts(self):
        self.assertIn("/ship-pr", self.step(
            labels=[], reviews=[], comments=[comment(record(outcome="nits"))]))


class TestCoverage(unittest.TestCase):
    def cover(self, **changes):
        base = {"comments": [], "reviews": []}
        base.update(changes)
        return pr_status.coverage(pr(**base))[0]

    def test_v1_in_a_comment_or_a_formal_review(self):
        self.assertEqual(self.cover(comments=[comment(record())]), "current")
        self.assertEqual(self.cover(reviews=[
            {"body": record(), "submittedAt": "2026-12-22T10:00:00Z",
             "state": "COMMENTED", "commit": {"oid": HEAD}}]), "current")

    def test_abbreviated_uppercase_marker(self):
        self.assertEqual(self.cover(
            comments=[comment(f"<!-- pr-watch: sha={HEAD[:7].upper()} -->")]), "current")

    def test_v1_beats_a_stale_legacy_marker(self):
        self.assertEqual(self.cover(comments=[
            comment(record()), comment(f"<!-- pr-watch: sha={OLD} -->")]), "current")

    def test_bare_request_does_not_hide_a_legacy_verdict(self):
        self.assertEqual(self.cover(comments=[
            comment(f"<!-- pr-watch: sha={HEAD} -->"), comment(request())]), "current")

    def test_newest_record_wins(self):
        self.assertEqual(self.cover(comments=[
            comment(record(sha=OLD, at="2026-12-20T10:00:00Z")),
            comment(record(at="2026-12-22T10:00:00Z"))]), "current")

    def test_advisory_review_covers_nothing(self):
        self.assertEqual(self.cover(comments=[comment(record(role="advisory"))]), "unknown")

    def test_plain_comment_review_covers_nothing(self):
        # Replying to an inline thread creates a COMMENTED review at the head.
        self.assertEqual(self.cover(reviews=[
            {"body": "", "submittedAt": "2026-12-22T10:00:00Z",
             "state": "COMMENTED", "commit": {"oid": HEAD}}]), "unknown")


class TestChecks(unittest.TestCase):
    def ci(self, *checks):
        return pr_status.ci_state(checks)[0]

    def test_a_rerun_replaces_the_failure(self):
        self.assertEqual(self.ci(
            run(conclusion="FAILURE", at="2026-12-22T10:00:00Z"),
            run(at="2026-12-22T11:00:00Z")), "green")

    def test_passing_pr_run_does_not_hide_a_failing_push_run(self):
        self.assertEqual(self.ci(
            run(conclusion="FAILURE", event="push", at="2026-12-22T10:00:00Z"),
            run(at="2026-12-22T11:00:00Z")), "failing-unattributed")

    def test_later_skip_does_not_hide_a_failure(self):
        self.assertEqual(self.ci(
            run(conclusion="FAILURE", at="2026-12-22T10:00:00Z"),
            run(conclusion="SKIPPED", at="2026-12-22T11:00:00Z")),
            "failing-unattributed")

    def test_running(self):
        self.assertEqual(self.ci(run(conclusion=None, status="IN_PROGRESS")), "unavailable")

    def test_status_contexts(self):
        ctx = {"__typename": "StatusContext", "context": "ci/x", "createdAt": ""}
        self.assertEqual(self.ci({**ctx, "state": "SUCCESS"}), "green")
        self.assertEqual(self.ci({**ctx, "state": "PENDING"}), "unavailable")
        self.assertEqual(self.ci({**ctx, "state": "ERROR"}), "failing-unattributed")

    def test_the_verdict_check_is_not_ci(self):
        self.assertEqual(self.ci(
            run(), run(name=pr_status.VERDICT_CHECK, conclusion="FAILURE")), "green")


class TestCli(unittest.TestCase):
    def test_unreadable_pr_is_reported_and_exits_one(self):
        err = subprocess.CalledProcessError(1, "gh", stderr="gh: nope\n")
        out = io.StringIO()
        with mock.patch("pr_status._gh", side_effect=err), contextlib.redirect_stdout(out):
            self.assertEqual(pr_status.main(["o/r#1", "--json"]), 1)
        self.assertEqual(json.loads(out.getvalue())[0]["error"], "gh: nope")

    def test_search_failure_is_not_an_empty_list(self):
        err = subprocess.CalledProcessError(1, "gh", stderr="gh: nope\n")
        with mock.patch("pr_status._gh", side_effect=err), \
             contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(pr_status.main(["--mine"]), 1)

    def test_mine_is_paged_and_skips_archived(self):
        with mock.patch("pr_status._gh", return_value="o/r#1\no/r#2\n") as gh:
            self.assertEqual(pr_status.my_open_prs(None), ["o/r#1", "o/r#2"])
        self.assertIn("--paginate", gh.call_args[0][0])
        self.assertIn("archived:false", " ".join(gh.call_args[0][0]))


if __name__ == "__main__":
    unittest.main()
