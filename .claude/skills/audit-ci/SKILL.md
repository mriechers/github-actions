---
name: audit-ci
description: >
  Survey CI workflows across every GitHub-connected repo in ~/Developer/. Reports which check
  categories (lint, typecheck, test, secrets-scan, etc.) appear in which repos, computes pass
  rates from recent runs, and surfaces three actionable buckets: universal candidates for
  standardization, unique outliers, and suspicious checks (always-passing, always-failing,
  or never triggered). Use to baseline workspace CI health before standardizing on a shared
  set of checks. Triggers on "audit ci", "ci audit", "ci coverage", "standardize checks",
  "ci health".
---

# Audit CI

Workspace-wide audit of GitHub Actions workflows. Answers questions like:
- Which check categories run on which repos?
- Where is CI absent entirely?
- Which checks always pass (testing nothing) or always fail (broken or routinely overridden)?
- What would a "minimum standard" look like, based on what's actually universal-ish today?

**Arguments:** `$ARGUMENTS`

| Form | Mode |
|---|---|
| (no args) | Scan all workspace repos, print console report |
| `--md <path>` | Also write a markdown report (e.g. to your Obsidian Inbox) |
| `--json` | Emit JSON for downstream tooling instead of the console report |
| `--repo <owner/repo>` | Scope to a single repo (useful for debugging or per-repo deep dives) |
| `--runs <N>` | Sample N recent runs per workflow for the pass-rate calc (default 30) |

## What it does

1. **Discovers** every GitHub-connected repo under `~/Developer/`, top-level and nested, up to four levels deep.
2. **For each repo**, calls `gh api repos/<repo>/actions/workflows` to enumerate workflows, then `gh api repos/<repo>/actions/workflows/<id>/runs` to sample recent runs.
3. **Categorizes** each workflow into one of: `lint`, `typecheck`, `test`, `build`, `secrets-scan`, `security`, `format`, `deploy`, `docs`, `release`, `other`. Heuristic — based on workflow name + path. First match wins.
4. **Computes pass rate** from sampled runs (excluding cancelled/skipped/in-progress).
5. **Buckets the results**:
   - **Universal candidates** — categories that exist in ≥3 repos. These are your standardization base.
   - **Unique outliers** — categories that exist in exactly 1 repo. Decide: keep, absorb into the standard, or kill.
   - **Suspicious** — workflows with ≥5 runs that always pass (testing nothing?), always fail (broken/overridden?), or never triggered (defined but inactive).

## Output

Console report by default. Add `--md <path>` to also write a markdown table you can drop into Obsidian. JSON via `--json` if you want to pipe into something else.

The console report has four sections:
1. **Category coverage** — which categories appear in which repos
2. **Universal candidates** — the standardization base
3. **Unique outliers** — singletons to decide on
4. **Suspicious** — always-pass / always-fail / inactive

## How to use the output

After running, you've got the data to make a few decisions:

1. **What's already universal-ish** → that's your starting standard. If `test` exists in 8 of 12 repos, formalize a `tests.yml` reusable workflow and bring the other 4 to compliance.
2. **What's missing everywhere** that probably *shouldn't* be → e.g., if `secrets-scan` is in 0 repos, that's a high-leverage add (gitleaks is fast, free, catches real bugs).
3. **What's suspicious** — always-passing checks are usually misconfigured (no actual assertions); always-failing usually means a check the team routes around.
4. **Repos with no CI at all** — decide if they should have CI. Hobby repos may legitimately not need it; tooling repos probably do.

## Examples

```bash
# Console report
/audit-ci

# Console + write markdown to Inbox
/audit-ci --md "~/Notes/Inbox/CI Audit $(date +%F).md"

# Single repo deep dive
/audit-ci --repo octo-org/example-repo

# Pipe JSON into jq
/audit-ci --json | jq '.universal'
```

## Step-by-step (for the agent invoking this skill)

1. Parse `$ARGUMENTS` for `--md`, `--json`, `--repo`, `--runs`.
2. Run `python3 scripts/audit_ci.py` from this skill's folder with those args.
3. If output is the console report, surface the **summary line** + **category coverage** + **universal candidates** + **suspicious** sections to the user. Don't dump the per-repo workflow inventory unless they ask.
4. If `--md` was passed, mention the file location.
5. Offer next steps: a standardization plan, or a per-repo deep dive on suspicious entries.

## Categorization caveats

- **Heuristic-based**, not perfect. A workflow named "ci.yml" with a generic name will land in `test` if it mentions tests, `other` if not. Re-run with `--repo` and inspect the workflow file directly if categorization looks off.
- **The `typecheck` rule is broad.** Any workflow with the word "type" or "types" in its name or path lands in `typecheck`, so "Generate types" or a `content-types` path is counted there. `typecheck` is tested before `test` and `build`, so it wins.
- **A workflow named just "CI" is counted as `test`.** The name says nothing about what it runs, so read the workflow file before relying on that row.
- **Only the first 30 workflows per repo are read.** The workflows call is not paged, so a repo with more than 30 is undercounted.
- **Pre-commit / monolithic workflows** — many repos run a single workflow that does lint + format + typecheck via pre-commit hooks. This shows up as one category (probably `lint` or `other`), not three. Worth knowing when interpreting "we don't have typecheck anywhere."
- **Reusable workflows called via `uses:`** — counted from the calling workflow's name, not the underlying reusable. If you standardize via reusables, the audit will show consumer-side usage.

## Why this skill exists

Without standardized CI signal, the merge gate is theatrical and the `pr-watch` reviewer agents can't give specific advice when checks fail. This skill gives the data to decide what "minimum standard" should be — not by guessing, but by looking at what's actually running.

## Files in this skill

- `SKILL.md` — this file
- `scripts/audit_ci.py` — the audit implementation
- `tests/test_audit_ci.py` — unit tests for the categorizer and the bucketing

## Notes

- Requires `gh` CLI authenticated with `repo` scope (and `read:org` for org repos).
- Calls `gh api` for raw workflow + run data — supports more detail than the bare `gh run list` / `gh workflow list`.
- Fully read-only. Makes no GitHub mutations, posts no comments, opens no PRs.
- Sampling 30 runs per workflow gives a stable pass-rate estimate without hammering the API. Tune via `--runs` if you want longer history.
