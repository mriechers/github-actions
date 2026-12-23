---
name: tag-repos
description: Apply GitHub repository topics from a consistent taxonomy. Scans repos under ~/Developer, proposes topics, and applies them only after review. Triggers on "tag repos", "tag my repos", "repo topics", "apply GitHub topics".
---

# Tag repos

Apply GitHub repository topics using a consistent taxonomy. Scans repos, proposes topics, and applies after review.

**Arguments:** $ARGUMENTS

## Instructions

### Phase 1: Determine Scope

Parse `$ARGUMENTS`:

- **No arguments or `--all`**: Scan all GitHub repos in `~/Developer/` (skip `Backups/`)
- **A repo name** (e.g., `example-repo`): Match to a single repo

Discovery (skip Backups, deduplicate by `owner/repo`):

```bash
find ~/Developer -maxdepth 4 -name .git -type d 2>/dev/null | while read gitdir; do
  d=$(dirname "$gitdir")
  echo "$d" | grep -q "/Backups/" && continue
  url=$(git -C "$d" remote get-url origin 2>/dev/null) || continue
  echo "$url" | grep -q "github.com" || continue
  nwo=$(echo "$url" | sed -E 's|.*github\.com[:/]([^/]+/[^/.]+)(\.git)?$|\1|')
  echo "$nwo"
done | sort -u
```

### Phase 2: Gather Current State

For each repo, fetch existing topics and description:

```bash
gh repo view <owner/repo> --json repositoryTopics,description \
  -q '{topics: [.repositoryTopics[].name] | join(", "), desc: .description}'
```

Present a summary table of current state before proposing changes.

### Phase 3: Taxonomy Reference

The vocabulary lives in [`taxonomy.md`](taxonomy.md), next to this file. Read it before proposing anything. It holds three lists (domain, function and technology topics) and a table of ecosystem topics.

**The vocabulary is configuration, not part of the skill.** `taxonomy.md` ships with the author's own topics as a worked example. To use this skill for your own repos, edit that one file. The only topics named in this file are in the sample output under Phase 4, which is illustration and is never applied.

Use the vocabulary when proposing topics. Prefer existing terms over inventing new ones.

**Rules:**
- 3-6 topics per repo (enough to be findable, not so many they're meaningless)
- At least one domain/ecosystem topic per repo
- At least one function topic per repo
- Technology topics only when the repo is primarily about that technology or it's the main language
- If a repo's owner or workspace folder appears in the ecosystem table, include that ecosystem's topic
- New topics are OK when nothing in the vocabulary fits — note them in the proposal, and offer to add them to `taxonomy.md`

### Phase 4: Propose Changes

Analyze each repo's description, README (if needed), and directory structure to determine appropriate topics.

Present proposals grouped by change type:

```
REPOS WITH NO CHANGES NEEDED
─────────────────────────────────────────────────
  octo-org/agent-config         agentic-ai, automation, configuration, mcp-server

REPOS WITH ADDITIONS
─────────────────────────────────────────────────
  octo-org/example-api          KEEP: fastapi, llm, media-production
                                + example-ecosystem

NEW TOPICS (previously untagged)
─────────────────────────────────────────────────
  octo-org/home-config          + home-assistant, homelab, personal

TOPIC REMOVALS (if any seem wrong)
─────────────────────────────────────────────────
  (list any suggested removals with rationale)
```

Ask the user to confirm before applying. Wait for approval.

### Phase 5: Apply

For approved changes:

```bash
# Add topics
gh repo edit <owner/repo> --add-topic topic1,topic2

# Remove topics (if approved)
gh repo edit <owner/repo> --remove-topic old-topic
```

### Phase 6: Summary

```
REPO TAGGING COMPLETE
─────────────────────────────────────────────────
  Repos scanned:    N
  Already correct:  N
  Topics added:     N (across M repos)
  Topics removed:   N
  New vocabulary:   topic-x, topic-y (if any new terms introduced)
─────────────────────────────────────────────────
```

## Notes

- All changes shown for review before applying. Never bulk-apply without confirmation.
- For organisation repos, `gh repo edit` requires appropriate permissions. Skip repos where the command fails and note them.
- GitHub topics are lowercase, hyphenated, max 50 chars. The `gh` CLI enforces this.
- This skill is idempotent — adding a topic that already exists is a no-op.
