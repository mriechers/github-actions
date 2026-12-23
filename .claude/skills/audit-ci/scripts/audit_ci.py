#!/usr/bin/env python3
"""
audit-ci — survey CI workflows across all GitHub-connected repos in ~/Developer/.

Discovers every repo, lists its workflows, computes pass rates from recent runs,
categorizes each workflow into a purpose bucket, and prints three actionable
buckets: universal candidates, unique outliers, and suspicious checks.

Usage:
    audit_ci.py                       # console report
    audit_ci.py --json                # JSON dump (for follow-up tooling)
    audit_ci.py --md <path>           # also write a markdown report
    audit_ci.py --repo <owner/repo>   # scope to one repo (debugging)
    audit_ci.py --runs <N>            # number of recent runs to sample (default 30)

Requires: gh CLI authenticated with `repo` + `workflow` scopes.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field, asdict
from typing import Optional


# ---- repo discovery ----

SKIP_DIR_NAMES = {".worktrees", "node_modules", ".venv", "venv", "__pycache__",
                  ".pytest_cache", "plugins", "cache", "dist", "build", ".next",
                  ".git", "Backups"}

def discover_repos(max_depth: int = 4) -> list[str]:
    """Return unique owner/repo strings for every GitHub-connected repo under
    ~/Developer/. Walks up to `max_depth` levels deep so nested layouts (a
    workspace folder of sibling repos, or a repo with submodules) are all picked
    up. Symlinked folders are followed."""
    home = os.path.expanduser("~")
    dev_root = os.path.join(home, "Developer")
    if not os.path.isdir(dev_root):
        return []

    candidates: list[str] = []

    def walk(path: str, depth: int):
        if depth > max_depth:
            return
        # If this dir is itself a repo, record it — but KEEP walking subdirs,
        # because a meta-repo can contain nested submodules or workspace
        # members that are themselves separate repos.
        git_marker = os.path.join(path, ".git")
        if os.path.isdir(git_marker) or os.path.isfile(git_marker):
            nwo = _git_remote_nwo(path)
            if nwo:
                candidates.append(nwo)
            # fall through and continue walking subdirs
        try:
            entries = os.listdir(path)
        except (PermissionError, OSError):
            return
        for entry in sorted(entries):
            if entry.startswith(".") and entry != ".git":
                continue
            if entry in SKIP_DIR_NAMES:
                continue
            sub = os.path.join(path, entry)
            if os.path.isdir(sub):
                walk(sub, depth + 1)

    walk(dev_root, 0)

    # dedupe, preserve order
    seen = set()
    unique = []
    for c in candidates:
        if c not in seen:
            seen.add(c)
            unique.append(c)
    return unique


def _git_remote_nwo(repo_dir: str) -> Optional[str]:
    try:
        url = subprocess.check_output(
            ["git", "-C", repo_dir, "remote", "get-url", "origin"],
            stderr=subprocess.DEVNULL, text=True,
        ).strip()
    except subprocess.CalledProcessError:
        return None
    if "github.com" not in url:
        return None
    m = re.search(r"github\.com[:/]([^/]+/[^/.]+?)(?:\.git)?$", url)
    return m.group(1) if m else None


# ---- workflow categorization ----

CATEGORIES = [
    "lint", "typecheck", "test", "build", "secrets-scan", "security",
    "format", "deploy", "docs", "release", "other",
]

# (category, [keyword/regex], severity) — first match wins.
# Patterns checked against workflow name + path (lowered).
CATEGORY_RULES: list[tuple[str, list[str]]] = [
    ("secrets-scan", [r"\bgitleaks\b", r"\btrufflehog\b", r"detect.?secrets", r"\bsecret(?:s)?[\s-]+scan\b"]),
    ("security",    [r"\bcodeql\b", r"\bsnyk\b", r"\bsemgrep\b", r"\bbandit\b", r"\btrivy\b", r"\bdependabot\b",
                     r"vulnerab", r"\bsast\b"]),
    ("format",      [r"\bprettier\b", r"\bblack\b.*?check", r"\b(?:format|fmt).?check\b"]),
    ("lint",        [r"\blint(?:ing)?\b", r"\bruff\b", r"\beslint\b", r"\bgolangci\b", r"\bhadolint\b",
                     r"\byamllint\b", r"\bshellcheck\b", r"\bclippy\b", r"\bflake8\b", r"\bmarkdownlint\b"]),
    ("typecheck",   [r"\bmypy\b", r"\bpyright\b", r"\btsc\b", r"\btype.?check\b", r"\btypes?\b"]),
    ("test",        [r"\btest(?:s|ing)?\b", r"\bpytest\b", r"\bvitest\b", r"\bjest\b", r"\bmocha\b",
                     r"\bpyt(?:hon)? test\b", r"\bgo test\b", r"\bcargo test\b", r"\bunit\b", r"\bintegration\b",
                     r"\bci\b"]),
    ("build",       [r"\bbuild\b", r"\bcompile\b", r"\bpackage\b", r"\bbundler?\b"]),
    ("docs",        [r"\bdocs?\b", r"\bmkdocs\b", r"\bsphinx\b", r"\blink.?check\b", r"\breadme\b"]),
    ("release",     [r"\brelease\b", r"\btag\b", r"\bsemantic.?release\b", r"\bchangelog\b"]),
    ("deploy",      [r"\bdeploy\b", r"\bpublish\b", r"\bship\b", r"\bcloudflare\b", r"\bvercel\b",
                     r"\bnetlify\b", r"\bpages\b"]),
]

def categorize(name: str, path: str = "") -> str:
    haystack = f"{name} {path}".lower()
    for cat, patterns in CATEGORY_RULES:
        for p in patterns:
            if re.search(p, haystack):
                return cat
    return "other"


# ---- gh CLI helpers ----

def gh_json(args: list[str], default=None):
    """Run gh and return parsed JSON, or `default` on failure."""
    try:
        out = subprocess.check_output(["gh", *args], stderr=subprocess.PIPE, text=True)
        return json.loads(out) if out.strip() else default
    except (subprocess.CalledProcessError, json.JSONDecodeError):
        return default


# ---- per-repo audit ----

@dataclass
class Workflow:
    repo: str
    id: int
    name: str
    path: str
    state: str
    category: str = "other"
    runs_total: int = 0
    runs_pass: int = 0
    runs_fail: int = 0
    runs_other: int = 0  # cancelled, skipped, etc.
    pass_rate: Optional[float] = None  # None when no runs
    runs_error: bool = False  # run history could not be fetched

@dataclass
class RepoAudit:
    repo: str
    workflows: list[Workflow] = field(default_factory=list)
    error: Optional[str] = None

def audit_repo(repo: str, runs_per_workflow: int = 30) -> RepoAudit:
    audit = RepoAudit(repo=repo)
    # Skip archived repos — they don't need CI rollout work.
    meta = gh_json(["api", f"repos/{repo}", "--jq", "{archived, topics}"], default=None)
    if meta is None:
        # Lookup failed (no access, 404, network). Say so; an empty audit
        # would otherwise be reported as "this repo has no CI".
        audit.error = "unreachable"
        return audit
    if meta.get("archived"):
        audit.error = "archived"
        return audit
    workflows = gh_json(["api", f"repos/{repo}/actions/workflows", "--jq", ".workflows"], default=None)
    if workflows is None:
        # Actions disabled, no permission, or 404. Not the same as "no CI".
        audit.error = "unreachable"
        return audit

    for wf in workflows:
        if wf.get("state") == "disabled_manually":
            continue
        w = Workflow(
            repo=repo, id=wf["id"], name=wf.get("name") or wf.get("path", "?"),
            path=wf.get("path", ""), state=wf.get("state", "?"),
        )
        w.category = categorize(w.name, w.path)

        # Runs (limit per_page caps at 100, 30 default for our use)
        runs = gh_json([
            "api", f"repos/{repo}/actions/workflows/{w.id}/runs",
            "--jq", f".workflow_runs | .[0:{runs_per_workflow}] | map({{conclusion, status}})"
        ], default=None)
        if runs is None:
            # Lookup failed. Zero runs here means "unknown", not "never triggered".
            w.runs_error = True
            runs = []

        for r in runs:
            conc = r.get("conclusion")
            if conc == "success":
                w.runs_pass += 1
            elif conc in ("failure", "timed_out", "startup_failure"):
                w.runs_fail += 1
            else:
                # cancelled, skipped, neutral, action_required, in_progress (None)
                w.runs_other += 1
        w.runs_total = w.runs_pass + w.runs_fail + w.runs_other
        decided = w.runs_pass + w.runs_fail
        w.pass_rate = (w.runs_pass / decided) if decided else None
        audit.workflows.append(w)

    return audit


# ---- analysis ----

def analyze(audits: list[RepoAudit]) -> dict:
    cat_to_repos: dict[str, set[str]] = defaultdict(set)
    cat_to_workflows: dict[str, list[Workflow]] = defaultdict(list)
    suspicious_always_pass: list[Workflow] = []
    suspicious_always_fail: list[Workflow] = []
    suspicious_inactive: list[Workflow] = []
    repos_no_ci: list[str] = []
    repos_archived: list[str] = []
    repos_unreachable: list[str] = []
    runs_unreadable: list[Workflow] = []

    # Workflows that legitimately always pass and shouldn't be flagged as suspicious.
    EXPECTED_ALWAYS_PASS = (
        "dependabot updates",  # opens PRs, doesn't fail
        "pages-build-deployment",  # GitHub Pages auto-deploy, fails are exceptional
    )

    for a in audits:
        if a.error == "archived":
            repos_archived.append(a.repo)
            continue
        if a.error == "unreachable":
            repos_unreachable.append(a.repo)
            continue
        if not a.workflows:
            repos_no_ci.append(a.repo)
            continue
        for w in a.workflows:
            cat_to_repos[w.category].add(a.repo)
            cat_to_workflows[w.category].append(w)
            if w.runs_error:
                runs_unreadable.append(w)
            elif w.runs_total == 0:
                suspicious_inactive.append(w)
            else:
                decided = w.runs_pass + w.runs_fail
                if decided >= 5:
                    if w.runs_fail == 0:
                        # Skip workflows that legitimately always pass
                        if not any(s in w.name.lower() for s in EXPECTED_ALWAYS_PASS):
                            suspicious_always_pass.append(w)
                    elif w.runs_pass == 0:
                        suspicious_always_fail.append(w)

    total_repos = len(audits)
    universal = sorted(
        [(c, sorted(cat_to_repos[c])) for c in cat_to_repos if len(cat_to_repos[c]) >= 3],
        key=lambda x: -len(x[1]),
    )
    unique = sorted(
        [(c, list(cat_to_repos[c])[0], cat_to_workflows[c]) for c in cat_to_repos if len(cat_to_repos[c]) == 1],
    )

    active_total = total_repos - len(repos_archived) - len(repos_unreachable)
    return {
        "total_repos": total_repos,
        "active_repos": active_total,
        "repos_archived": repos_archived,
        "repos_unreachable": repos_unreachable,
        "repos_with_ci": active_total - len(repos_no_ci),
        "repos_no_ci": repos_no_ci,
        "categories": {c: sorted(cat_to_repos[c]) for c in CATEGORIES if c in cat_to_repos},
        "universal": universal,  # categories in >=3 repos
        "unique": unique,        # categories in exactly 1 repo
        "suspicious_always_pass": suspicious_always_pass,
        "suspicious_always_fail": suspicious_always_fail,
        "suspicious_inactive": suspicious_inactive,
        "runs_unreadable": runs_unreadable,
        "all_workflows": [w for a in audits for w in a.workflows],
    }


# ---- output ----

def print_report(analysis: dict, audits: list[RepoAudit]) -> None:
    sep = "─" * 80
    print(f"\nCI Audit — {analysis['total_repos']} repos discovered")
    print(sep)
    print(f"  Archived (skipped):    {len(analysis['repos_archived'])}")
    print(f"  Could not read:        {len(analysis['repos_unreachable'])}")
    for r in analysis["repos_unreachable"]:
        print(f"             - {r}")
    print(f"  Active repos:          {analysis['active_repos']}")
    print(f"    With CI:             {analysis['repos_with_ci']}")
    print(f"    No CI:               {len(analysis['repos_no_ci'])}")
    if analysis["repos_no_ci"]:
        for r in analysis["repos_no_ci"]:
            print(f"             - {r}")
    print()

    print(f"📊 CATEGORY COVERAGE (which checks exist where)")
    print(sep)
    for cat in CATEGORIES:
        repos = analysis["categories"].get(cat, [])
        if not repos:
            continue
        marker = "★" if len(repos) >= 3 else (" " if len(repos) == 1 else "·")
        print(f"  {marker} {cat:14} {len(repos):3} repo{'s' if len(repos)!=1 else ' '}: {', '.join(repos[:6])}{'…' if len(repos) > 6 else ''}")
    print()

    print(f"✅ UNIVERSAL CANDIDATES (≥3 repos — your standardization base)")
    print(sep)
    if not analysis["universal"]:
        print("  (none — no category appears in ≥3 repos yet)")
    for cat, repos in analysis["universal"]:
        print(f"  • {cat} — {len(repos)} repos")
        # Show pass rate distribution for this category
        wfs = [w for w in analysis["all_workflows"] if w.category == cat]
        rates = [w.pass_rate for w in wfs if w.pass_rate is not None]
        if rates:
            avg = sum(rates) / len(rates)
            print(f"      pass rate: avg {avg:.0%} (n={len(rates)})")
    print()

    print(f"🦄 UNIQUE OUTLIERS (only in 1 repo — keep, absorb, or kill?)")
    print(sep)
    if not analysis["unique"]:
        print("  (none)")
    for cat, repo, wfs in analysis["unique"]:
        names = ", ".join(set(w.name for w in wfs))
        print(f"  • {cat} ({repo}): {names}")
    print()

    print(f"🚨 SUSPICIOUS")
    print(sep)
    sp = analysis["suspicious_always_pass"]
    sf = analysis["suspicious_always_fail"]
    si = analysis["suspicious_inactive"]
    if sp:
        print(f"  Always passing (≥5 runs, 0 failures — testing nothing?):")
        for w in sp[:15]:
            print(f"      {w.repo} — {w.name} [{w.category}] {w.runs_pass}/{w.runs_pass} pass")
        if len(sp) > 15:
            print(f"      ... and {len(sp) - 15} more")
    if sf:
        print(f"  Always failing (≥5 runs, 0 passes — broken or routinely overridden?):")
        for w in sf[:15]:
            print(f"      {w.repo} — {w.name} [{w.category}] {w.runs_fail}/{w.runs_fail} fail")
    if si:
        print(f"  Inactive (no runs — workflow defined but never triggered):")
        for w in si[:15]:
            print(f"      {w.repo} — {w.name} [{w.category}] state={w.state}")
        if len(si) > 15:
            print(f"      ... and {len(si) - 15} more")
    ru = analysis["runs_unreadable"]
    if ru:
        print(f"  Run history could not be read (not counted as inactive):")
        for w in ru[:15]:
            print(f"      {w.repo} — {w.name} [{w.category}]")
        if len(ru) > 15:
            print(f"      ... and {len(ru) - 15} more")
    print()


def write_markdown_report(analysis: dict, audits: list[RepoAudit], path: str) -> None:
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    date_label = datetime.now().strftime("%Y-%m-%d")
    lines = []
    lines.append(f"""---
title: CI Audit
date: {date_label}
generated: {now}
source: audit-ci
tags: [audit-ci, ci, workspace-health]
---

# CI Audit — {date_label}

Scanned **{analysis['total_repos']} repos** across `~/Developer/`. **{analysis['repos_with_ci']}** have at least one workflow defined.

""")
    if analysis["repos_no_ci"]:
        lines.append("## Repos with no CI\n\n")
        for r in analysis["repos_no_ci"]:
            lines.append(f"- `{r}`\n")
        lines.append("\n")

    if analysis["repos_unreachable"]:
        lines.append("## Repos that could not be read\n\n")
        lines.append("The GitHub lookup failed (no access, Actions disabled, or not found). These are not counted as having no CI.\n\n")
        for r in analysis["repos_unreachable"]:
            lines.append(f"- `{r}`\n")
        lines.append("\n")

    lines.append("## Category coverage\n\n| Category | Repos | List |\n|---|---|---|\n")
    for cat in CATEGORIES:
        repos = analysis["categories"].get(cat, [])
        if not repos: continue
        lines.append(f"| `{cat}` | {len(repos)} | {', '.join(f'`{r}`' for r in repos)} |\n")
    lines.append("\n")

    lines.append("## ✅ Universal candidates (≥3 repos)\n\n")
    if not analysis["universal"]:
        lines.append("_None yet._\n\n")
    for cat, repos in analysis["universal"]:
        wfs = [w for w in analysis["all_workflows"] if w.category == cat]
        rates = [w.pass_rate for w in wfs if w.pass_rate is not None]
        avg_str = f" — avg pass rate **{sum(rates)/len(rates):.0%}** (n={len(rates)})" if rates else ""
        lines.append(f"### `{cat}`{avg_str}\n\n")
        for r in repos:
            lines.append(f"- `{r}`\n")
        lines.append("\n")

    lines.append("## 🦄 Unique outliers (1 repo)\n\n")
    if not analysis["unique"]:
        lines.append("_None._\n\n")
    for cat, repo, wfs in analysis["unique"]:
        names = ", ".join(sorted(set(w.name for w in wfs)))
        lines.append(f"- **`{cat}`** in `{repo}`: {names}\n")
    lines.append("\n")

    lines.append("## 🚨 Suspicious checks\n\n")
    sp = analysis["suspicious_always_pass"]
    sf = analysis["suspicious_always_fail"]
    si = analysis["suspicious_inactive"]

    if sp:
        lines.append("### Always passing (≥5 runs, 0 failures)\n\n")
        for w in sp:
            lines.append(f"- `{w.repo}` · **{w.name}** ({w.category}) — {w.runs_pass}/{w.runs_pass}\n")
        lines.append("\n")
    if sf:
        lines.append("### Always failing (≥5 runs, 0 passes)\n\n")
        for w in sf:
            lines.append(f"- `{w.repo}` · **{w.name}** ({w.category}) — {w.runs_fail}/{w.runs_fail}\n")
        lines.append("\n")
    ru = analysis["runs_unreadable"]
    if ru:
        lines.append("### Run history could not be read\n\n")
        for w in ru:
            lines.append(f"- `{w.repo}` · **{w.name}** ({w.category})\n")
        lines.append("\n")
    if si:
        lines.append("### Inactive (workflow defined, never triggered)\n\n")
        for w in si:
            lines.append(f"- `{w.repo}` · **{w.name}** ({w.category}) — state `{w.state}`\n")
        lines.append("\n")

    lines.append("## Per-repo workflow inventory\n\n")
    for a in audits:
        if not a.workflows: continue
        lines.append(f"### `{a.repo}`\n\n")
        for w in sorted(a.workflows, key=lambda x: x.name):
            decided = w.runs_pass + w.runs_fail
            rate = f"{w.runs_pass}/{decided} ({w.pass_rate:.0%})" if decided else "no decided runs"
            lines.append(f"- **{w.name}** [`{w.category}`] · {rate}\n")
        lines.append("\n")

    lines.append(f"\n---\n_Generated by audit-ci on {now}._\n")
    with open(path, "w") as f:
        f.writelines(lines)


# ---- main ----

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true", help="Print JSON instead of console report")
    ap.add_argument("--md", help="Path to write a markdown report")
    ap.add_argument("--repo", help="Scope to a single owner/repo (debugging)")
    ap.add_argument("--runs", type=int, default=30, help="Recent runs per workflow (default 30)")
    args = ap.parse_args()

    if args.repo:
        repos = [args.repo]
    else:
        repos = discover_repos()
    print(f"Scanning {len(repos)} repo(s)...", file=sys.stderr)

    audits: list[RepoAudit] = []
    with ThreadPoolExecutor(max_workers=8) as ex:
        futures = {ex.submit(audit_repo, r, args.runs): r for r in repos}
        for fut in as_completed(futures):
            audits.append(fut.result())

    audits.sort(key=lambda a: a.repo)
    analysis = analyze(audits)

    if args.json:
        # Convert dataclasses for JSON serialization
        json_obj = {
            "total_repos": analysis["total_repos"],
            "repos_with_ci": analysis["repos_with_ci"],
            "repos_no_ci": analysis["repos_no_ci"],
            "repos_unreachable": analysis["repos_unreachable"],
            "categories": analysis["categories"],
            "universal": [(c, r) for c, r in analysis["universal"]],
            "unique": [(c, r, [asdict(w) for w in wfs]) for c, r, wfs in analysis["unique"]],
            "suspicious_always_pass": [asdict(w) for w in analysis["suspicious_always_pass"]],
            "suspicious_always_fail": [asdict(w) for w in analysis["suspicious_always_fail"]],
            "suspicious_inactive": [asdict(w) for w in analysis["suspicious_inactive"]],
            "runs_unreadable": [asdict(w) for w in analysis["runs_unreadable"]],
            "audits": [{"repo": a.repo, "workflows": [asdict(w) for w in a.workflows]} for a in audits],
        }
        print(json.dumps(json_obj, indent=2))
    else:
        print_report(analysis, audits)

    if args.md:
        write_markdown_report(analysis, audits, args.md)
        print(f"\nMarkdown report written: {args.md}", file=sys.stderr)

    return 0


if __name__ == "__main__":
    sys.exit(main())
