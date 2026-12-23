---
name: wrap-up
description: Review the session for discovered issues + file them on the correct repos, ensure every cluster of uncommitted work lands in its own PR, and return the repo to main with a clean tree. Defends against the scattered-work problem (branches with unrelated cargo, unmerged commits stranded on stale branches). Triggers on "wrap up", "end of session", "session review", "what did we miss".
---

> Runs every session — keep it session-scoped and cheap; workspace-wide maintenance belongs in a separate job.

Review the session for discovered issues, file them on the correct repos, ensure every cluster of uncommitted work lands in its own PR, and return the repo to main with a clean tree.

**Default contract:** by the end of wrap-up, the workspace meets two conditions — (1) every cluster of outstanding work is on an open PR (not "staged for later"), and (2) the repo is checked out to `main` with a clean working tree. Opt-out from PRing a specific cluster requires explicit user instruction ("leave the X work for later") — don't silently skip.

## Arguments

- `$ARGUMENTS` - Optional. If it begins with `quick`, run **Quick mode** below. Anything else (or the
  rest after `quick`) is treated as additional context about what was worked on (e.g., "focused on
  MCP server refactor").

## How to use this skill

The phases below are a **typical sequence**, not a mandatory pipeline. Skip any phase that doesn't apply — if the session never touched git, Phase 2 is noise; if no skills were invoked, Phase 5 is noise. Use judgment.

The goal is a clean handoff: nothing important left undocumented, no stale uncommitted work, and any rough edges fed back into the system that produced them.

## Quick mode — `/wrap-up quick`

**For a session that should stop now and land properly later.** Every turn a session spends here re-reads its whole context, so quick mode keeps
only the phases that make the work **safe** and defers the ones that make it **tidy**:

| Full phase | Quick mode |
|---|---|
| 1 · Session review, file issues | **Skip filing.** Write each genuine deferred item as a one-liner into the breadcrumb's `deferred[]`. Tomorrow's full `/wrap-up` files them |
| 2 · Worktree and uncommitted check | **Keep** — but only for files this session wrote |
| 3 · Clusters onto PRs, return to main | **Replace:** one WIP commit of this session's files on `park/<session-name>`, pushed. No PR, no cluster slicing, no return to main — stay on the park branch so a resume picks up in place |
| 4–7 · Memory, gotcha sweep, scripts, tagging | **Skip** |
| 8 · Summary, breadcrumb, archive | **Keep**, with `"depth": "quick"` and `deferred[]` in the breadcrumb; the summary is three lines at most |

Rules that still hold in quick mode:

- **Only this session's files**. Leave anyone else's dirt alone and list it in
  `not_mine_left_dirty`. Park only what this session wrote: a park commit runs no hooks and nobody
  reviewed the file list, so someone else's staged secret must never ride along.
- **Never commit to the default branch**. If HEAD is on it, `git switch -c park/<session-name>`
  first. If a public remote would receive the park branch, commit locally and say so.
- **Opt-out still needs words**. Quick mode defers *landing*; it does not decide that work is
  abandoned. "Drop it" from the operator is the only thing that skips the park commit — a session
  must not make that call on its own.
- **Stop when done**. No follow-up offers: every extra turn re-reads this session's
  whole context.

**Quick mode lands nothing, and the breadcrumb is what says so.** A `"depth": "quick"` breadcrumb is read
as *parked, not landed*, and `/start` offers the landing the next time a session opens there. The
breadcrumb-side evidence that a thread *landed* is the other one: `"written_by": "wrap-up"` **and**
`"depth": "full"`. (Merged PRs and merged park commits are
the other two kinds of evidence; a quick breadcrumb is never any of them.) Quick mode still carries
`"written_by": "wrap-up"` — it is the session closing itself, just with less of the tidying done.

## Workflow

### Phase 1: Session Review — Surface Issues

Review the full conversation history for this session. Identify:

1. **Bugs discovered** — errors, crashes, incorrect behavior encountered during work
2. **Pain points** — friction, confusing APIs, missing docs, tooling gaps
3. **Deferred work** — things explicitly punted ("we'll handle that later", "TODO", "out of scope for now")
4. **Regressions noticed** — things that used to work but broke
5. **Missing infrastructure** — absent tests, missing CI checks, config drift

**Do NOT fabricate issues.** Only surface things that were genuinely encountered or discussed in this session. If the session was clean with no issues, say so and move to Phase 2.

#### Step 1a: Identify all repos in scope

Determine the parent repo and all submodules:

```bash
# Parent repo
gh repo view --json nameWithOwner -q '.nameWithOwner'

# Submodules
git submodule --quiet foreach 'echo "$sm_path|$(git remote get-url origin 2>/dev/null)"'
```

Build a routing table: `{repo_name: owner/repo}` for the parent and each submodule.

#### Step 1b: Route each issue to the correct repo

For each issue identified, determine where it belongs:

- **Which files were involved?** If the files live inside a submodule path, the issue belongs on that submodule's repo.
- **Which component is affected?** Match to the repo that owns that component.
- **When in doubt, ask the user** — via `AskUserQuestion` (see Step 1c). Present the issue with your best guess and let them confirm or redirect.

**Routing decision:**
```
Issue touches files in <submodule_path>/* → file on submodule's GitHub repo
Issue touches files outside submodules    → file on parent repo
Issue is architectural / cross-cutting    → file on parent repo, mention affected submodules in body
```

#### Step 1c: Present issues for review

Before creating anything, present the full list to the user:

```
ISSUES DISCOVERED THIS SESSION
───────────────────────────────────────────────
  1. [bug]     Title of bug                          → owner/subrepo
  2. [pain]    Title of pain point                   → owner/parent-repo
  3. [deferred] Title of deferred work               → owner/subrepo
───────────────────────────────────────────────
```

**Ask through `AskUserQuestion`, not in trailing prose.** Offer confirm / edit / remove / re-route,
and wait for the answer.

Asking structurally is not a style preference — it is what makes an unanswered wrap-up *findable*.
A session stopped at an `AskUserQuestion` prompt reports `status: waiting` in the session registry,
with the question text in the pending tool call (`last_tool_use.input.questions[].question`). Ask
the same thing in prose and the session reports `status: idle` instead — indistinguishable from one
that finished — so the question is recoverable only by someone reading the transcript by hand.

#### Step 1d: Create GitHub Issues

For each confirmed issue, create it on the routed repo with `gh issue create --repo <owner/repo> --title <title> --label <labels> --body <body>`.

The body should follow the structure in `templates/issue-body.md` (sibling file in this skill — read it when you're ready to write the body, not before). Adapt the template to fit the issue; it's a starting shape, not a strict form.

**Label mapping:**
- Bugs → `type: bug, agent-discovered`
- Pain points → `type: chore, agent-discovered, dx`
- Deferred work → `type: chore, agent-discovered`
- Regressions → `type: bug, agent-discovered, regression`
- Missing infrastructure → `type: chore, agent-discovered`

Add `priority: high` only if the issue is blocking or was explicitly flagged as urgent.

**Resolve labels per repo BEFORE creating anything.** The mapping above is aspirational — label vocabularies differ per repo, and **one unknown label aborts the entire `gh issue create`**: no issue is filed, no URL returned. This is not a soft skip, and it has recurred across many sessions (see `GOTCHAS.md`).

```bash
gh label list --repo <owner/repo> --json name -q '.[].name'
```

Intersect that against your intended labels and pass only the survivors. For repos carrying only GitHub defaults (`bug`, `documentation`, `enhancement`, …), fall back to `bug` for bugs and `enhancement` for everything else — both always exist.

If you'd rather not pre-check, create the issue bare and then `gh issue edit --add-label` afterwards: edit fails softly and leaves the issue intact.

Collect all created issue URLs for the summary — and verify each create actually returned a URL before counting it as filed.

#### Step 1e: Verify issue tagging

For each issue created in Step 1d, confirm that labels were actually applied:

```bash
gh issue view <issue_number> --repo <owner/repo> --json labels -q '.labels[].name'
```

If an issue is missing expected labels (because the repo doesn't have them), flag it and offer to create them.

### Phase 2: Worktree and Uncommitted Work Check

Workspace-wide submodule-pointer and symlink-reaper sweeps are not session-scoped; don't do them here.

#### Step 2a: Check current repo worktrees

```bash
git worktree list --porcelain | sed -n 's/^worktree //p' | grep -vxF "$(git rev-parse --show-toplevel)"
```

For each non-main worktree found:
- **Branch**: `git -C <worktree_path> rev-parse --abbrev-ref HEAD`
- **Dirty state**: `git -C <worktree_path> status --porcelain`
- **Last commit**: `git -C <worktree_path> log --oneline -1`

#### Step 2b: Check submodule worktrees

```bash
git submodule --quiet foreach 'wt=$(git worktree list --porcelain | grep "^worktree " | cut -d" " -f2- | grep -v "/\.git/modules/" | grep -vxF "$(git rev-parse --show-toplevel)"); if [ -n "$wt" ]; then echo "$sm_path: $wt"; fi'
```

#### Step 2c: Check main working tree and submodules for uncommitted changes

```bash
# Main repo
git status --porcelain

# Submodules
git submodule foreach --quiet 'if [ -n "$(git status --porcelain)" ]; then echo "$sm_path: has changes"; fi'
```

#### Step 2c.5: Check for scattered local branches

Local branches with commits ahead of `origin/main` but **no open PR** are the scattered-work risk — work that made it to a commit but never reached a review surface. They silently rot until a future session has to dig them out.

```bash
git fetch origin --quiet
for branch in $(git for-each-ref --format='%(refname:short)' refs/heads/ | grep -v "^main$"); do
  ahead=$(git rev-list --count origin/main..$branch 2>/dev/null)
  if [ "$ahead" -gt 0 ]; then
    pr=$(gh pr list --state open --head "$branch" --json number --jq '.[0].number // empty' 2>/dev/null)
    if [ -z "$pr" ]; then
      echo "⚠ $branch: $ahead commit(s) ahead of main, no open PR"
    fi
  fi
done
```

Surface flagged branches in the workspace status output below. They get processed in Phase 3 alongside fresh uncommitted work.

#### Step 2c.6: Group open PRs by review label

So nothing is left stranded, list every open PR you authored:

```bash
python3 "${CLAUDE_SKILL_DIR}/../pr-watch/scripts/pr_status.py" --mine
```

The script pages through all of them, skips archived repos, and groups them by `review:*` label with
what blocks each one and its next step. `/start` and `/ship-pr` read the same script, so the
breadcrumb you write matches what they will show. Copy its wording into the breadcrumb:

- **READY** (`review:approved`, checks passing, review covers the current commit) → the next
  session's first move.
- **Anything else** → its label and the printed next step. A label whose review is out of date is
  not a verdict; the script says so.
- **No review label** → record it as unreviewed. Do **not** add a `review:*` label yourself: only a
  reviewer sets one.

If the script is missing or fails, write "review state unknown" in the breadcrumb. Do not guess.

**Land-or-close flag:** any PR open **more than 7 days** that still has work moving on it (a
`review:nits`, `review:blocker` or `review:re-review` label, or no label and an update within the
last 7 days) gets flagged for a decision: land it this week or close it. `pr_status.py --mine --json`
gives `created` and `updated` for each. Put flagged PRs on their own line. The flag forces a
decision, it doesn't make one: never close a PR on age alone.

When you list with `gh` directly, `--limit` is a page size, not a survey. A result with exactly as
many rows as the limit is **cut off, with no warning**: report `≥N`, or page until a call comes back
short. `gh issue list` and `gh pr list` default to 30.

Roll the counts into the breadcrumb so `/start` opens with the same picture.

#### Step 2d: Present worktree summary

```
WORKSPACE STATUS
───────────────────────────────────────────────
  Main repo:     3 staged, 1 unstaged
  Submodules:    workflow-automation/alfred has changes

  WORKTREES
  .claude/worktrees/bold-elm-rwfk
    Branch:  worktree-bold-elm-rwfk
    Last:    abc1234 feat: add thing (2 hours ago)
    Status:  DIRTY (2 modified files)

  .claude/worktrees/swift-ray-qy9m
    Branch:  worktree-swift-ray-qy9m
    Last:    def5678 fix: resolve bug (1 day ago)
    Status:  CLEAN — safe to prune
───────────────────────────────────────────────
```

### Phase 3: Bring Outstanding Work to PRs, Then Reset to Main

This phase enforces the wrap-up contract from the skill header: every cluster of outstanding work on an open PR, then `main` checked out with a clean tree. Each sub-step is mandatory unless the user explicitly opts out per cluster.

#### Step 3a: Detect cargo mismatch on the current branch

Before committing, check whether the working-tree changes match the current branch's stated purpose. List the top-level directories touched:

```bash
git status --porcelain | awk '{print $2}' | xargs -I{} dirname {} | sort -u | head -20
```

If the changes span multiple unrelated domains (e.g., `services/mail/` AND `.claude/skills/briefing/` AND `docs/`) on a branch named for just one of them, this is the **scattered-work pattern wearing a working-tree costume.** Slice into per-domain branches, each with its own focused PR. Don't bundle unrelated work into a "miscellaneous" PR — reviewers can't review what they can't categorize, and the mismatch is what created the scatter problem in the first place.

**Slicing pattern** (when cargo mismatch is detected):

```bash
# Pin the target repo. Phase 1's issue-routing work naturally leaves the Bash cwd in
# a child repo, and it persists across tool calls — so every command below is -C'd
# rather than trusting ambient cwd. Same discipline as Step 2a above. See GOTCHAS.
REPO=$(git -C <repo-path> rev-parse --show-toplevel)

# Safety snapshot — captures every cluster in one signed commit on a throwaway branch
git -C "$REPO" checkout -b cleanup/snapshot-YYYY-MM-DD
git -C "$REPO" add -A          # see the note below before running this
git -C "$REPO" commit -S -m "snapshot: pre-cleanup working-tree dump"
SNAPSHOT=$(git -C "$REPO" rev-parse HEAD)

# Per slice: branch off origin/main, pull just the files for this domain from the snapshot
git -C "$REPO" checkout -b <slice-branch> origin/main
git -C "$REPO" checkout $SNAPSHOT -- <path1> <path2> <...>
git -C "$REPO" commit -S -m "<focused message>"
git -C "$REPO" push -u origin <slice-branch>
gh pr create --repo <owner/repo> --base main --head <slice-branch> --title "..." --body "..."
```

> ⚠️ **If you run a hook that guards secrets, the blanket stage-all above is what it exists to stop** when a `.env*`
> file is present in the tree ("Stage specific files instead"). That staging check looks for
> `.env*` specifically — other secret shapes (`credentials.json`, `*.pem`, `*.key`) are only
> blocked on the Write/Edit path, not on staging. The snapshot wants everything by design, so
> there's no drop-in rewrite — if the hook refuses, either resolve the `.env` (it belongs in
> `.gitignore` or 1Password anyway, per the secrets rule) or stage the clusters explicitly and
> accept that the snapshot is partial. Don't disable the hook.
>
> A hook that matches the bare `git add` spelling may miss the `-C` form used here. Check for a
> stray `.env` under `$REPO` yourself before running it.

Keep the `cleanup/snapshot-*` branch around until all slices have open PRs — it's your fallback if anything got dropped.

#### Step 3b: Commit and PR each cluster

For each cluster (or the whole working tree if it's single-domain):

```
/commit-push-pr
```

For submodules with changes, process them **first** (per-submodule commit + push + PR), then handle the parent — the parent's PR may need to update submodule pointers to reflect the new submodule commits.

#### Step 3c: Address scattered local branches from Step 2c.5

For each branch flagged with "commits ahead of main, no open PR":

- **Cargo matches the branch name?** → push and open a PR (`gh pr create`).
- **Cargo diverged from the branch name?** → rebase onto `origin/main`, slice if needed, then PR.
- **Branch is genuinely abandoned?** → confirm with the user **in plain text** before deleting (`git branch -D <branch>`). Don't auto-delete branches with unmerged commits. Deletion is a destructive shell action, so this is the one place *not* to use `AskUserQuestion` — see the carve-out under *Important Notes*.

#### Step 3d: Dirty worktrees

Ask via `AskUserQuestion` — "There are worktrees with uncommitted changes. How do you want to
handle them?" — offering:

| option | meaning |
|---|---|
| Walk through each | review and commit individually |
| Park it | incomplete work to resume later — see *Parking*, below; record it in the Phase 8 breadcrumb's `parked_work[]` |

**Parking incomplete work.** The worktree is the unit of parking, and incomplete work is never left
loose. Inlined here rather than referenced, so this skill carries no dependency on any one repo's
`conventions/` directory:

1. **WIP-commit the no-loss guarantee.** Commit outstanding work on the worktree's branch (a `wip:`
   message is fine). To make it visible to other sessions, push and open a `wip/`-prefixed **draft
   PR** — nothing merges while the prefix stands.
2. **Leave a resume note** — what / why / **next action** / tree-SHA — in the repo's
   `planning/progress.md` if it has one, and always in the breadcrumb's `parked_work[]`.
3. **A parked worktree with a resume note is EXPECTED state, not drift.** The primary checkout still
   returns to clean `main`; the parked worktree persists — it *is* the parked state. An
   *un-annotated* parked worktree (no WIP-commit, no resume note) is still drift.

⚠️ **Push it.** Step 1 says commit *and push* for a reason: a commit that exists only in a local
worktree may be backed up nowhere. Verify before assuming otherwise.

The **Park it** option is the per-cluster opt-out and requires the user to name which worktree they're keeping uncommitted on purpose. A blanket "skip all worktrees" doesn't satisfy the contract. A parked worktree carrying a WIP-commit + resume note is expected state, not drift.

#### Step 3e: Return to main with a clean tree

Once every cluster has a PR open (or has been explicitly archived/deferred), reset the workspace:

```bash
git checkout main
git pull --ff-only origin main
git status
```

`git status` must report `nothing to commit, working tree clean`. If it doesn't, there's local-only state that's neither tracked nor gitignored:

- **Real work?** → goes back to Step 3a.
- **Local config / scratch output?** → add to `.gitignore` so it stops showing up.
- **WIP being held intentionally?** → stash with a clear message: `git stash push -u -m "wip: <what + why>"`.

**Junk patterns that legitimately stay untracked and need no action**: `logs/`, `.claude/settings.json`, agent worktree scratch dirs like `.afx/`, anything the user has explicitly marked as WIP-for-later in this session. Note them in the Phase 7 summary but don't re-prompt about them every wrap-up.

#### Step 3f: Clean worktrees

Worktrees with no uncommitted changes are safe to prune. Ask **in plain text** whether to clean them up (`git worktree remove <path>` and `git branch -D <branch>`) — destructive shell actions, so the `AskUserQuestion` carve-out under *Important Notes* applies.

#### If Phase 2 found nothing outstanding

The workspace was already clean — confirm by running Step 3e (`git checkout main && git pull --ff-only`) anyway, since the session may have left HEAD on a now-merged feature branch.

### Phase 4: Memory Archive

Before closing out, review the session for learnings worth preserving in the auto-memory system.

Scan the conversation for:

1. **User preferences** — corrections to your approach, confirmed non-obvious choices
2. **Project context** — decisions, constraints, or motivations not captured in code
3. **Reference pointers** — external systems, dashboards, or docs the user pointed you to

For each candidate, check `MEMORY.md` for duplicates first. Only save things that would be useful in a future conversation and are not derivable from code/git/CLAUDE.md.

Skip this phase if the session was purely mechanical with no new learnings.

### Phase 5: Skill Gotcha Sweep

Skills improve when they remember their failures. This phase feeds session-level mistakes back into the skill that produced them, so the next session avoids the same misstep.

**What to do:**

1. **Identify which skills were invoked this session.** Scan the conversation for `Skill` tool calls or skill-name mentions (e.g., `/wrap-up`, `/release-notes`).
2. **For each skill, ask: did Claude do anything wrong, surprising, or frictional while running it?** Be honest — examples:
   - Claude misread an argument and did the wrong thing
   - The skill said "always X" but X turned out to be wrong in this context
   - Claude got stuck on a step that wasn't documented well
   - The user had to correct or redirect mid-execution
   - A step in the skill is now stale (tools changed, paths moved)
3. **Present candidates to the user via `AskUserQuestion`** before writing anything:

   ```
   SKILL GOTCHAS DETECTED
   ───────────────────────────────────────────────
   /wrap-up
     - I tried to file an issue on the parent repo when the bug
       was in a submodule path. User had to redirect.

   /release-notes
     - I assumed the changelog was already updated; it wasn't.
       Should check first.
   ───────────────────────────────────────────────
   ```

4. **For confirmed gotchas, append to the skill's `GOTCHAS.md`.** Resolve the skill's directory:

   > ⚠️ **Never write through `~/.claude/skills/<name>/`.** Those entries are
   > symlinks into **whichever repo owns that skill — often not this one**, so an
   > append there lands as uncommitted drift on whatever branch *that* repo has
   > out — bypassing your worktree entirely, while `git status` in your worktree
   > stays clean. Being in the owning repo is not a reason to skip the check;
   > you usually aren't. It is the most common way skill edits corrupt another
   > session's branch, and a gotcha append during *this phase* is how it usually
   > happens. Resolve the real path first, then edit inside your own worktree:
   >
   > ```bash
   > readlink -f ~/.claude/skills/<skill-name>   # -> <repo>/.claude/skills/<zone>/<skill-name>
   > ```
   >
   > Use `readlink -f`, not bare `readlink`: not every entry under
   > `~/.claude/skills/` is a symlink (a hand-placed skill can be a real directory),
   > and bare `readlink` prints **nothing** and exits 1 on those — silence that
   > reads as "all clear" when it means the opposite. `-f` always prints a path;
   > if it points inside `~/.claude/skills/` the directory is real, and you edit
   > it in place.

   ```bash
   # Project skills (current repo) — THIS is the path to edit
   ls .claude/skills/**/<skill-name>/

   # Deployed path — resolve with readlink -f to find the real file; never write here
   ls ~/.claude/skills/<skill-name>/

   # Plugin skills (read-only, NOT editable)
   ls ~/.claude/plugins/cache/**/<skill-name>/ 2>/dev/null
   ```

   - **User-owned skill** (project or global): create `GOTCHAS.md` if missing, append the new entry using the format already present in the file (or the `## <title> / What went wrong / Why / Don't` shape).
   - **Plugin skill** (under `~/.claude/plugins/cache/`): do NOT edit the cache — it is a snapshot and
     the edit is lost on the next update. **Which upstream depends on the marketplace:**
     - the `github-actions` plugin (`/start`, `/wrap-up`, `/ship-pr`, `/pr-watch`): open a PR
       against `mriechers/github-actions`, file `.claude/skills/<skill>/GOTCHAS.md`. **That repo is
       public.** Write the lesson, not the incident: no private repo names, PR numbers, people, hosts
       or paths. Then run the check from that checkout, and do not push unless it passes:
       ```bash
       python3 scripts/check-private-names.py
       ```
       It reaches sessions only after the merge, a pin bump in the marketplace, and a plugin update.
     - any other marketplace: file an issue on that upstream repo and note it in the session summary.

5. **Skip silently** if no skills were invoked or none had gotchas. Don't fabricate friction.

**Why this matters:** Every skill is a hypothesis about what works. Gotchas are the corrections that turn that hypothesis into knowledge. Without this loop, the same mistake gets repeated indefinitely.

### Phase 6: Script Candidates

Review the session for manual workflows or repeated patterns that could be automated as reusable scripts. Present candidates and ask for confirmation via `AskUserQuestion` before creating.

Skip for one-off tasks, things already automated, or trivial wrappers.

### Phase 7: Final Tagging Sweep

Run `/tag-issues` against each repo that received new issues this session.

If `/tag-issues` is unavailable or the user opts out, skip — the inline verification from Step 1e is sufficient.

### Phase 8: Session Summary + Breadcrumb

Present a final summary covering: issues filed, gotchas captured, commits made, worktrees pruned/skipped, scripts created, tagging results, and anything still open.

**The summary must answer one question first: "Did
anything reach a consumer today?"** Merged PRs, a deployed change, a doc someone will read this
week, a decision unblocked — name it. And apply the same test to the session's own artifacts:
every report, plan, dashboard, or mechanism produced today names its consumer (a person, a
scheduled workflow, or a recurring session type — by name), or gets flagged as shelf-ware in
the summary. A session can be honest work and still answer "no" — but the answer gets written
down, because a string of no's is worth noticing.

Then write a **breadcrumb** so your next `/start` in this repo can pick up
where this session left off. Two destinations (write to both; they serve different readers):

**1. Append to today's daily note**, if you keep one in Obsidian, using the vault skill you have
installed (it knows the folder). No vault: skip to 2.

**Create the note if it is absent.** A missing note is a normal case, not an error; skipping the
write loses the breadcrumb. Use the vault's daily template if there is one, otherwise minimal
frontmatter and nothing else. **Whichever agent creates the note also writes the divider:**

```markdown
<!-- agents: append below this line -->
```

**Always append at the bottom, below the divider.** Everything above it is the human's and is never
edited, reordered or summarised — not one line. Add your entry after any agent entries already
there:

```markdown
<!-- agents: append below this line -->

**18:42 — <session label>:** Wrapped a session that <one-line summary>.
Open PRs: <owner/repo#N>. Active plan: `~/.claude/plans/<name>.md` at step <N>.
Suggested next-skill on resume: `/pr-status` (or `/burn-down` if no PR work).
↳ Transcript: `<ledger path from the archive step below>`
```

If the note exists but has no divider, add one at the bottom and append beneath it.

**2. Write a per-session breadcrumb to the session ledger.** One file per session, per day:

```
~/.claude/session-ledger/YYYY/MM/DD/<session-name>.json
```

**The folder is your LOCAL calendar day; the timestamps inside are UTC.**

```bash
mkdir -p ~/.claude/session-ledger/"$(date +%Y/%m/%d)"     # local — the day you had
date -u +%Y-%m-%dT%H:%M:%SZ                               # UTC — what ended_at holds
```

The two legitimately disagree in the evening west of UTC: a session wrapped Friday evening belongs in Friday's
folder and carries a Saturday `ended_at`. **A local time written with a `Z` suffix is the bug.**
Readers order by `ended_at` and find runs by folder, so a mislabelled stamp sorts a session
into the wrong hour and can contradict the folder it sits in.

`mkdir -p` the date path — if it exists, this run continues into it. **One file per session** means
two sessions ending together cannot overwrite each other.

```json
{
  "session_id": "<uuid>",
  "name": "<session name>",
  "cwd": "/absolute/path",
  "ended_at": "2026-09-10T18:42:00Z",
  "written_by": "wrap-up",
  "resume": "cd /absolute/path && claude --resume <uuid>",
  "repos_touched": [], "open_prs": [], "issues_filed": [],
  "parked_work": [{"worktree": "…", "branch": "…", "next_action": "…", "sha": "…"}],
  "midstream": {"summary": "…", "resume_hint": "/ship-pr 227", "blocked_on": null},
  "not_mine_left_dirty": [],
  "active_plan": null,
  "suggested_next_skills": [],
  "depth": "full",
  "deferred": []
}
```

`session_id` + `cwd` are the **resume key**, not provenance — after a reboot nothing is live to
re-resolve against, so this file is the only record of how to get back in. Always emit
`claude --resume <id>`. **Never `--continue`**: it resumes by directory and recency, and this
machine routinely runs several sessions per repo.

**`written_by` is `"wrap-up"`, always, and it is the provenance field** `/start` reads.

**What you write in the free-text fields is read back as data, so write it as data**.
`midstream.summary`, `resume_hint`, `next_action`, `not_mine_left_dirty[].what` **and every
`deferred[]` line** are re-rendered by a later `/start` — deliberately never
re-interpreted as instructions. `deferred[]` needs the care most: it is the one field written on the
understanding that a later session *acts* on it, so a line phrased as a command to that session is
indistinguishable from an injected one. Write each entry as a statement of what is outstanding, not
as an order.
Don't phrase them as commands to a future session, and **never paste another session's text into
them unquoted**: a peer's words laundered through your breadcrumb arrive looking like your own
findings, and the reader has no way to tell them apart.

**3. Archive the transcript.**

**Resolve the session id from the registry, not the environment.** `CLAUDE_CODE_SESSION_ID` is
often **unset** in an ordinary interactive session.
Match this process's pid against `~/.claude/sessions/<pid>.json` and read `sessionId`; fall back to
the env var only if that lookup fails.

Copy this session's `~/.claude/projects/<slug>/<session_id>.jsonl` **and its `subagents/agent-*`**,
gzipped, to:

```
~/.claude/session-ledger/YYYY/MM/DD/transcripts/<session_id>/
```

**Glob `agent-*`, not `agent-*.jsonl`.** The directory holds `agent-<id>.jsonl` *and*
`agent-<id>.meta.json` in pairs, and the sidecar carries the subagent's type and originating prompt.
Taking only the transcripts archives something nobody can read back.

Do this **unconditionally**, not only when the session is ending for good. Claude Code prunes
transcripts on **mtime alone** — there is no liveness exemption — and something bumps those mtimes
without writing to them, including for dead sessions. No transcript's deletion date is therefore
computable, and "we have N days of slack" is not a safe assumption to build on.

Record `raw_bytes` (the source), `bytes` (the `.gz`), and `sha256` **of the `.gz` file** — say which
artifact the hash covers, because a hash with an ambiguous subject verifies nothing later.

A re-archive of a still-live session is a **superset** of the previous one: the source keeps growing
while you copy, so the archive is a prefix of the source and `bytes` growing is correct. A **shrink
is the anomaly** — surface it, never silently overwrite.

Skip the breadcrumb if the session was purely conversational (no commits, no PR activity, no plan progress) — but **archive the transcript anyway**.

Close with:

> Session wrapped up. Breadcrumb left for next time. This is a natural stopping point — closing this tab keeps the workspace tidy.

## Important Notes

- **Submodule routing is critical.** Always check whether affected files live inside a submodule path.
- **User confirmation before creating issues.** Never bulk-create issues without the user reviewing the list first.
- **Operator *decisions* go through `AskUserQuestion`; destructive shell actions do not.** Which
  issues to file, how to handle dirty worktrees, which gotchas to record, which scripts to create —
  all `AskUserQuestion`, never trailing prose. A prose question leaves the session `idle`, which
  looks the same as finished work; an `AskUserQuestion` leaves it `waiting`, with the question
  text attached.
- **The carve-out: never use `AskUserQuestion` to authorize a destructive shell action** —
  `git branch -D`, `git worktree remove`, force-push, push to a default branch. Its answers are
  invisible to the auto-mode permission classifier, so "I asked and they said yes" does not
  authorize the command and it gets denied anyway (see `GOTCHAS.md`). Confirm those in plain text. Nothing is lost by
  doing so: the classifier's own permission prompt already leaves the session `waiting`, with
  the pending tool call on record — so a session halted on a gated command is as findable in the
  session registry as one halted on `AskUserQuestion`.
  `AskUserQuestion` decides *what* to do; it never authorizes a gated command.
- **Don't duplicate existing issues.** Check `gh issue list --search` before creating.
- **Resolve labels per repo before creating.** Label vocabularies differ, and one unknown label aborts the whole `gh issue create` — nothing gets filed. Pre-check with `gh label list`, or create bare and `gh issue edit --add-label` after.
- **Follow the repo's own commit conventions** for any commits made during Phase 3 — check
  `CLAUDE.md`, `CONTRIBUTING.md`, or a `conventions/` directory if the repo has one, and otherwise
  match the style of recent `git log` entries. This skill ships no house style of its own; it runs
  in whatever repo you are standing in.
- **Plugin skills are read-only in the cache.** Skills under `~/.claude/plugins/cache/` belong to their upstream. Fix them there (Phase 5), never in the cache.
- **The wrap-up contract is non-negotiable.** Outstanding work in PRs + repo on clean main. Opt-out from PRing a specific cluster requires explicit user instruction ("leave the X work for later"). Silently-skipped clusters become next session's scattered-work problem — the cost of "we'll handle it next time" compounds.
- **When in doubt about cargo mismatch, slice.** A "miscellaneous changes" PR is the scattered-work pattern wearing a different costume. Reviewers can't review what they can't categorize, and the bundle obscures what each change is actually doing.
- **Quick mode is the one sanctioned exception** to PR-every-cluster and return-to-main: it parks on `park/<session-name>` and records `"depth": "quick"`, which leaves the landing for the next session rather than dropping it.
- **Return-to-main is mandatory even when nothing was committed.** Sessions often leave HEAD on a feature branch that was already merged. `git checkout main && git pull --ff-only` is cheap; the cost of starting next session on a stale feature branch is a fresh round of scatter.

## Files in this skill

- `SKILL.md` — this file
- `GOTCHAS.md` — lessons from past runs. **Do not read it whole.** List the headings with
  `grep -n "^## " GOTCHAS.md`, pick the few that match what this run will do, and read just those.
- `templates/issue-body.md` — starter shape for GitHub issue bodies, used in Phase 1d
