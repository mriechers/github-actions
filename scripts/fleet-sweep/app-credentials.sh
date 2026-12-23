#!/usr/bin/env bash
# app-credentials.sh <owner/repo>... — give repos the review App's ID and key.
#
# Without both, claude-review.yml still reviews, but posts as github-actions[bot]
# and cannot formally approve. Personal accounts have no account-level Actions
# secrets, and GitHub Free orgs do not share theirs with private repos, so those
# repos each need their own copy.
#
# This is a fleet write: Mark runs it with `!`. It previews unless DRY=0.
#   scripts/fleet-sweep/app-credentials.sh owner/a owner/b          # preview
#   DRY=0 scripts/fleet-sweep/app-credentials.sh owner/a owner/b    # write
#
# The App ID comes from this repo's own REVIEW_APP_ID variable, the key from
# get-secret.sh. Before any write, GitHub must confirm that the key belongs to
# that App (a mismatched pair fails silently in CI, #15). Repo names are
# arguments because this repo is public and most targets are private.
#
# Exit codes:  0 = every repo is set, or would be
#              1 = at least one repo was skipped or failed
#              2 = could not run (bad arguments, no App ID, no key, wrong key)
set -uo pipefail

HOST_REPO="mriechers/github-actions"
ID_NAME="REVIEW_APP_ID"
KEY_NAME="REVIEW_APP_PRIVATE_KEY"
API="https://api.github.com"
DRY="${DRY:-1}"

case "$DRY" in 0|1) ;; *) echo "DRY must be 0 or 1" >&2; exit 2 ;; esac
if [ $# -eq 0 ]; then echo "usage: [DRY=0] app-credentials.sh <owner/repo>..." >&2; exit 2; fi
for repo in "$@"; do
  if ! grep -Eq '^[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9._-]+$' <<<"$repo"; then
    echo "not an owner/repo name: $repo" >&2; exit 2
  fi
done

if ! APP_ID=$(gh variable get "$ID_NAME" -R "$HOST_REPO") || ! grep -Eq '^[0-9]+$' <<<"$APP_ID"; then
  echo "could not read $ID_NAME from $HOST_REPO" >&2; exit 2
fi
if ! KEY=$(get-secret.sh "$KEY_NAME" 2>/dev/null) || [ -z "$KEY" ]; then
  echo "get-secret.sh cannot find $KEY_NAME, so nothing was changed." >&2
  echo "Add it to Infisical first. GitHub never shows a stored key again; if no copy" >&2
  echo "exists, generate another on the App's settings page (existing keys keep working)." >&2
  exit 2
fi

# A JWT is the App's short-lived proof of identity, signed with its private key.
b64url() { openssl base64 -A | tr '+/' '-_' | tr -d '='; }
make_jwt() {
  local now head body sig
  now=$(date +%s)
  head=$(printf '{"alg":"RS256","typ":"JWT"}' | b64url)
  body=$(printf '{"iat":%d,"exp":%d,"iss":"%s"}' $((now - 60)) $((now + 480)) "$APP_ID" | b64url)
  sig=$(printf '%s.%s' "$head" "$body" \
    | openssl dgst -sha256 -sign <(printf '%s\n' "$KEY") -binary 2>/dev/null | b64url) || return 1
  [ -n "$sig" ] || return 1
  printf '%s.%s.%s' "$head" "$body" "$sig"
}
# Prints the HTTP status. The token goes in on stdin, so it never shows in `ps`.
app_status() {
  printf 'header = "Authorization: Bearer %s"\n' "$JWT" \
    | curl -sS --max-time 20 --config - -o /dev/null -w '%{http_code}' \
        -H 'Accept: application/vnd.github+json' "$API$1"
}

if ! JWT=$(make_jwt); then
  echo "$KEY_NAME is not a usable private key, so nothing was changed." >&2; exit 2
fi
status=$(app_status /app)
if [ "$status" != 200 ]; then
  echo "GitHub did not accept $KEY_NAME for App $APP_ID (HTTP $status), so nothing was changed." >&2; exit 2
fi
echo "key OK: GitHub accepts it for App $APP_ID"
[ "$DRY" = 1 ] && echo "PREVIEW — nothing will be written. Run with DRY=0 to write."
echo

done_n=0 current=0 bad=0
say() { printf '  %-14s %s%s\n' "$1" "$2" "${3:+ — $3}"; }
for repo in "$@"; do
  status=$(app_status "/repos/$repo/installation")
  if [ "$status" != 200 ]; then
    say SKIPPED "$repo" "the App is not installed there, or the name is wrong (HTTP $status)"; bad=$((bad + 1)); continue
  fi
  if ! vars=$(gh variable list -R "$repo" --json name,value --jq '.[] | "\(.name)=\(.value)"') \
     || ! secrets=$(gh secret list -R "$repo" --json name --jq '.[].name'); then
    say FAILED "$repo" "could not read its current settings"; bad=$((bad + 1)); continue
  fi
  if grep -qxF "$ID_NAME=$APP_ID" <<<"$vars" && grep -qxF "$KEY_NAME" <<<"$secrets"; then
    say "already set" "$repo"; current=$((current + 1)); continue
  fi
  if [ "$DRY" = 1 ]; then say "would set" "$repo"; done_n=$((done_n + 1)); continue; fi
  # Key first: the ID alone is a half-configured repo.
  if printf '%s\n' "$KEY" | gh secret set "$KEY_NAME" -R "$repo" >/dev/null \
     && gh variable set "$ID_NAME" -R "$repo" --body "$APP_ID" >/dev/null; then
    say set "$repo"; done_n=$((done_n + 1))
  else
    say FAILED "$repo" "a write failed; run again to finish it"; bad=$((bad + 1))
  fi
done

echo
verb="set"; [ "$DRY" = 1 ] && verb="would set"
echo "$verb: $done_n   already set: $current   skipped or failed: $bad"
[ "$bad" -eq 0 ]
