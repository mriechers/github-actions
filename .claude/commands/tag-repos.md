Apply GitHub repository topics using a consistent taxonomy. Scans repos, proposes topics, and applies after review.

**Arguments:** $ARGUMENTS

## Instructions

### Phase 1: Determine Scope

Parse `$ARGUMENTS`:

- **No arguments or `--all`**: Scan all GitHub repos in `~/Developer/` (skip `Backups/`)
- **A repo name** (e.g., `cardigan`): Match to a single repo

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

Use this established vocabulary when proposing topics. Prefer existing terms over inventing new ones.

**Domain topics:**
- `media-production` — content production workflows
- `public-media` — public media industry (general)
- `pbs-wisconsin` — PBS Wisconsin projects
- `wpm-casi` — WPM CASI initiative
- `wonder-cabinet` — Wonder Cabinet Productions
- `podcasting` — podcast production/tooling
- `journalism` — journalism tools
- `personal` — personal projects
- `homelab` — home infrastructure/hardware

**Function topics:**
- `automation` — automated workflows, pipelines
- `agent` — AI agent systems
- `agentic-ai` — AI agent infrastructure
- `mcp-server` — Model Context Protocol servers
- `obsidian-plugin` — Obsidian plugins
- `analytics` — data analysis, reporting
- `knowledge-management` — knowledge bases, PKM
- `second-brain` — second-brain ecosystem repos

**Technology topics** (use only when the tech is central, not incidental):
- `python`, `typescript`, `fastapi`, `airtable`
- `home-assistant`, `obsidian`, `ghost-cms`
- `meshtastic`, `mesh-networking`

**Rules:**
- 3-6 topics per repo (enough to be findable, not so many they're meaningless)
- At least one domain/ecosystem topic per repo
- At least one function topic per repo
- Technology topics only when the repo is primarily about that technology or it's the main language
- If a repo belongs to an org workspace (pbswi, wpm-casi, wonder-cabinet), include the ecosystem topic
- New topics are OK when nothing in the vocabulary fits — just note them in the proposal

### Phase 4: Propose Changes

Analyze each repo's description, README (if needed), and directory structure to determine appropriate topics.

Present proposals grouped by change type:

```
REPOS WITH NO CHANGES NEEDED
─────────────────────────────────────────────────
  mriechers/the-lodge           agentic-ai, automation, configuration, mcp-server

REPOS WITH ADDITIONS
─────────────────────────────────────────────────
  mriechers/cardigan            KEEP: fastapi, llm, media-production
                                + pbs-wisconsin

NEW TOPICS (previously untagged)
─────────────────────────────────────────────────
  mriechers/ha-config           + home-assistant, homelab, personal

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
- For org repos (public-media-work, wisconsin-public-media, Wonder-Cabinet-Productions), `gh repo edit` requires appropriate permissions. Skip repos where the command fails and note them.
- GitHub topics are lowercase, hyphenated, max 50 chars. The `gh` CLI enforces this.
- This command is idempotent — adding a topic that already exists is a no-op.
