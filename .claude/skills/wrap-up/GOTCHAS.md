# /wrap-up: lessons from past runs

This repo is public. Write the lesson, not the incident: no private repo names, PR numbers, people,
hosts or paths. Run `python3 scripts/check-private-names.py` before you push.

## `git push` in a parent repo can recurse into its submodules
With `push.recurseSubmodules` set to `on-demand` or similar, pushing the parent also tries to push every submodule. One unrelated submodule on a branch with no matching remote then fails the whole push, with an error like `src refspec '<branch>' must name a ref`. Push the submodule branches in their own step, then push the parent with `git push --recurse-submodules=no -u origin <branch>`.

## A directory that looks like a submodule may not be one
A nested directory with its own `.git/` can be a plain clone that sits beside real submodules. `git submodule` commands then fail with `No url found for submodule path`. Check first with `git config --file .gitmodules --get submodule.<path>.url`. If nothing comes back, the directory still has its own remote: file issues there, but don't expect `git submodule` commands to work on it.

## An empty `git submodule foreach` does not mean there is only one repo
Some workspaces are a parent repo with sibling repos inside it that the parent gitignores. Submodule commands return nothing there, yet each child has its own remote. Check the parent's CLAUDE.md for the pattern it declares, and list the children by looking for `.git/` in the immediate subdirectories. Issues about a child's files still belong on that child's remote.

## `git status` collapses an untracked directory to one line
One `??` line can hide hundreds of files that belong to several separate clusters of work. Run `git status -u --short` to list the files inside untracked directories before you size the work or show the operator a cluster summary. The summary is the operator's first decision point, and a wrong one costs a second round of triage.

## A new branch carries unstaged changes with it
`git checkout -b <branch> origin/main` does not reset the working tree, so unstaged edits from other clusters ride along into the new branch. Run `git status -s` straight after creating the branch, and `git restore` anything outside the current cluster. Do that only when a snapshot commit already holds those changes.

## Take the safety snapshot before slicing, however small the change
A small change set does not make a wrong checkout less likely. It only makes the stakes look lower. One stray `git checkout main -- .` during slicing reverted an uncommitted edit, which was recoverable only because a dropped stash's SHA was still visible in earlier output. Commit everything to a snapshot branch before you slice, every time.

## Split a shared file between clusters with `Edit`, not `git add -p`
Files such as CLAUDE.md, inventories and `.gitignore` often collect changes from several clusters. `git add -p` is interactive, so it does not suit an agent. Revert the shared file to its base state, then use `Edit` to reapply only the hunks for the current cluster. Repeat for each slice, so each diff shows one cluster.

## An answer given through AskUserQuestion may not authorize a gated command
The auto-mode permission check denied a push to the default branch even though the operator had just approved it through `AskUserQuestion`, because the check did not see that answer. Use the question tool for design decisions. For pushes to main, force-pushes, destructive commands or sends to outside services, have the operator confirm in plain chat text, run the command themselves with the `!` prefix, or add a permission rule.

## Not every commit needs a pull request
The aim is that no commit stays stranded on one machine. Where a repo's convention is to push housekeeping commits straight to the default branch, a push meets that aim and a pull request is ceremony. Use a pull request for feature work, breaking changes and anything that benefits from review. Ask whether a review surface adds value for this commit.

## Keep submodule and parent git operations in separate calls
A long `&&` chain that crossed from a submodule to its parent, followed by a commit in a second call, landed the commit on the wrong branch and bundled in someone's unfinished work. Run each repo's operations separately, and check the branch after every command that changes it. Just before committing, run `git branch --show-current` and `git diff --staged` again, because HEAD can move between calls.

## `gh issue create --label` creates nothing if one label is missing
The command validates every label first and aborts on a miss, so "labels are best-effort" is not how it behaves. Label sets differ from repo to repo, and many repos have only the GitHub defaults. Run `gh label list --repo <owner/repo>` and pass only labels that exist, or create the issue without labels and add them afterward with `gh issue edit --add-label`. Some repos also use a severity scale that needs its own label. That edit can also fail on a missing label, but the issue survives. (2026-06)

## An issue is filed only when the output shows its URL
A failed create in a batch is easy to miss, so confirm that each one returned an issue URL. `gh issue create -q` is not a valid flag. A `|| fallback` chain on creation can silently file a stub body, so read back the first issue's body after a batch. (2026-06)

## A clean tree on the default branch can still hide unpushed commits
`git status` can call the working tree clean while the local default branch is ahead of its remote. After returning to the default branch, run `git rev-list --count origin/<default>..HEAD`. If the count is above zero, show the commits to the operator and ask whether to push. Don't push them automatically.

## The git status given at session start goes stale
It describes the moment the session began. Another agent may since have committed, switched branches or cherry-picked. Before asking the operator about any branch, run a fresh `git status` and `git branch --show-current`, then `git log <base>..<branch> --oneline` for the full commit list. Check authors and dates too, because a branch that looks like yours may be another agent's work in progress.

## Sessions that share a checkout also share its staging area
Another session's `git commit` can sweep up files you have staged and record them under a message that never mentions them. Keep the gap short by running `git add <files> && git commit` as one command, or claim the changes first with `git stash push -u <files>`. Afterward, check `git log --oneline -- <files>` to see which commit holds your work. If it landed in someone else's commit, a follow-up commit may be needed to make its origin clear.

## A commit that finds nothing to commit may mean a peer already landed your change
When several sessions edit the same shared document, one of them can commit and push your edit before you do. Don't treat the empty commit as a failure, and don't recreate the change. Look for your text in the pushed copy with `git show origin/<default>:<path> | grep -c '<unique text>'`. If it is there, that cluster is done.

## Work in another repo belongs in a worktree, not its primary checkout
Wrap-up restores the repo it runs in, not every repo the session touched. If you worked in another repo's primary checkout, the next session inherits it off the default branch and mid-task. Use a session worktree there, so the primary checkout never moves. Don't push, open pull requests for, or merge branches another session created, and mark your own unfinished branches with a draft pull request or a `wip/` prefix.

## Stashes are invisible to `git status`
A `git stash -u` made mid-session and never popped can make a tree look clean for hours while it hides other people's work. Run `git stash list` alongside the branch and worktree checks. Treat every entry as a cluster of work to restore and route.

## In a dedicated worktree, "return to main" means the primary checkout
Some tools give each session its own worktree to hold one feature branch. Switching that worktree to main would abandon the branch mid-review. Leave it on its branch once the pull request is open, and use `git worktree list` to find the primary checkout and confirm that one is clean. Note the worktree in the handoff so the next session doesn't read it as drift. (2026-07)

## A failed fetch makes the scattered-branch check report zero
If `git fetch` fails, for example because the SSH agent is empty, `git rev-list` still runs against the stale remote ref and can report that nothing is ahead. `--quiet` hides the failure. Confirm that the fetch succeeded before you trust a zero. If SSH is the problem, fetch over HTTPS with `gh`'s credentials, and compare the result with the worktree list. (2026-06)

## A repo can move while you are working in it
Another session may reorganize the workspace, and your working directory then disappears. Don't assume the work is lost, and don't undo the move. Find the new location, then check its branch, its unpushed commits and its status, and confirm the remote repo is still live. Tell the operator, and ask where the repo will live before you write notes that assume the old path. A brief 401 from `gh` at this point is usually a keyring hiccup, so check `gh auth status`.

## `git commit -S` fails where no signing key exists, and a chained push hides it
Without a secret key, `git commit -S` writes no commit. A push that still runs afterward can create the remote branch at the old HEAD and print a reassuring `[new branch]`. Use plain `git commit` unless the repo or operator requires signing. Keep commit and push separate, or check that `git rev-parse HEAD` moved before pushing. (2026-06)

## "Return to main" covers your own work, not a checkout someone else is using
In a shared checkout, the current branch, staged files and untracked files may belong to another live session. Switching to main would pull the tree out from under it, and committing could put its work under your message. Establish ownership first: check the branch, the last commit, whose changes are staged, and file timestamps if the branch name doesn't settle it. If the checkout isn't yours, commit and push only your own files by explicit path, leave it on the branch you found, and say so in the summary. If you need to resolve a conflict there, use a detached worktree. (2026-08)

## Returning the parent to main can bring back files a submodule branch was ignoring
Updating the parent resets a submodule to its recorded commit, which predates your branch and any `.gitignore` rule you added there. Files that rule was hiding show up as untracked again until the submodule's pull request merges and the pointer is bumped. For files you want to keep, add them to the submodule's local exclude file at `.git/modules/<submodule>/info/exclude`. Delete scratch files that can be regenerated. Check the submodule with `git -C <submodule> status --porcelain` afterward. (2026-06)

## Check branches and pull requests before saying work is lost
Files on disk show whichever branch is checked out, and that can change between tool calls. A grep that finds nothing often means you are on a different branch. Run `git branch --show-current`, then look for the commit with `git branch -a --contains <sha>`, `git ls-remote origin` and `gh pr list --search <sha>`. Call it lost only if no branch or pull request has it and `git fsck --lost-found` lists it as dangling. Never recreate work on suspicion alone.

## Take a fresh `git status` right before acting when others are committing
The tree can shift while the operator or another session works in parallel. A file marked `M` with an empty `git diff` has usually just been committed or reverted on another branch.

## `gh` picks its repo from the current directory
If the shell is inside a submodule, a bare `gh repo view` returns the submodule's repo, not the parent's, and a pull request can be opened in the wrong place. Using `git -C <path>` elsewhere does not change what `gh` infers. Get the parent's name from `git -C <parent> remote get-url origin`, and always pass `--repo <owner/repo>` to `gh pr create` and `gh issue create`.

## A checkout can be driving a live preview
If the working tree is synced to a running preview site, switching to main reverts what people see there and may trigger a rebuild. Tell the operator about the link and let them choose. Leaving the feature branch checked out is a fair handoff when they are holding work on purpose. Record it so the next session doesn't treat it as drift. (2026-07)

## Command guards also match text inside an issue or pull request body
Hooks and worktree-isolation guards inspect the whole command string. A body that only quotes a git command, a `pip install` line or a secret-shaped string can get the entire `gh` command refused. The trigger is the quoted text, not the body's length or the `$(...)` substitution. Write the body to a file with the Write tool and pass `--body-file <path>`. This applies to issues, pull requests and comments. (2026-08)

## An installed skill's path may be a link into a repo's primary checkout
Skills under `~/.claude/skills/` are sometimes symlinks to a source repo. An edit there writes through the link onto whatever branch the primary checkout has out, even when you are working in a separate worktree. Other installed files may be copies, and the next sync overwrites edits to those. Treat `~/.claude/` as deploy output: find the real source, and edit it from a worktree you own. (2026-07)

## Don't filter `git worktree list` with grep
Worktrees kept inside the repo, such as under `.claude/worktrees/`, contain the repo root in their paths. An unanchored `grep -v <root>` drops all of them and can hide a worktree that a live session is using. Anchoring the pattern with `$` fails the other way, because each line continues after the path. Parse `git worktree list --porcelain` and drop only the entry whose path equals the root exactly. (2026-08)

## The shell's working directory persists between calls
File edits use absolute paths, but git runs wherever the last `cd` left the shell. In a workspace where several repos have files with the same name, that can commit the wrong file to the wrong repo and look normal. Use `git -C <absolute path>`, or put the `cd` first in the same command. Before committing, check that `git -C <path> status --porcelain <file>` shows your change in the repo you meant.

## Never run `git checkout <ref> -- .` to sync or diagnose
It overwrites every matching file under the current directory with no dry run and no confirmation. An untracked file it overwrites has no git history to recover from, and `git reset` only unstages. To see what would conflict, use commands that only read, such as `git merge-tree`, `git diff --stat <ref>` or `git ls-tree -r <ref> --name-only`. Keep the writing form for explicit paths you have chosen, and if a bulk checkout has already run, tell the operator plainly what may be gone. (2026-08)

## A linked worktree cannot check out the default branch
Git refuses to check out a branch that another worktree already has out, so "return to main" fails with an error in a session that runs in a worktree while the primary checkout is on `main`. Check `git worktree list --porcelain` first. If the worktree has its own base branch, return to that, fetch, and confirm `git rev-list --count origin/<default>..HEAD` is 0. Report it as "clean base at origin/<default>", not as "on main", because the next session may act on the wrong claim.

## A session cannot remove the worktree it is running in
Once a worktree's PR has merged, the right end state is for the worktree to be gone, but `git worktree remove` fails on the directory the session lives in. Claude Code also locks the worktree, and git needs `-f -f` to remove a locked one. (2026-08) Run `git worktree unlock <path>`, then leave the plain `git worktree remove <path>` and `git branch -D <branch>` for after the session exits. Prefer that to `-f -f`, which would override a lock held by a different live session. Leave a note for the next session so it reads the leftover worktree as expected.

## Search the tracker before proposing an issue, not after filing it
A "don't duplicate issues" rule kept in a closing notes section gets read after the duplicate is filed. Search the target repo for each candidate before showing the list to the operator: `gh issue list --repo <owner/repo> --state all --search "<keywords>"`. Include closed issues, since a closed duplicate still means don't refile. Show near-matches beside the candidate. The same search finds existing issues that an open PR should link or close.

## In a worktree, check the path prefix before creating a file
A file written to an absolute path in the primary checkout lands on whatever branch is out there, and `git status` in your worktree will not show it. Symlinks are one way this happens, but a plain absolute path does it too. Before creating a file, confirm the destination is under the worktree's `git rev-parse --show-toplevel`. If one has already landed in the primary checkout, move it into the worktree and confirm the primary is clean. Don't commit it from there.

## A worktree and its primary checkout have the same layout, so a wrong path still works
Any path that is valid in one tree is usually valid in the other. A `cd <path> || cd <other>` fallback never fires when the first path exists in the wrong tree, and `cd` gives no sign that anything is off. Capture the worktree's absolute path once, and pass absolute paths to scripts instead of relying on the current directory. Before a command that changes files, check that `git rev-parse --show-toplevel` is the tree you expect.

## Put each destructive command in its own call
When a harmless step and a deletion share one shell call, declining the deletion also cancels the harmless step. A permission prompt gets one answer for the whole command, and people answer the riskiest part of it. Do the bookkeeping first in its own call. Then run each `worktree remove`, `branch -D`, `rm`, discarding `checkout` or `--force` command alone, so that a "no" costs only the thing being declined.

## A safety check only counts if the delete depends on it
A block that prints "this branch has unarchived commits" and then deletes the branch on the next line has checked nothing. Either make the check a real condition (`git merge-base --is-ancestor A B && git branch -D A`), or run it, read the result, and delete in a separate call. If a branch is deleted by mistake, its commits can often be recovered by pushing the SHA to a new ref while the object still exists.

## The worktree guard refuses shell structure, not just git commands
In a worktree-isolated Claude Code session, the guard rejects commands it cannot prove stay inside the worktree. (2026-08) Loops, `$(...)`, `$PWD` and several clauses joined by `;` can all trigger it, even when the command touches no repo, so rewording the text does not help. Use one plain command per call with literal paths. Where you wanted a loop, use the tool's own batch form, such as one `gh issue list --json number,labels --jq '...'` instead of many `gh issue view` calls.

## Wrap-up creates new work after the tree is clean
Recording a lesson, a memory or a script at the end of a session can produce a commit after the PRs are open and the tree is reset. Don't add it to whatever branch is checked out, because that puts unrelated changes in a feature PR. Branch from the remote default branch, commit only that edit, open its own PR, and go back to the branch you were on. The clean-tree check isn't final until these late steps are done.

## "Ahead of main with no open PR" mostly finds branches that already merged
A squash or rebase merge rewrites the commits, so the original branch is never an ancestor of the default branch and its ahead-count stays above zero forever. Its PR is merged, not open, so a search for open PRs finds nothing. In repos that squash and keep old branches, most flagged branches turned out to be merged already: 6 of 7 in one sweep and 26 of 29 in another. Reporting the raw count buries the one real finding and asks the operator to decide about branches that need no decision.

## Ask GitHub whether a branch merged, because git cannot tell you after a squash
Query every PR state, not only open ones:

```bash
gh pr list --repo <owner/repo> --state all --head "$branch" --limit 1 --json number,state
```

`OPEN` is fine. `MERGED` means a leftover branch to prune. `CLOSED` means abandoned work to raise with the operator. No result means the branch never had a PR, which is the real scattered work. Before deleting a merged branch, you can confirm the merge commit landed: get it with `gh pr view <n> --json mergeCommit`, then test it with `git merge-base --is-ancestor <sha> origin/<default>`. Offline, searching the default branch's log for the PR number works better than any diff.

## Local tests for "has this merged?" fail after a squash
Each of these looks right and answers a different question. `git merge-base --is-ancestor` on the branch tip is false after a squash. `git cherry` compares individual patches, so it marks every commit of a squashed multi-commit branch as missing; it only recognises rebased or cherry-picked commits. Two-dot `git diff` also shows whatever the default branch gained later, and three-dot `git diff` shows the branch's original changes whether or not they landed. `git branch -d` also refuses a squash-merged branch as "not fully merged", which makes the wrong conclusion look confirmed.

## A branch with recent commits may belong to a live session
A branch with no PR is not always abandoned; another session may have committed to it a minute ago. Before calling it scattered work, skip branches with commits in the last couple of hours and branches checked out in an active worktree.

## A worktree lock names the process that holds it
A clean worktree with unpushed commits looks the same whether it is abandoned or in use. Read `.git/worktrees/<name>/locked` before touching one: Claude Code writes its process id there. (2026-08) Test it with `ps -p <pid>`. If the process is alive, don't commit, push, prune or open a PR from that worktree. Report it as in use and move on.

## Dirty files in a shared checkout may be another session's work
Wrap-up steps tend to assume that this session made every change in the tree. In a shared checkout or a workspace of sibling repos, that is often false, and following "commit everything" puts someone else's half-finished work in your PR. Compare the dirty files with the ones you edited, then check modification times, running `claude` processes, what is staged, and the age of the last commit. Finding no files modified since the session began is strong evidence that the changes aren't yours. Files that every session edits, such as shared notes and registries, are the likeliest to collide.

## Leave another session's files alone, and say so
Stage only your own files by explicit path, never with `git add -A`. If the shared checkout is busy, put your edits on a branch in a separate worktree, where the other session's changes cannot be staged by accident. List the files you left as "present, not mine" in the summary instead of skipping them silently. A tree that is dirty only with another session's files still counts as a finished wrap-up.

## A shared checkout can change branches while you work
Another session may switch the branch under you, sometimes to its own feature branch with its changes staged. Files you edited can then read back as their old versions. Check `git branch --show-current` and `git status` again just before committing, instead of trusting what you saw earlier. Don't run `git checkout main` while another session is using the tree. Leave the checkout on the branch you found, and mention that in the summary.

## A session with nothing to commit can still be complete
Some sessions produce only issues, comments or memory notes. "Nothing to PR" is a valid result, not a missed step. Don't go looking for unrelated dirty files to commit just to fill it.

## Not every default branch is called `main`
A scan that hardcodes `origin/main` breaks on a `master` repo. If errors are hidden, every branch shows as 0 ahead and the scan looks clean when it never ran. A hardcoded name can also make the scan flag the real default branch as scattered work. Resolve the name once and use it everywhere: `gh repo view --json defaultBranchRef -q .defaultBranchRef.name`, or `git symbolic-ref --short refs/remotes/origin/HEAD` without `gh`. Check that the ref resolves with `git rev-parse --verify origin/<default>`, and be suspicious when every branch reports zero.

## `git status` compares against your last fetch, not the remote
A status line with no ahead or behind count only means that you match a snapshot that could be months old. Any analysis or new branch based on it starts from the wrong place. Fetch at the start of wrap-up, before counting or branching, then use `git rev-list --left-right --count origin/<default>...HEAD`. If the checkout is yours to move, bring the default branch up to date then too, and repeat the check at the end.

## Check a PR's state again right before acting on it
In a repo where people or other agents are merging, a PR can merge or a branch can be rebased between your plan and its approval. Pushing then adds work to a branch that no longer has an open PR. Run `gh pr view <n> --json state,mergedAt` immediately before you push, not only when you write the plan.

## Never hide errors from `git fetch`
With `2>/dev/null`, a failed fetch looks the same as a successful one, and every later comparison uses old refs. One dead submodule remote is enough to abort the fetch. Check the exit status, and in repos with submodules use `git -c fetch.recurseSubmodules=no fetch`.

## Submodule recursion affects checkout, pull and fetch, not only push
With `submodule.recurse=true`, one submodule with a broken remote can make `git checkout` or `git pull` abort. The checkout then leaves you on the old branch while the output looks as if it ran. Use `git -c submodule.recurse=false` for checkout, fetch, merge and pull in these repos.

## A submodule with a stub git directory blocks even non-recursive commands
If a submodule is tracked but its git directory holds only a `config` file, `git status`, `git checkout` and `git reset --hard` can all fail, even with `--no-recurse-submodules`. Before starting work, check that each submodule's `.git` file points to a real directory that contains `HEAD`. The expected location uses the submodule's full name, so `modules/foo` lives at `.git/modules/modules/foo`. Git won't find an older copy at the shorter path.

## Confirm the branch after every switch, before editing anything
`git checkout -b` can fail, for example because of a broken submodule, and leave you on the old branch. If a later command in the same block succeeds, its output hides the failure and your edits land on the wrong branch. Run `git branch --show-current` after every `checkout`, `switch` or `worktree add`, and read the result before touching a file.

## A clean child repo says nothing about its parent
When a repo sits inside a parent repo that ignores it, no git command run in the child will show changes in the parent. A session that adds a child and edits the parent's `.gitignore` can look finished while the parent is still dirty. Check the parent too: `git -C "$(dirname "$(git rev-parse --show-toplevel)")" status --porcelain`. Ask before committing there, because a dirty parent is sometimes deliberate.

## An "ignore this file" list doesn't override `git status`
`.claude/settings.json` is often local and untracked, but some repos commit it, so a change there can be a real diff that reaches everyone who clones. Check with `git ls-files --error-unmatch <path>` before dismissing a file. If a tracked settings file has picked up a machine-local toggle, such as an enabled plugin, move the toggle to the gitignored `.claude/settings.local.json` and restore the tracked file.

## `git pull` stops when an untracked local file is now tracked upstream
Git won't overwrite an untracked file, even when the incoming version is identical. This is likeliest right after merging a PR that started tracking a file or changed `.gitignore`. Don't delete or stash the local copy on reflex. Compare it first:

```bash
git show origin/<default>:<path> | diff -q - <path>
```

If they match, delete the local copy and pull. If they differ, it holds real configuration, so show the operator. Check the file's history before merging the two, because a past review may have removed those settings on purpose.

## Confirm which file is blocking before telling anyone to delete it
It is easy to blame the wrong untracked file when a merge or rebase aborts. Git only objects to untracked files that the incoming version also contains. Check with `git ls-tree -r origin/<default> --name-only | grep <path>` before naming a file to remove.

## Read the lessons file before the step it covers, and search it before adding to it
A lessons file that is opened only to add entries lets the same mistakes happen again. Before filing issues or sweeping branches, search it for that step and read what it says. Search again before appending, because duplicates make the file longer and less likely to be read.

## Untracked files in your tree may be another session's work in progress
"Every cluster of outstanding work gets its own PR" assumes the whole working tree belongs to this session, which fails when several sessions share a checkout. Before committing untracked files, establish where they came from: compare their mtimes with your session's start, read them for references to paths outside this repo, and check `git worktree list` for locked worktrees whose processes are still alive. Another session's files are neither a cluster to PR nor drift to clean. Leave them untracked and note them in the breadcrumb, so the next session doesn't have to solve the same mystery.

## Stage files by name, never the whole tree
In a shared checkout, "everything in the tree" is not "everything I did". A blanket `git add -A` has swept another session's half-built library into a commit whose message described something else, and it was pushed before anyone noticed. `git add -u` has the same problem, because it still stages every tracked change. List the paths with `git status --porcelain`, review them, then run `git add -- <path> <path>`, including when you are only taking a safety snapshot. An instruction to "commit your output" is not permission to stage broadly.

## If a bad commit is pushed and another session is building on it, fix forward
Don't rebase or amend under a running session. File an issue and remove the unwanted files in a later commit.

## A hook that allows a command has not approved it
A guard that matches command text can miss a variant. One that blocked `git add -A` and `git -C /literal/path add -A` let `git -C "$REPO" add -A` through, because it stripped quoted strings before matching. A gap in the backstop is not permission: follow the rule the hook exists to enforce, and don't look for spellings it misses.

## Use GNU `stat` syntax first in a cross-platform fallback
On Linux, `stat -f` queries the filesystem and prints a block to stdout before it fails, and a later `||` can't take that output back. Put the GNU form first:
```bash
stat -c '%y' <path> 2>/dev/null || stat -f '%Sm' <path> 2>/dev/null
```

## Slice work in a throwaway worktree, not by switching the primary checkout
`git checkout -b <slice> origin/main` is unsafe when the base still tracks files that your checkout holds as untracked, for example after an unpushed commit that deletes them. The checkout can abort or overwrite the state being held, and `git status` shows those files as ordinary untracked noise. A throwaway worktree leaves held files, parked work and running previews alone:
```bash
git worktree add -b <slice> <scratch-path> origin/main
# copy in only this slice's files, then commit and push with git -C <scratch-path>
git worktree remove <scratch-path>
```
If a file also carries committed changes that are ahead of the base, don't copy the whole file. Extract your hunk with `git diff -- <file> > x.patch` and `git apply` it in the worktree. Before committing, `git -C <scratch-path> status --porcelain` should list exactly the slice's paths.

## In a multi-repo workspace, a child repo's checkout may not be yours to switch
Each child repo may be parked on another session's branch, or be switched while you work. Changing its branch disrupts that session, and committing to whatever branch is out mixes unrelated work. It also matters when a checkout is served live, such as a local plugin marketplace, because every session would then get your feature branch. To land a small fix without touching the working tree or the real index, build the commit through a temporary index:
```bash
export GIT_INDEX_FILE=<scratch>/idx
git read-tree origin/main
blob=$(git hash-object -w <file>); git update-index --add --cacheinfo 100644,$blob,<path>
tree=$(git write-tree); c=$(git commit-tree $tree -p origin/main -m "msg")
unset GIT_INDEX_FILE; git branch <slice> $c && git push -u origin <slice>
```
Once it is pushed, `git restore <path>` clears your edit from the shared checkout. This route bypasses any secret-scanning hook that watches for `git add`, so add explicit paths only.

## Another session can switch branches between your `add` and your `commit`
`git -C <repo>` pins the repo, not the branch: `HEAD` is shared by every session using that checkout. A commit can land on another session's branch while every command reports success, and the first symptom may be `gh pr create` saying there are no commits between the branches. A dedicated worktree (`git worktree add <path> -b <branch> origin/<default>`) is the real fix, because it has its own `HEAD`. Otherwise, check `git rev-parse --abbrev-ref HEAD` and `git rev-list --count origin/<default>..HEAD` before pushing, and `git diff --name-only origin/<default>..<branch>` after.

## Recover a commit that landed on someone else's branch by cherry-picking it
Find the commit in `git reflog`, create a clean worktree from the default branch, and `git cherry-pick` it there. Don't point your branch at the stray commit, because its parent is the other session's tip and your PR would drag in their unmerged work. Don't force-push their branch to remove your commit either. Comment on their PR and let them drop it.

## Piping git into `tail` hides a failure from the next `&&`
`&&` tests the pipeline's exit status, which is the last command's. In `git checkout -b x origin/main 2>&1 | tail -2 && git add f && git commit`, an aborted checkout still leads to a commit, on the wrong branch. Run the branch switch as its own call and confirm with `git branch --show-current` before touching a file. If you must trim output, capture it first (`out=$(git checkout -b … 2>&1) || { echo "$out"; exit 1; }`) or set `pipefail`.

## Move a commit off the default branch without `reset --hard`
If a commit landed on the default branch by mistake and the tree holds another session's uncommitted work, `reset --hard` would destroy that work. When the commit touches only your own files, move it with refs instead: `git branch <target> && git checkout <target> && git branch -f <default> <prior-sha>`.

## Fetch immediately before any comparison with `origin/*`
`git diff origin/main...<branch>` and `git branch --contains` read the local copy of the remote ref, and answer confidently even when it is stale. Merged work then looks like unreviewed work. Fetch right before the comparison that drives a recommendation, and compare content instead of ancestry, since a squash or rebase lands the same change under a different SHA:
```bash
diff <(git show origin/main:<path>) <(git show origin/<branch>:<path>)
```
Identical output means the change has already shipped. Say so, and offer to delete the branch, not to open a PR.

## Count commits behind as well as ahead
`git rev-list --count origin/main..<branch>` reports only "ahead", so a diverged branch looks like a simple unpushed commit until the push is rejected. `git rev-list --left-right --count origin/main...<branch>` prints behind, then ahead, in one call. When behind is above zero, inspect what landed and resolve it before pushing, for example by rebasing a small local commit. Never answer the rejection with `--force` on a shared default branch, because that discards another session's landed work.

## Match the repo's commit signing convention
`git commit -S` in a repo with unsigned history can fail with `fatal: failed to write commit object`, which mentions neither GPG nor signing. A configured `user.signingkey` doesn't mean the repo signs commits, and with no terminal there may be no way to unlock the key. Leave the flag off and let the repo's config decide. `git log --format='%G?' -5` and `git config --get commit.gpgsign` show the convention. Don't configure signing just to get past the error.

## Text on disk doesn't show what a commit changed
In a shared checkout, another session can edit a file between two of your commands, so a line missing from disk doesn't mean the last merge removed it. Ask git before making a claim about history:
```bash
git show HEAD:<file>   | grep -n '<text>'
git show HEAD~1:<file> | grep -n '<text>'
git log -S '<text>' --oneline -- <file>
```

## A dirty file may already be committed somewhere else
Work committed through a temporary index or from another worktree still shows as modified in the shared checkout, and looks the same in `git status` as work that was never saved. Before acting on it, search for it with `git log --all --oneline -S '<distinctive line>' -- <file>` and look at the files in open PRs, then message the owning session and ask. Never revert or commit a dirty file you didn't write: reverting can break something that runs from that tree, and committing can duplicate an open PR.

## Build the list of repos from what the session touched, not from the current directory
A session can start in a workspace folder that isn't a git repo while its real output lands in several sibling repos. Steps that run in the current directory then fail or report a clean workspace. List the paths written this session, resolve each with `git -C <path> rev-parse --show-toplevel`, and run the dirty-tree checks per repo. "Not a git repo" is a valid answer: that work needs a breadcrumb note, not a PR.

## Check for a submodule before filing an issue, at any point in the session
Issues filed in the middle of a session skip the routing check that wrap-up performs, and moving one later means closing it, refiling it, and fixing everything that cited the old number. Before `gh issue create` for a path that might belong to a nested repo, run `git config --file .gitmodules --get submodule.<path>.url`. Trust that lookup over any written note about which paths are submodules, because the notes go stale.

## Check that the target repo accepts writes before drafting issues
An archived repo still resolves in `gh repo view` and still lists its labels, so it fails only when you try to create the issue. Run `gh repo view <owner/repo> --json isArchived,viewerPermission` alongside the label check. If the repo is archived, file on the repo that inherited the component, which may not be the nearest parent. Treat any saved note that a repo is archived as routing input.

## `gh pr view` cannot see issues
GitHub numbers issues and pull requests in one sequence, and `gh pr view <n>` on an issue returns the same "not found" as an unused number. Check both before saying that a number is free or that a problem hasn't been filed:
```bash
gh pr view <n> --repo <r> --json number 2>/dev/null || gh issue view <n> --repo <r> --json number 2>/dev/null
```

## When a check comes back clean, ask what it could have seen
A check that covers one side is not verification. Confirming that the default branch hadn't touched a file did not make it safe to restore that file from there: another session had committed to it on the current branch, and the restore wiped that work out.

## Run the duplicate search as its own call before creating an issue
If `gh issue list --search` and `gh issue create` share one command, the issue is created before anyone reads the search results. Run the search alone, read it, then decide. If an older issue covers the same problem with stale framing, a comment that updates it is usually better than a new issue.

## Check for an open PR that already collects this kind of finding
Not every finding should become an issue. If an open PR is already adding gotchas for the affected skill, append there so the knowledge stays in one place. It is someone else's branch, so coordinate before pushing and match the format it already uses.

## `gh --repo ""` silently uses the current directory's repo
`gh` treats an empty `--repo` value as if the flag were missing (2026-09). If the command that derives the repo name fails inside `$(...)`, you get plausible output for the wrong repo and no error. Assert that the value is non-empty (`[ -n "$NWO" ] || exit 1`) and echo it in brackets so an empty one is visible. Derive it with portable string operations or `gh repo view`, since a regex written for GNU `sed` can fail on macOS.

## A result count equal to `--limit` is a floor, not a total
`gh search`, `gh issue list` and `gh pr list` stop at the limit with no warning and exit 0, and the two list commands default to 30 (2026-09). A truncated survey gives a tidy number that is too small, which makes a backlog look manageable. Raise the limit until a call returns fewer rows than it allows. Otherwise report "at least N" and state the cap.

## Backticks and `$(...)` in a double-quoted message get executed
In `git commit -m "…"` or `gh pr comment --body "…"`, the shell runs anything in backticks or `$(...)` and substitutes the output, often nothing. The command still succeeds, so the posted text silently loses words and may claim something untrue. Use a heredoc with a quoted delimiter; an unquoted `<<EOF` still substitutes:
```bash
body=$(cat <<'EOF'
text with $(...) and `backticks` intact
EOF
)
gh pr comment <n> --repo <r> --body "$body"
```
Then reread what was posted.

## Research branches may be linked from closed tickets
Some planning skills, wayfinder among them, push `research/*` branches and call them throwaway, while the closed tickets link to files on those branches (2026-10). Pruning an unmerged one breaks the links. Default to one PR per branch that brings the research into the repo's docs.

## Find a session's transcript from its registry entry, not the repo path
`CLAUDE_CODE_SESSION_ID` may be unset in an interactive session (2026-09). Match the process ID against `~/.claude/sessions/*.json` and read `sessionId` and `cwd` from that entry. The project folder name under `~/.claude/projects` encodes the session's working directory, so a worktree session's transcript sits under the worktree's name, not the repo's. If the file isn't where you expect, search one level deep for `<session_id>.jsonl` before deciding there is nothing to archive.

## Archive subagent metadata along with the transcripts
Each subagent transcript, `agent-<id>.jsonl`, has an `agent-<id>.meta.json` beside it that holds the agent's type and original prompt (2026-09). A glob for `agent-*.jsonl` drops the metadata without warning. Use `agent-*` to take both.

## Say when a field in the breadcrumb is incomplete, and why
A session isolated in a worktree can be refused access to the shared checkout, so it can't fully list the dirty files that belong to others (2026-09). Don't leave the field looking complete. Record why it is partial, and prefer facts observed earlier in the session to a closing check that will be refused.

## A corpus-wide compression ratio doesn't predict one transcript
An overall ratio is weighted by bytes, so one large transcript full of screenshots can drag it down. In one archive the overall figure was 2.42×, while text-only sessions landed between 3.5× and 4.9×. Don't quote the overall number as what to expect from a single session.

## A `Z` timestamp must be UTC
Writing local time with a `Z` suffix produces a value that parses, looks plausible and is hours wrong, so anything that sorts by it goes wrong silently. Use `date -u +%Y-%m-%dT%H:%M:%SZ` inside files and `date +%Y/%m/%d` for folders named by local day. The two will show different dates for part of each day, and that is correct. Name the zone whenever you write or compare times: Claude Code's session registry records process start in UTC while `ps -o lstart=` prints local time (2026-09), so comparing them raw makes live sessions look dead.

## Create a shared file in the same step that checks it is absent
If you check for a note, do other work, then write it, another session may have created it in between, and the write replaces their entry. Use an exclusive create, such as Python's `open(path, "x")` or the shell's `noclobber`, and append if the file already exists. A Write result that says "updated" when you meant to create is the warning sign. If you have already overwritten something, the other session's transcript holds its exact Write and Edit inputs, so replay those instead of retyping from memory.

## A missing daily note doesn't mean daily notes were retired
Usually nobody has created that day's note yet. Create it if it is absent and append below the agent divider, instead of concluding that the destination is gone.

## A shared breadcrumb file can change while you are wrapping up
One read at the start of the phase is not the state you will be writing over, because another session can replace the file minutes later. Its `ended_at` value doesn't settle which entry is newer, since a later write can carry an earlier time. Read immediately before writing, in the same operation, and write to a temporary file in the same directory followed by an atomic rename. Keep the entries you found under a separate key such as `prior_sessions`, and mention in the summary that the file was contested.

## Read a long gotchas file by its headings
Printing the whole file can cost more context than the rest of the wrap-up. List the headings with `grep -n "^## " GOTCHAS.md`, pick the ones that match what this run will do, and read only those line ranges. When the heading list itself stops fitting comfortably, consolidate the file instead of appending to it.
