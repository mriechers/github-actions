#!/usr/bin/env bash
# enroll-one.sh <owner/repo> — prepare one new repo's enrollment (read-only).
#
# The gap: scope.sh puts a new repo in scope the moment it exists, but the stubs
# only land when sweep.sh runs, and nothing runs it on repo creation. Enrolling
# one repo by hand took five steps and two judgment calls the first time
# (2026-10-14). This script does the lookups and writes the one-line scope file;
# it prints the commands, and Mark runs them.
#
# It never writes to GitHub. sweep.sh stays the only writer and stays a
# human-run fleet write (`!`). The only thing this script creates is a local TSV
# under $TMPDIR, passed to sweep.sh as INSCOPE so the sweep touches one repo.
#
# Usage:  scripts/fleet-sweep/enroll-one.sh <owner/repo>
#
# Exit codes:  0 = plan printed (or the repo is already enrolled)
#              1 = refused (the host repo, an excluded repo, a bad name)
#              2 = could not run (gh auth, repo not found, unreadable branch)
set -uo pipefail

DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$DIR/../.." && pwd)"
HOST_REPO="mriechers/github-actions"
SECRET="CLAUDE_CODE_OAUTH_TOKEN"
STUBS=(claude.yml claude-code-review.yml floor.yml)

REPO="${1:-}"
if ! printf '%s\n' "$REPO" | grep -Eq '^[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9._-]+$'; then
  echo "usage: enroll-one.sh <owner/repo>" >&2; exit 1
fi
if [ "$REPO" = "$HOST_REPO" ]; then
  echo "refused: $HOST_REPO hosts the reusables and cannot be swept." >&2; exit 1
fi
# exclude.txt holds globs, matched the way scope.sh matches them.
strip_comments() { sed -e 's/#.*//' -e 's/[[:space:]]*$//' "$1" | grep -v '^$' || true; }
if [ -f "$DIR/exclude.txt" ]; then
  while IFS= read -r pat; do
    # shellcheck disable=SC2053  # glob match is intended
    if [[ "$REPO" == $pat ]]; then
      echo "refused: $REPO matches '$pat' in exclude.txt — it is opted out on purpose." >&2; exit 1
    fi
  done < <(strip_comments "$DIR/exclude.txt")
fi
# A repo whose owner is not in owners.txt is out of scope: the next full sweep would not
# maintain it, so enrolling it by hand leaves a pin nothing updates.
if ! strip_comments "$DIR/owners.txt" | grep -qxF "${REPO%%/*}"; then
  echo "refused: owner ${REPO%%/*} is not in owners.txt, so full sweeps would never re-pin this repo." >&2
  echo "         Add the owner there first if it should be part of the fleet." >&2; exit 1
fi

# ── Facts about the target ────────────────────────────────────────────────
if ! BRANCH=$(gh api "repos/$REPO" --jq .default_branch 2>/dev/null) || [ -z "$BRANCH" ]; then
  echo "could not read $REPO — check the name and your gh auth." >&2; exit 2
fi
if ! PROTECTED=$(gh api "repos/$REPO/branches/$BRANCH" --jq .protected 2>/dev/null); then
  echo "could not read branch $BRANCH on $REPO." >&2; exit 2
fi

have=$(gh api "repos/$REPO/contents/.github/workflows" --jq '.[].name' 2>/dev/null || true)
missing=()
for s in "${STUBS[@]}"; do
  printf '%s\n' "$have" | grep -qxF "$s" || missing+=("$s")
done
# Capture first, then grep: under pipefail, `gh … | grep -q` can report failure on a
# match, because grep exits early and gh dies of SIGPIPE.
secrets=$(gh secret list -R "$REPO" 2>/dev/null | cut -f1 || true)
if printf '%s\n' "$secrets" | grep -qxF "$SECRET"; then has_secret=1; else has_secret=0; fi

# The review stub re-runs a review when this label is added. Neither the sweep nor
# GitHub creates it, so a newly enrolled repo has no label to add (found 2026-10-14).
# Read the name from the stub so it cannot drift from what the workflow listens for.
LABEL=$(sed -nE 's/^[[:space:]]*review_label:[[:space:]]*([^[:space:]#]+).*/\1/p' "$DIR/stubs/claude-code-review.yml" | head -1)
LABEL_COLOR="1f6feb"
LABEL_DESC="Requests a Claude review. To review again, remove it and add it back"
has_label=1
if [ -n "$LABEL" ]; then
  # An exact lookup, not a search: no pipe. Only a 404 means absent — an auth,
  # network or rate-limit failure is "unknown", not "missing" (#80 review).
  if ! label_err=$(gh api "repos/$REPO/labels/$LABEL" --silent 2>&1); then
    if printf '%s' "$label_err" | grep -q 'HTTP 404'; then has_label=0; else has_label=2; fi
  fi
fi

# The optional review App (README: "GitHub App publishing"). Without both halves the
# review still runs but publishes as github-actions[bot] and cannot formally approve.
# Repo- and org-level both count; capture first, then grep (see above).
app_vars=$( { gh variable list -R "$REPO" 2>/dev/null | cut -f1
              gh api "repos/$REPO/actions/organization-variables" --jq '.variables[].name' 2>/dev/null; } || true)
app_secrets=$( { printf '%s\n' "$secrets"
                 gh api "repos/$REPO/actions/organization-secrets" --jq '.secrets[].name' 2>/dev/null; } || true)
if printf '%s\n' "$app_vars" | grep -qxF REVIEW_APP_ID; then has_app_id=1; else has_app_id=0; fi
if printf '%s\n' "$app_secrets" | grep -qxF REVIEW_APP_PRIVATE_KEY; then has_app_key=1; else has_app_key=0; fi

echo "repo:      $REPO"
echo "branch:    $BRANCH (protected: $PROTECTED)"
if [ ${#missing[@]} -eq 0 ]; then echo "stubs:     all three present"; else echo "stubs:     missing ${missing[*]}"; fi
if [ "$has_secret" -eq 1 ]; then echo "secret:    $SECRET set"; else echo "secret:    $SECRET MISSING — the workflows would start and then error"; fi
case "$has_label" in
  1) echo "label:     ${LABEL:-?} present" ;;
  0) echo "label:     $LABEL MISSING — there is no label to add when a review needs re-running" ;;
  *) echo "label:     $LABEL UNKNOWN — the lookup failed for a reason other than 404; check gh auth and re-run" ;;
esac
case "$has_app_id$has_app_key" in
  11) echo "app:       REVIEW_APP_ID and REVIEW_APP_PRIVATE_KEY set" ;;
  00) echo "app:       not configured (optional) — reviews post as github-actions[bot] and cannot formally approve" ;;
  10) echo "app:       REVIEW_APP_ID set but REVIEW_APP_PRIVATE_KEY MISSING — half-configured; reviews silently fall back to github-actions[bot]" ;;
  01) echo "app:       REVIEW_APP_PRIVATE_KEY set but REVIEW_APP_ID MISSING — half-configured; reviews silently fall back to github-actions[bot]" ;;
esac

LABEL_CMD="! gh label create $LABEL -R $REPO --color $LABEL_COLOR --description \"$LABEL_DESC\""
if [ ${#missing[@]} -eq 0 ] && [ "$has_secret" -eq 1 ]; then
  echo
  if [ "$has_label" -eq 0 ]; then
    echo "Enrolled, but missing the review label. Run:"
    echo
    echo "  $LABEL_CMD"
  else
    echo "Already enrolled. status.sh reports whether its pin is current."
  fi
  exit 0
fi

# ── Pin currency (the same rule as sweep.sh's check 4) ─────────────────────
pin_of() { grep -oE '[0-9a-f]{40}' "$1" | head -1 || true; }
PIN=$(pin_of "$DIR/stubs/claude-code-review.yml")
REUSABLES=(.github/workflows/claude-review.yml .github/workflows/claude-interactive.yml .github/workflows/floor.yml)
NEWEST=$(git -C "$REPO_ROOT" log -1 --format=%H main -- "${REUSABLES[@]}" 2>/dev/null || true)
STALE=""
if [ -n "$PIN" ] && [ -n "$NEWEST" ] && ! git -C "$REPO_ROOT" merge-base --is-ancestor "$NEWEST" "$PIN" 2>/dev/null; then
  STALE="ALLOW_STALE_PIN=1 "
fi

# ── The scope file ────────────────────────────────────────────────────────
TSV="${TMPDIR:-/tmp}/enroll-$(printf '%s' "$REPO" | tr '/' '-').tsv"
printf '%s\t%s\t%s\n' "$REPO" "$BRANCH" "$PROTECTED" > "$TSV"

echo
echo "Scope file: $TSV"
echo
# Each line is paste-ready from any directory: the operator usually runs these with
# `!` in the new repo's session, where a relative sweep path does not resolve (#90).
echo "Run these yourself (each line works from any directory):"
echo
if [ "$has_secret" -eq 0 ]; then
  echo "  ! gh secret set $SECRET -R $REPO --body \"\$(get-secret.sh $SECRET)\""
fi
if [ "$has_label" -eq 0 ]; then
  echo "  $LABEL_CMD"
fi
echo "  ! (cd '$REPO_ROOT' && DRY=1 ${STALE}INSCOPE='$TSV' scripts/fleet-sweep/sweep.sh)"
echo "  ! (cd '$REPO_ROOT' && ${STALE}INSCOPE='$TSV' scripts/fleet-sweep/sweep.sh)"
echo
if [ "$PROTECTED" = "true" ]; then
  echo "The branch is protected, so the sweep opens a PR on $REPO instead of committing. Merge it."
else
  echo "The branch is unprotected, so the sweep commits the stubs straight to $BRANCH."
fi

if [ -n "$STALE" ]; then
  echo
  echo "JUDGMENT CALL — the stubs pin ${PIN:0:8}, older than ${NEWEST:0:8}, the newest reusable change."
  echo "ALLOW_STALE_PIN=1 is meant for rollbacks. It is safe here only if every change since the pin"
  echo "is behaviour-free. Read this first:"
  echo
  git -C "$REPO_ROOT" log --format='    %h %s' "$PIN..$NEWEST" -- "${REUSABLES[@]}"
  echo
  echo "If any of those change behaviour, do not enroll on the old pin: re-pin the fleet first"
  echo "(the Releasing steps in CLAUDE.md)."
fi

open_prs=$(gh pr list -R "$REPO" --state open --json number --jq '[.[].number] | map(tostring) | join(" ")' 2>/dev/null || true)
if [ -n "$open_prs" ]; then
  echo
  echo "Open PRs ($open_prs) will not be reviewed until their branch includes the new stubs. After the sweep,"
  echo "for each one: gh pr update-branch <n> -R $REPO  (a server-side merge), then remove and re-add"
  echo "the claude-review label."
fi
echo
echo "Expect one false finding: the reviewer restores .claude/, CLAUDE.md and .mcp.json from"
echo "$BRANCH (the PR head is untrusted), so a PR that changes those can read as reverting them."
