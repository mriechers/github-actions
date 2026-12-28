# github-actions

Shared, callable GitHub Actions **reusable workflows** for the `~/Developer`
workspace fleet. Public on purpose: the workflow definitions are non-sensitive
(no secrets live here — callers forward their own `CLAUDE_CODE_OAUTH_TOKEN`),
and a public host is the only way repos across separate owners/orgs can call one
shared workflow.

## Workflows

| File | Purpose | Key inputs |
|---|---|---|
| `.github/workflows/floor.yml` | Tier 0 floor — gitleaks secrets scan of the commits a change adds | `gitleaks-config`, `full-history` (default `false`), `runs-on`, `fetch-depth` (default `0`) |
| `.github/workflows/claude-review.yml` | Claude review with formal GitHub state, once per PR on open, again by label | `model` (default `sonnet`), `prompt`, `review_label`, optional `github_app_id` |
| `.github/workflows/claude-interactive.yml` | Interactive `@claude` on issues/PRs | `model` (default `sonnet`), `claude_args` |
| `.github/workflows/python-ci.yml` | Tier A Python CI — floor + ruff + pyright + pytest | `python-version` (default `3.11`), `test-paths`, `install-cmd`, `ruff-select`, `pyright-mode`, `run-tests` |
| `.github/workflows/js-ci.yml` | Tier A JS/TS CI — floor + lint + typecheck + test | `node-version`, `install-cmd`, `lint-cmd`, `test-cmd` |
| `.github/workflows/marketplace-lint.yml` | Lint for a Claude plugin marketplace repo: names, portability banner, plugin layout, README and LICENSE, pinned first-party remotes. Warns when a skill reads files outside its own folder, since that skill cannot be installed by hand. Also warns when a marketplace's local plugins offer the `debug-report` skill in no plugin or in more than one, or when a plugin leaves it out of an explicit `skills` list. A claude.ai plugin may not name a home or absolute path, with one exemption that is printed as a `[NOTE]` on every run: a `debug-report` skill at the plugin's top level or in its `skills/` folder. Runs `scripts/marketplace-lint/lint-marketplace.sh` (bash and jq, no model) | `claude-validate` (default `false`), `runs-on` |
| `.github/workflows/pin-bump.yml` | For a Claude plugin marketplace repo: opens a pull request that moves a plugin's pinned commit when the plugin's files changed in its own repo. Script only; never merges | `plugins` (JSON list of names), `github_app_id`, `runs-on`; secret `github_app_private_key` |
| `.github/workflows/star-curator.yml` | Files starred repos into star Lists, reports the rest | `rules-path`, `dry-run`, `issue-label`, `engine-ref`; secret `stars-token` |

### Tier A language CI

`python-ci.yml` and `js-ci.yml` are the Tier A language checks that sit above the
floor. Both embed their own gitleaks step, so a repo calling one of them already
has the floor covered and does not need a separate `floor.yml` caller.

```yaml
jobs:
  python-ci:
    uses: mriechers/github-actions/.github/workflows/python-ci.yml@<sha>
    with:
      python-version: "3.12"
      test-paths: "tests/"
```

Both moved here from the-lodge on 2026-08-11 for the same reason as the floor:
they were unreachable in a private repo and had **zero callers fleet-wide**.

### The floor

Every non-archived repo in the fleet should call `floor.yml`. It is the Tier 0
check from [`docs/ci-standardization.md`](docs/ci-standardization.md): *don't ship
credentials*. Nothing is forwarded — gitleaks runs on the caller's own
`GITHUB_TOKEN`.

```yaml
name: Floor
on:
  pull_request:
  push:
    branches: [main, master]
jobs:
  floor:
    permissions:
      contents: read
    uses: mriechers/github-actions/.github/workflows/floor.yml@<sha>
```

> **Why the floor lives here and not in the-lodge**, which is where the tier
> model is documented: the-lodge is private, and a reusable workflow in a
> private repo cannot be called by other repos unless that repo's Actions
> access is explicitly widened. A floor definition nothing can consume is not a
> floor — and that is what happened. As of 2026-08-10 exactly one repo in the
> fleet ran a secrets scan, and it did so by inlining gitleaks rather than
> calling the unreachable reusable.

## Consuming

Add a caller workflow that forwards the token and grants permissions, e.g.:

```yaml
name: Claude Code Review
on:
  pull_request:
    types: [opened, reopened, ready_for_review, labeled]
jobs:
  review:
    permissions:
      contents: read
      checks: write
      pull-requests: write
      issues: write
      id-token: write
    uses: mriechers/github-actions/.github/workflows/claude-review.yml@689b8174f7a885dc201556aa56bf862bd2623207  # v1
    secrets:
      claude_code_oauth_token: ${{ secrets.CLAUDE_CODE_OAUTH_TOKEN }}
```

The fleet stub reviews each pull request once, automatically, when it opens, is
reopened or leaves draft. A push does not re-run it: remove and re-add the
`review_label` label (default `claude-review`) for another review. Drafts are
skipped unless the label is added. A caller that wants reviews on demand only
can listen for `labeled` alone.
It serializes runs per PR. The `permissions:` block must live in the caller: a
reusable can only *downgrade* the token it is handed. `id-token: write` is
required by `anthropics/claude-code-action` to obtain its OIDC token.

### GitHub App publishing (recommended)

To publish the formal review, check run, and review labels as an organization
GitHub App rather than `github-actions[bot]`, create an installation token in
the reusable:

```yaml
jobs:
  review:
    permissions:
      contents: read
      checks: write
      pull-requests: write
      issues: write
      id-token: write
    uses: mriechers/github-actions/.github/workflows/claude-review.yml@<FULL_COMMIT_SHA>  # v1
    with:
      github_app_id: ${{ vars.REVIEW_APP_ID }}
      review_label: claude-review
      # prompt: Focus on public API compatibility and database migrations.
    secrets:
      claude_code_oauth_token: ${{ secrets.CLAUDE_CODE_OAUTH_TOKEN }}
      github_app_private_key: ${{ secrets.REVIEW_APP_PRIVATE_KEY }}
```

Install the App on each target repository with **Contents: read**, **Pull
requests: read/write**, **Issues: read/write**, and **Checks: read/write**.
Store its numeric ID in `REVIEW_APP_ID` and its PEM private key in
`REVIEW_APP_PRIVATE_KEY`. The App token is optional: existing OAuth-only callers
need no changes and use the caller's `GITHUB_TOKEN` for GitHub API publishing.
If the App is not installed for the repository or token minting otherwise fails,
the workflow records a warning and falls back to `GITHUB_TOKEN`.

Claude Code Action returns a constrained structured JSON verdict through its
`structured_output` output, validated with `--json-schema`; the workflow
parses it and deterministically publishes one formal review and one check run.
Only a successfully minted GitHub App installation token makes `approve`
become `review:approved`/`APPROVE`. GitHub Actions cannot approve a pull
request, so a missing or failed App token falls back to a `COMMENT` with an
explicit downgrade note while retaining the `review:approved` label and
successful check. Blockers remain
`review:blocker`/`REQUEST_CHANGES`, and nits or uncertainty remain
`review:nits`/`COMMENT`. It creates the review taxonomy labels if absent and
keeps exactly one `review:*` state label; it never merges a PR. Before invoking Claude, it checks the PR head for a completed
`Claude autonomous review` check; an existing check skips publication and adds
an explicit job-summary message, preventing duplicate same-head reviews.

Fork PRs are always **report-only**. They never mint or expose the App token
and never check out fork code or receive the OAuth secret. The separate
read-only job never publishes reviews, check runs, or labels; it only records a
report-only summary. Same-repository checkouts disable persisted credentials,
and Claude is instructed not to execute PR code.

### Canary rollout

1. Create a test PR in one non-critical repository and call a full SHA of this
   workflow with the App ID and private-key secret.
2. Confirm the formal review, `Claude autonomous review` check, and exactly one
   `review:*` label were authored by the App installation.
3. Exercise the `claude-review` label trigger, then test a fork PR and confirm
   it is report-only.
4. Only then re-pin additional callers to the verified full SHA.

## Releasing (SHA-pinned)

Consumers pin a full commit **SHA** (with a `# v1` comment), **not** the moving
tag — an unpinned third-party ref is a supply-chain risk and would let a bad push
hit every consumer at once. To ship a change:

1. Commit it to `main` here (and verify).
2. Optionally move the `v1` tag to the new commit as a human-readable pointer:
   `git tag -f v1 && git push -f origin v1`.
3. Re-pin the fleet: in `the-lodge`, bump the SHA in the two stub files under
   `scripts/claude-workflow-migration/stubs/`, then re-run `sweep.sh`. Its
   skip-check matches the target SHA, so repos on the old SHA update and current
   ones skip. **The sweep is the propagation/bump tool — no Dependabot needed.**

Rollback = re-pin the fleet to the prior good SHA and re-run the sweep. Moving the
tag alone does nothing (consumers pin the SHA), and a bad reusable never reaches
the fleet until a deliberate re-pin — that gap *is* the safety.
