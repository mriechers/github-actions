"""Unit tests for audit_ci.py: the categorizer, the remote parser and the
bucketing. No network and no gh: every input is built in the test."""

import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

import audit_ci  # noqa: E402


def workflow(repo, name, passed=0, failed=0, other=0, category=None):
    w = audit_ci.Workflow(repo=repo, id=1, name=name, path="", state="active")
    w.category = category or audit_ci.categorize(name)
    w.runs_pass, w.runs_fail, w.runs_other = passed, failed, other
    w.runs_total = passed + failed + other
    decided = passed + failed
    w.pass_rate = (passed / decided) if decided else None
    return w


class Categorize(unittest.TestCase):
    def test_known_tools_land_in_their_category(self):
        cases = {
            "gitleaks": "secrets-scan",
            "CodeQL": "security",
            "Ruff lint": "lint",
            "mypy": "typecheck",
            "pytest": "test",
            "Build": "build",
            "Deploy to production": "deploy",
        }
        for name, want in cases.items():
            self.assertEqual(audit_ci.categorize(name), want, name)

    def test_first_match_wins(self):
        # "secret scan" also contains nothing later rules want, but a name
        # that hits two rules must take the earlier one.
        self.assertEqual(audit_ci.categorize("gitleaks test"), "secrets-scan")

    def test_path_is_searched_too(self):
        self.assertEqual(
            audit_ci.categorize("Checks", ".github/workflows/shellcheck.yml"), "lint"
        )

    def test_unknown_is_other(self):
        self.assertEqual(audit_ci.categorize("Nightly sync"), "other")


class RemoteParsing(unittest.TestCase):
    def remote(self, url):
        with tempfile.TemporaryDirectory() as d:
            subprocess.check_call(["git", "init", "-q", d])
            subprocess.check_call(["git", "-C", d, "remote", "add", "origin", url])
            return audit_ci._git_remote_nwo(d)

    def test_ssh_and_https_forms(self):
        self.assertEqual(self.remote("git@github.com:octo-org/example.git"), "octo-org/example")
        self.assertEqual(self.remote("https://github.com/octo-org/example"), "octo-org/example")

    def test_non_github_remote_is_skipped(self):
        self.assertIsNone(self.remote("https://gitlab.com/octo-org/example.git"))

    def test_folder_without_remote_is_skipped(self):
        with tempfile.TemporaryDirectory() as d:
            subprocess.check_call(["git", "init", "-q", d])
            self.assertIsNone(audit_ci._git_remote_nwo(d))


class AuditRepo(unittest.TestCase):
    """A failed GitHub lookup must be marked, never returned as an empty audit."""

    def run_with(self, answers):
        calls = iter(answers)
        original = audit_ci.gh_json
        audit_ci.gh_json = lambda args, default=None: next(calls)
        try:
            return audit_ci.audit_repo("o/x")
        finally:
            audit_ci.gh_json = original

    def test_failed_repo_lookup_is_unreachable(self):
        self.assertEqual(self.run_with([None]).error, "unreachable")

    def test_failed_workflow_lookup_is_unreachable(self):
        self.assertEqual(self.run_with([{"archived": False}, None]).error, "unreachable")

    def test_archived_is_still_archived(self):
        self.assertEqual(self.run_with([{"archived": True}]).error, "archived")

    def test_failed_runs_lookup_is_flagged_on_the_workflow(self):
        wf = {"id": 7, "name": "pytest", "path": ".github/workflows/t.yml", "state": "active"}
        audit = self.run_with([{"archived": False}, [wf], None])
        self.assertIsNone(audit.error)
        self.assertTrue(audit.workflows[0].runs_error)
        self.assertEqual(audit.workflows[0].runs_total, 0)

    def test_empty_run_history_is_not_an_error(self):
        wf = {"id": 7, "name": "pytest", "path": ".github/workflows/t.yml", "state": "active"}
        audit = self.run_with([{"archived": False}, [wf], []])
        self.assertFalse(audit.workflows[0].runs_error)

    def test_repo_with_no_workflows_has_no_error(self):
        audit = self.run_with([{"archived": False}, []])
        self.assertIsNone(audit.error)
        self.assertEqual(audit.workflows, [])


class Analyze(unittest.TestCase):
    def audits(self):
        a = audit_ci.RepoAudit(repo="o/a", workflows=[workflow("o/a", "pytest", passed=6)])
        b = audit_ci.RepoAudit(repo="o/b", workflows=[workflow("o/b", "pytest", passed=3, failed=3)])
        c = audit_ci.RepoAudit(
            repo="o/c",
            workflows=[
                workflow("o/c", "pytest", failed=5),
                workflow("o/c", "Deploy", passed=0),
            ],
        )
        none = audit_ci.RepoAudit(repo="o/none")
        old = audit_ci.RepoAudit(repo="o/old", error="archived")
        return [a, b, c, none, old]

    def test_counts(self):
        r = audit_ci.analyze(self.audits())
        self.assertEqual(r["total_repos"], 5)
        self.assertEqual(r["active_repos"], 4)
        self.assertEqual(r["repos_archived"], ["o/old"])
        self.assertEqual(r["repos_no_ci"], ["o/none"])
        self.assertEqual(r["repos_with_ci"], 3)
        self.assertEqual(r["repos_unreachable"], [])

    def test_unreadable_run_history_is_not_inactive(self):
        w = workflow("o/z", "pytest")
        w.runs_error = True
        r = audit_ci.analyze([audit_ci.RepoAudit(repo="o/z", workflows=[w])])
        self.assertEqual(r["runs_unreadable"], [w])
        self.assertEqual(r["suspicious_inactive"], [])
        self.assertEqual(r["categories"], {"test": ["o/z"]})

    def test_unreachable_repo_is_not_counted_as_no_ci(self):
        gone = audit_ci.RepoAudit(repo="o/gone", error="unreachable")
        r = audit_ci.analyze(self.audits() + [gone])
        self.assertEqual(r["repos_unreachable"], ["o/gone"])
        self.assertEqual(r["repos_no_ci"], ["o/none"])
        self.assertEqual(r["total_repos"], 6)
        self.assertEqual(r["active_repos"], 4)
        self.assertEqual(r["repos_with_ci"], 3)

    def test_universal_needs_three_repos(self):
        r = audit_ci.analyze(self.audits())
        self.assertEqual(r["universal"], [("test", ["o/a", "o/b", "o/c"])])

    def test_unique_is_one_repo(self):
        r = audit_ci.analyze(self.audits())
        self.assertEqual([(c, repo) for c, repo, _ in r["unique"]], [("deploy", "o/c")])

    def test_suspicious_buckets(self):
        r = audit_ci.analyze(self.audits())
        self.assertEqual([w.repo for w in r["suspicious_always_pass"]], ["o/a"])
        self.assertEqual([w.repo for w in r["suspicious_always_fail"]], ["o/c"])
        self.assertEqual([w.name for w in r["suspicious_inactive"]], ["Deploy"])

    def test_fewer_than_five_decided_runs_is_not_suspicious(self):
        a = audit_ci.RepoAudit(repo="o/a", workflows=[workflow("o/a", "pytest", passed=4)])
        r = audit_ci.analyze([a])
        self.assertEqual(r["suspicious_always_pass"], [])

    def test_expected_always_pass_is_exempt(self):
        a = audit_ci.RepoAudit(
            repo="o/a", workflows=[workflow("o/a", "Dependabot Updates", passed=9)]
        )
        r = audit_ci.analyze([a])
        self.assertEqual(r["suspicious_always_pass"], [])


if __name__ == "__main__":
    unittest.main()
