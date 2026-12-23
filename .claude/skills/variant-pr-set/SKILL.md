---
name: variant-pr-set
description: Convention for tagging PRs that are competing design/implementation variants. Apply when an agent (e.g., /impeccable-iterate, parallel /craft, bake-off) creates multiple PRs that should be reviewed side-by-side and resolve to one winner. Triggers on "variant PRs", "design variants", "tag these as variants", "this is a variant set".
---

# Variant PR Set Convention

When an agent generates **N parallel PRs that are competing variants of the same change** (different design directions, different implementation approaches, A/B explorations), tag the set so future reviewers and agents know to treat them as a comparison group rather than independent PRs.

## Why this matters

Without tagging, variant PRs look like ordinary PRs in the queue. A reviewer (human or agent) might try to merge two of them — they CONFLICT because they touch the same files. Or they might rebase one independently and lose the comparison context. Or, worst case, all N stay open indefinitely because no one knows they're a "pick one, close the rest" set.

Tagging makes the relationship explicit, queryable, and survivable.

## The convention

Apply **one GitHub label** to every PR in the set:

```
variant-set:<short-slug>
```

- `<short-slug>` identifies the comparison (typically the feature/component being designed, kebab-case)
- Examples: `variant-set:yt-overview`, `variant-set:landing-hero`, `variant-set:nav-redesign`
- One label per PR; same label across all PRs in the set
- Use a fresh slug per *new* comparison even on the same component (`variant-set:yt-overview-v2` if you iterate later)

Optionally also apply the generic label `variant-set` (no colon) for repos that don't support colons in labels — but the colon form is preferred because it groups by set.

## What agents do when they see this label

1. **Reviewing a single variant PR with this label:** treat as informational only. Do not merge. Do not rebase. First find all peers via `gh pr list --label "variant-set:<slug>"` and present the full comparison to the user.
2. **Picking a winner:** the user selects. Merge the winner; close all losers with a comment referencing the merge PR (e.g., "Not picked from variant-set:yt-overview — bolder variant merged in #11").
3. **Stale variant sets:** if a `variant-set:<slug>` has been open >30 days, surface to the user as something to resolve before further work touches the affected files.

## Workflow: creating variant PRs as a set

When generating N variants (in `/impeccable-iterate`, `/bakeoff`, or any parallel-exploration flow):

```bash
SLUG="yt-overview"   # short identifier for this comparison
REPO="octo-org/example-repo"

# 1. Create the label once (idempotent)
gh label create "variant-set:${SLUG}" \
  --description "Competing variants of ${SLUG} — pick one, close rest" \
  --color "FBCA04" \
  -R "$REPO" 2>/dev/null || true

# 2. For each variant, create the PR and apply the label
for variant in bolder crafted quieter; do
  gh pr create -R "$REPO" \
    --title "feat(${SLUG}): ${variant} design variant" \
    --head "iterate/${SLUG}-${variant}" \
    --body "$(cat <<EOF
## Variant set

Tagged \`variant-set:${SLUG}\` — one of N competing variants.

Find peers: \`gh pr list -R ${REPO} --label "variant-set:${SLUG}"\`

Pick one, close the rest.
EOF
)" \
    --label "variant-set:${SLUG}"
done
```

## Querying a variant set

```bash
# All open variant sets in a repo. GitHub matches labels exactly, so
# --label "variant-set" would miss "variant-set:<slug>"; filter on the prefix.
gh pr list -R <repo> --state open --json number,title,labels \
  --jq '.[] | select(any(.labels[]; .name | startswith("variant-set:"))) | "#\(.number) \(.title)"'

# A specific set
gh pr list -R <repo> --label "variant-set:yt-overview" --state open

# Cross-repo across the workspace
OWNER="octo-org"
for r in $(gh repo list "$OWNER" --json name -q '.[].name'); do
  count=$(gh pr list -R "$OWNER/$r" --state open --json labels \
    -q '[.[] | select(any(.labels[]; .name | startswith("variant-set:")))] | length' 2>/dev/null || echo 0)
  [ "$count" -gt 0 ] && echo "$r: $count open variant PRs"
done
```

## Resolving a variant set

```bash
WINNER_NUM=7
SLUG="yt-overview"
REPO="octo-org/example-repo"

# Merge the winner (your strategy of choice; squash recommended)
gh pr merge $WINNER_NUM -R $REPO --squash --delete-branch

# Close all losers
for n in $(gh pr list -R $REPO --label "variant-set:${SLUG}" --state open --json number -q '.[].number'); do
  gh pr close $n -R $REPO \
    --comment "Not picked from variant-set:${SLUG} — #${WINNER_NUM} merged. Closing." \
    --delete-branch
done
```

## Edge cases

- **Variant branches predate later work on main:** treat each variant branch as an isolated design contribution. When merging, you may need to cherry-pick only the design files (not unrelated changes that have since landed on main from other PRs).
- **All variants are CONFLICTING:** that's expected — they touch the same files. Don't try to make them mergeable individually. The set is meant to resolve to exactly one.
- **More than one winner:** if the user wants to combine elements from multiple variants, that's a follow-up implementation task, not a merge. Close all variants and open a fresh PR that does the combining.
