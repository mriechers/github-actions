#!/usr/bin/env python3
"""Where does a pull request stand? Read-only, Python stdlib only.

The one reader of review state. /start, /wrap-up and /ship-pr all call this
instead of each keeping its own label table and freshness rule, which is how
they came to disagree.

    pr_status.py owner/repo#12 [owner/repo#13 ...]
    pr_status.py --mine [--repo owner/repo] [--json]

Three facts per PR, reported separately because none implies another:

  label     the `review:*` label (names are defined in pr_label.py)
  coverage  does the newest review cover the current head commit?
            current | stale | unknown (nothing says which commit was read)
  ci        pr_record.classify_ci over the head commit's checks

READY means review:approved + coverage current + ci green, on an open,
non-draft PR with no merge conflict, whose branch is up to date if the repo
requires that. A green `claude-review` check is not a
verdict: it says the review job ran.

Exit codes: 0 = every PR was read; 1 = at least one could not be.
"""

import argparse
import json
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from typing import Dict, List, Optional, Sequence, Tuple

import pr_label
import pr_record

# Restates the verdict (red on a blocker), so counting it as CI would report
# one fact twice.
VERDICT_CHECK = "Claude autonomous review"
OUTCOME_LABEL = {
    "approved": "review:approved", "nits": "review:nits",
    "blocker": "review:blocker", "inconclusive": "review:inconclusive",
}
REF_RE = re.compile(r"^([\w.-]+)/([\w.-]+)#(\d+)$")
WORKERS = 8

QUERY = """
query($owner:String!,$name:String!,$n:Int!){ repository(owner:$owner,name:$name){
  pullRequest(number:$n){
    number title url state isDraft mergeable mergeStateStatus createdAt updatedAt headRefOid
    labels(first:50){nodes{name}}
    comments(last:60){nodes{body createdAt}}
    reviews(last:40){nodes{body submittedAt state commit{oid}}}
    commits(last:1){nodes{commit{statusCheckRollup{contexts(first:100){
      pageInfo{hasNextPage}
      nodes{ __typename
        ... on CheckRun{name status conclusion startedAt
          checkSuite{workflowRun{event workflow{name}}}}
        ... on StatusContext{context state createdAt} }}}}}}
}}}"""

RETRIGGER = "remove the claude-review label, then add it back"


def _gh(args: List[str]) -> str:
    return subprocess.run(["gh", *args], capture_output=True, text=True,
                          check=True, timeout=60).stdout


def review_label(labels: Sequence[str]) -> Tuple[Optional[str], Optional[str]]:
    """(label, problem). Two verdicts at once is no verdict."""
    found = sorted(n for n in labels if n.startswith("review:"))
    if not found:
        return None, None
    if len(found) > 1:
        return None, "more than one review label: " + ", ".join(found)
    if found[0] not in pr_label.REVIEW_STATES:
        return None, f"unrecognized review label: {found[0]}"
    return found[0], None


def coverage(pr: Dict) -> Tuple[str, Optional[str]]:
    """(current|stale|unknown, outcome of the newest review record).

    Prefers v1 records, then legacy markers, then a formal approve or
    changes-requested review. Reviewers post in comments and in formal review
    bodies, so both are read. Markers may abbreviate the SHA: compare prefixes.
    """
    head = pr["headRefOid"].lower()
    posts = sorted(
        [(c.get("createdAt") or "", c.get("body") or "") for c in pr["comments"]]
        + [(r.get("submittedAt") or "", r.get("body") or "") for r in pr["reviews"]],
        key=lambda p: p[0])
    bodies = [body for _, body in posts]

    records, _ = pr_record.parse_records(bodies)
    reviews = [r for r in pr_record.of_kind(records, "review")
               if r["role"] in pr_record.VERDICT_ROLES]
    if reviews:
        newest = reviews[-1]
        sha = str(newest["reviewed_sha"]).lower()
        fresh = len(sha) >= 7 and head.startswith(sha)
        return ("current" if fresh else "stale"), newest["outcome"]

    legacy = pr_record.legacy_reviewed_shas(bodies)
    if legacy:
        return ("current" if head.startswith(legacy[-1].lower()) else "stale"), None

    formal = [r for r in pr["reviews"]
              if r.get("state") in ("APPROVED", "CHANGES_REQUESTED") and r.get("commit")]
    if formal:
        newest = max(formal, key=lambda r: r.get("submittedAt") or "")
        return ("current" if newest["commit"]["oid"].lower() == head else "stale"), None
    return "unknown", None


def current_checks(contexts: Sequence[Dict]) -> List[Dict]:
    """The checks that still count, in classify_ci's shape.

    A re-run replaces its predecessor, but only within the same workflow AND
    event: a passing pull_request run must not hide a failing push run of the
    same name. A skipped run never replaces one that did something.
    """
    latest: Dict[Tuple, Tuple[Tuple, Dict]] = {}
    for c in contexts:
        if c.get("__typename") == "StatusContext":
            state = (c.get("state") or "").upper()
            pending = state in ("PENDING", "EXPECTED")
            check = {"name": c.get("context"),
                     "status": "IN_PROGRESS" if pending else "COMPLETED",
                     "conclusion": None if pending else state}
            key, when = ("status", check["name"]), c.get("createdAt") or ""
        else:
            if c.get("name") == VERDICT_CHECK:
                continue
            run = (c.get("checkSuite") or {}).get("workflowRun") or {}
            check = {"name": c.get("name"), "status": c.get("status"),
                     "conclusion": c.get("conclusion")}
            key = (c.get("name"), (run.get("workflow") or {}).get("name"),
                   run.get("event"))
            when = c.get("startedAt") or ""
        rank = ((check["conclusion"] or "").upper() != "SKIPPED", when)
        if key not in latest or rank >= latest[key][0]:
            latest[key] = (rank, check)
    return [check for _, check in latest.values()]


def ci_state(contexts: Optional[Sequence[Dict]], truncated: bool = False
             ) -> Tuple[str, List[str]]:
    """(state, failing check names). All-skipped is absent, never green."""
    if truncated:
        return "unavailable", []
    checks = [c for c in current_checks(contexts or [])
              if (c["conclusion"] or "").upper() != "SKIPPED"]
    failing = sorted({c["name"] for c in checks if (c["conclusion"] or "").lower()
                      not in ("", "success", "neutral")})
    return pr_record.classify_ci(checks), failing


def evaluate(pr: Dict) -> Dict:
    """Combine the facts. `pr` has labels as names and flat node lists."""
    label, label_problem = review_label(pr["labels"])
    covers, outcome = coverage(pr)
    ci, failing = ci_state(pr["checks"], pr.get("checks_truncated", False))
    blocking: List[str] = []
    if pr["state"] != "OPEN":
        blocking.append(f"PR is {pr['state'].lower()}")
    if pr["isDraft"]:
        blocking.append("draft")
    if pr["mergeable"] == "CONFLICTING":
        blocking.append("merge conflict")
    elif pr["mergeable"] != "MERGEABLE" and pr["state"] == "OPEN":
        blocking.append("GitHub has not worked out mergeability yet")
    # GitHub reports BEHIND only where the repo requires an up-to-date branch.
    behind = pr["mergeStateStatus"] == "BEHIND"
    if behind:
        blocking.append("branch is behind its base, and this repo requires it up to date")
    if label_problem:
        blocking.append(label_problem)
    elif label != "review:approved":
        blocking.append(label or "no review label")
    if covers == "stale":
        blocking.append("commits landed after the review")
    elif covers == "unknown":
        blocking.append("no record of which commit was reviewed")
    expected = OUTCOME_LABEL.get(outcome or "")
    if label == "review:approved" and expected and expected != label:
        blocking.append(f"newest review record says {expected}")
    if ci != "green":
        blocking.append("no checks have run" if ci == "absent" else
                        "checks failing: " + ", ".join(failing) if failing else
                        "checks still running or unreadable")
    result = {
        "label": label, "coverage": covers, "record_outcome": outcome, "ci": ci,
        "failing_checks": failing, "claude_fix": "claude-fix" in pr["labels"],
        "behind": behind, "ready": not blocking, "blocking": blocking,
    }
    result["next"] = next_step(pr, result)
    return result


def next_step(pr: Dict, s: Dict) -> str:
    """The one mapping from state to action."""
    if pr["state"] != "OPEN":
        return "nothing: already " + pr["state"].lower()
    if s["ready"]:
        return "ready for a human to merge"
    if pr["isDraft"]:
        return "finish the draft; the label still requests a review of it"
    if s["claude_fix"]:
        return "run /ship-pr (claude-fix)"
    if s["label"] in ("review:new", "review:re-review"):
        return f"wait for the reviewer; if nothing is running, {RETRIGGER}"
    if s["label"] is None and s["record_outcome"] is None:
        return f"request a review: {RETRIGGER}"
    if s["coverage"] == "stale":
        return f"request a fresh review: {RETRIGGER}"
    if s["label"] == "review:inconclusive" or (
            s["label"] is None and s["record_outcome"] == "inconclusive"):
        return (f"nobody has read this change. Retry once ({RETRIGGER}); if it is "
                "inconclusive again, use a local reviewer. There is nothing to fix yet")
    state = s["label"] or OUTCOME_LABEL[s["record_outcome"]]
    if state == "review:blocker":
        return "needs a working session on the findings"
    if state == "review:nits":
        return "run /ship-pr to resolve the minor findings"
    if s["label"] is None:
        return f"the verdict label is missing: {RETRIGGER}"
    if s["coverage"] == "unknown":
        return f"confirm what was reviewed, or {RETRIGGER}"
    if s["behind"]:
        return ("update the branch (gh pr update-branch), then request a fresh "
                f"review: {RETRIGGER}")
    return "approved; clear what blocks the merge"


def fetch(ref: str) -> Dict:
    match = REF_RE.match(ref)
    if not match:
        raise ValueError(f"expected owner/repo#number, got {ref!r}")
    owner, name, number = match.groups()
    raw = json.loads(_gh(["api", "graphql", "-f", f"query={QUERY}",
                          "-f", f"owner={owner}", "-f", f"name={name}",
                          "-F", f"n={number}"]))
    pr = raw["data"]["repository"]["pullRequest"]
    pr["labels"] = [n["name"] for n in pr["labels"]["nodes"]]
    pr["comments"] = pr["comments"]["nodes"]
    pr["reviews"] = pr["reviews"]["nodes"]
    commits = pr.pop("commits")["nodes"]
    rollup = commits[0]["commit"]["statusCheckRollup"] if commits else None
    contexts = (rollup or {}).get("contexts") or {}
    pr["checks"] = contexts.get("nodes") or []
    pr["checks_truncated"] = bool(
        (contexts.get("pageInfo") or {}).get("hasNextPage"))
    return pr


def report(ref: str) -> Dict:
    try:
        pr = fetch(ref)
        return {"ref": ref, "title": pr["title"], "url": pr["url"],
                "created": pr["createdAt"], "updated": pr["updatedAt"],
                **evaluate(pr)}
    except subprocess.CalledProcessError as exc:
        lines = (exc.stderr or "").strip().splitlines()
        return {"ref": ref, "error": lines[0] if lines else "gh failed"}
    except (ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as exc:
        return {"ref": ref, "error": f"{type(exc).__name__}: {exc}"}


def my_open_prs(repo: Optional[str]) -> List[str]:
    """Every open PR you authored, archived repos excluded. Paged: a single
    capped search drops the remainder without saying so."""
    query = "is:pr is:open archived:false author:@me" + (f" repo:{repo}" if repo else "")
    out = _gh(["api", "-X", "GET", "search/issues", "--paginate",
               "-f", f"q={query}", "-F", "per_page=100", "--jq",
               '.items[] | "\\(.repository_url | split("/") | .[-2:] | join("/"))#\\(.number)"'])
    return out.split()


def render(rows: Sequence[Dict]) -> str:
    """Grouped under the labels' own names."""
    groups: Dict[str, List[Dict]] = {}
    for row in rows:
        key = "could not be read" if "error" in row else row["label"] or "no review label"
        groups.setdefault(key, []).append(row)
    order = ["review:approved", "review:nits", "review:blocker",
             "review:inconclusive", "review:re-review", "review:new"]
    lines: List[str] = []
    for key in order + sorted(set(groups) - set(order)):
        if key not in groups:
            continue
        lines.append(f"{key} ({len(groups[key])})")
        for row in groups[key]:
            if "error" in row:
                lines.append(f"  {row['ref']}  {row['error']}")
                continue
            lines.append(f"  {row['ref']}  {row['title'][:70]}")
            detail = "READY" if row["ready"] else "; ".join(
                b for b in row["blocking"] if b != key)
            lines.append(f"      {detail + ' -> ' if detail else ''}{row['next']}")
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Where does a pull request stand?")
    ap.add_argument("refs", nargs="*", metavar="owner/repo#N")
    ap.add_argument("--mine", action="store_true", help="every open PR you authored")
    ap.add_argument("--repo", help="with --mine, only this owner/repo")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    if args.mine == bool(args.refs):
        ap.error("give PR references or --mine, not both")
    if args.repo and not args.mine:
        ap.error("--repo only applies to --mine")
    try:
        refs = my_open_prs(args.repo) if args.mine else args.refs
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        sys.stderr.write(f"could not list your PRs: {getattr(exc, 'stderr', '') or exc}\n")
        return 1
    with ThreadPoolExecutor(WORKERS) as pool:
        rows = list(pool.map(report, refs))
    if args.json:
        print(json.dumps(rows, indent=2))
    else:
        print(render(rows) if rows else "no open PRs")
    return 1 if any("error" in r for r in rows) else 0


if __name__ == "__main__":
    sys.exit(main())
