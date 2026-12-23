# /start: lessons from past runs

This repo is public. Write the lesson, not the incident: no private repo names, PR numbers, people,
hosts or paths. Run `python3 scripts/check-private-names.py` before you push.

## A clean check on this repo says nothing about the repos you dispatch work into
The session-start check covers only the current repo. If you then send agents into another repo whose primary checkout a second session is using, the branch can flip under them and reviews can run against the wrong tree. Before dispatching multi-step work, run `git worktree list` and `git branch --show-current` in the target repo. If its primary checkout is off the default branch, or has fresh branches or changes you don't recognize, assume another session owns it and create your own worktree.

## A clean check is a snapshot, and another session can write into your tree later
On a machine running several sessions, any of them can write into any checkout at any time. A tree that was clean at the start can hold someone else's untracked files by the end. Run `git status` again at wrap-up and treat anything new as unattributed: compare its modified time with the session start, and read it for paths that point at another project. Never commit a file just because it is untracked in your tree.

## Off the default branch and dirty can mean a live session, not a crashed one
Git shows the same state for a crashed session and for one that is working right now. Checking out the default branch to "fix" it would flip the branch under a running agent. Before reconciling anything, look for running Claude processes that reference the repo, and read the last session's notes for a hand-off. If a session is live, leave the branch alone and say so.

## Unrelated changes on a live branch can be rescued without touching that branch
Save the changes with `git diff -- <files> > <patch>`, create a worktree from `origin/main` (not from the live branch), then apply, commit and open the PR there. Afterwards, diff the original checkout again and compare it byte for byte with the saved patch. Revert the originals only if nothing changed. A mismatch means the live session edited those files in the meantime, and reverting would destroy its work.

## A locked worktree may belong to a session that just started
A new session's worktree is clean and has no commits, so it looks exactly like an abandoned one. `git worktree list` marks held worktrees as `locked`, and the `locked` file under the git directory's `worktrees/<name>/` gives the reason. For Claude sessions that includes the owning pid (2026-08). Check it with `ps -p <pid>`. If the process is alive, leave the worktree alone and report it as a collision risk; only a lock with a dead pid is stale.

## A stale worktree can hold the default branch and block `git checkout main`
Git won't check out one branch in two worktrees, so the checkout fails with "already used by worktree". This is not a dead end. Check whether the pid in the lock file is alive, whether the worktree is clean, and whether it has unique commits (`git -C <path> log origin/main..HEAD`). If the process is dead and nothing would be lost, `git worktree unlock <path>` and then `git -C <path> checkout --detach` free the branch without deleting anything.

## An old worktree that backs an open PR is expected, not drift
A worktree can be weeks old, live outside the repo root and be missing from the last session's notes, and still be correct because it holds the checkout for an open PR. Those notes record parked work, not every PR's checkout, so absence proves nothing. Look up the branch first with `gh pr list --state open --head <branch>`. If there is an open PR, offer the worktree as something to resume. Only a branch with no open PR is a cleanup candidate.

## A detached HEAD is normal in a submodule
`git submodule update` checks out the commit the parent repo pins, which leaves a detached HEAD by design. Don't report that as a session that failed to close. Check whether HEAD equals the pinned commit and is an ancestor of `origin/main`; if so, check out the default branch and fast-forward to start work. A named branch with unpushed commits is the real drift.

## The last session's record may describe a different repo
A session can edit several repos but leave one wrap-up record, for the repo it finished in. Edits stranded elsewhere then look like drift beside a record that seems fine. Check that the record's list of touched repos includes the current one. If it doesn't, report a likely cross-repo leak rather than a crash, and expect the stranded work to be legitimate and worth recovering.

## Being ahead of the default branch does not mean work is unmerged
`git cherry`, `git log origin/main..<branch>` and ahead-counts compare commits, not content. A squash merge creates a new commit, so in a repo that squash-merges, landed branches look unmerged forever. Before calling a branch unfinished work, list its files with `git diff --name-only origin/main...<branch>`, compare each with the default branch, and check which side is newer. Merging a superseded branch could bring back an older version.

## The default branch can have unpushed commits
Being on the default branch with a clean tree is not enough to call a session cleanly closed. Commits can still be sitting there unpushed, so check for that too.

## The branch checked out at startup decides which project config loaded
Project settings, enabled plugins, hooks, `CLAUDE.md` and repo-local skills are read from the branch that was checked out when the session began. If the session-start snapshot disagrees with live `git status`, the snapshot is not stale: it records what the session booted from. Use `git reflog --date=iso` to see whether a checkout happened after startup, and `git show <old-branch>:.claude/settings.json` to see what was loaded. The usual symptom is that a plugin enabled in project settings is missing while user-level plugins load normally; restarting the session re-reads the config.

## An untracked file that leaves `git status` may be ignored, not deleted
Files listed as untracked at session start can vanish from later output because they were added to `.gitignore`. Use `ls` to see whether they are still on disk before concluding that they were removed or that the earlier snapshot was wrong.

## Confirm what a timestamp measures before building a diagnosis on it
A shared file's modified time shows the newest write to any entry in it, not to the entry you care about. A plugin cache's modified time can reflect how the plugin is sourced rather than how recent it is. When a timestamp drives a conclusion, derive it again from the specific record instead of reusing a number read earlier.

## A `cd` earlier in the session redirects later commands
The working directory can persist between Bash calls, so one `cd` into another repo changes which repo `gh` infers and where relative paths read and write. `gh api repos/<owner>/<repo>/...` names its repo and keeps working, so two halves of one check can disagree and look like bad data. When a `gh` result changes for no clear reason, run `pwd` first. Print the resolved repo next to the results (`gh repo view --json nameWithOwner --jq .nameWithOwner`), and use absolute paths for state files.

## A pipeline reports the last command's status, not the one you care about
`git worktree remove <path> 2>&1 | tail -1 && echo "removed"` prints "removed" even when git failed, because `tail` succeeded. Run commands that change things unpiped and check `$?`, or set `pipefail`. If a command's own output contradicts your success line, believe the output.

## One remote-destructive git command can get a whole batch denied
In auto mode, the permission check judges a chained command as a unit (2026-09). Putting `git push --delete` in the same command as safe local cleanup blocks the cleanup too. Run local cleanup first as its own command, then try the remote deletion alone. If that is denied, give the user the exact one-line command instead of retrying variants.

## An isolated worktree session cannot inspect sibling worktrees
Under Claude Code's worktree isolation, git may target only the session's own worktree (2026-11). The guard matches command text, so it refuses compound commands, `git -C <sibling>`, and even commands that only mention git in a heredoc or have `worktrees` in a path. Run plain single git commands, keep non-git reads in separate calls, and write temporary files inside the worktree with the file tools, deleting them afterwards. Report sibling worktrees as "not inspected (isolated session)", never as clean.

## Self-assignment is an inbox, not a priority flag
PRs assigned to the operator tend to be a mix, and only some need a hands-on session. Use assignment to decide what to show, not what to do. Show each PR's real state and choose the next step from that.

## `gh search prs` is for finding PRs, not for counting them or confirming their state
The search index lags by minutes, so merged PRs can still appear open. It also covers every repo the account can see, so its total answers a different question from a sweep of the repos you work in. Before showing PRs the user may act on, confirm each with `gh pr view --json state` and drop any that aren't `OPEN`. Take counts from `gh pr list` per repo, and never use search to confirm that a merge landed.

## Fetching details for every open PR does not scale
With dozens of open PRs across many repos, one `gh pr view` per PR means dozens of round trips before any work starts. A result count equal to the search limit may also be truncated. Fetch details only for the current repo and recently updated PRs, and summarize the rest as a count.

## In a coordination repo, the PRs that matter are in the child repos
Some repos mainly hold shared docs, while their immediate child folders are separate repos with their own remotes. Surveying only the parent gives a falsely quiet picture. Detect this shape by running `git -C <child> rev-parse --git-dir` on the child folders and checking that each is its own repo. Then add one `gh pr list` per child, without widening the survey to everything the operator owns.

## If every PR gets the same status, suspect the detector
When a whole inbox comes back as "not reviewed", the likelier cause is a check looking in the wrong place. A missing match is no information, not a negative result. Open one or two PRs and compare before showing the result or requesting dozens of reviews that may already exist.

## A bot review comment may still be in progress when it first appears
An interactive review can be posted as a checklist and then edited in place until it is done. A poll that stops at the first sight of the comment reads a stub. Wait for the text to settle into its finished form before reading the verdict.

## A green review check does not mean the PR is clean
A passing check can mean only that the job ran. Some review workflows post nothing even when they find issues, and some skip the review step and still finish green, for example when the repo has no reviewer credential. Look for a visible verdict, and confirm that the review step itself says `success`, not `skipped`: `gh run view <id> --json jobs --jq '.jobs[].steps[]|"\(.number) \(.conclusion) \(.name)"'`. If the credential is missing, the operator has to add it.

## A red review check may be a publishing failure, not a verdict
A review job can finish the review and then fail while validating or publishing the result. The check goes red even though it says nothing about the code. Read the job's steps with `gh api repos/<owner>/<repo>/actions/jobs/<id> --jq '.steps[] | "\(.number) \(.conclusion) \(.name)"'`. If the review step succeeded, ignore the check's color and read the actual verdict.

## Before asking for a review, check that a reviewer can run
Requesting a review is useless if the workflow is disabled, has been removed on purpose, or can't start because of a billing block. Check `gh workflow list` and the last few runs once per repo. Runs that die within seconds are a sign to read the run's annotations. If no hosted reviewer can run, say so once, and use a local review and functional CI instead of asking again on each PR.

## No checks on a PR does not mean the repo has no Actions
An empty `statusCheckRollup` means only that nothing attached a check to that PR. A workflow triggered by comments never does, even when it is active and working. Run `gh workflow list` and read each workflow's triggers before deciding what the repo can do.

## An outdated reviewer pin can review the wrong code
Older pins of the interactive reviewer read the default branch instead of the PR head, so they give a confident review of code the PR never touched (2026-08, fixed in mriechers/github-actions#24). That is worse than silence, because it looks like a real review. Before relying on an `@claude` review, see how far behind the caller's pin is: `gh api repos/mriechers/github-actions/compare/<pin>...main --jq .behind_by`. If the pin predates the fix, use a scoped `/pr-watch` run.

## An `@claude` comment can push commits, so it is not a harmless review request
The interactive workflow can run with `contents: write`, which lets it commit to the PR branch (2026-10). Use it only when you want an agent that may change the branch. Where the review workflow is triggered by a label, remove and re-add that label instead; a push alone may not start a new review. The label may not exist even though the workflow is installed, so check with `gh label list --search claude-review` and create it if it is missing.

## A review re-run right after a pin bump can use the old pin
A `pull_request` run takes its workflow from the PR's merge ref, which GitHub recomputes lazily; a label event doesn't force it (2026-10). Fetch `gh api repos/<owner>/<repo>/pulls/<n>` first to trigger the recompute, then re-run. Confirm the version with `gh api repos/<owner>/<repo>/actions/runs/<id> --jq '.referenced_workflows[].sha'` before judging whether the new pin works. A PR that edits a workflow file gets no hosted review, so a pin bump can't be tested on its own PR (mriechers/github-actions#16).

## A queued review does not prove that a reviewer is running
A process can mark a PR for review and then die, leaving it waiting forever. Before reporting a review as in progress, check that the reviewer process is alive and that its state file was updated recently. Read the live state file by absolute path from the directory the loop runs in; a stale copy inside a repo can make a healthy loop look dead. If the reviewer is down, report that as its own problem. A PR it never picked up is not evidence that it is down.

## `mergeStateStatus: UNSTABLE` with no failing checks is harmless
GitHub's older combined-status API returns `pending` when a commit has no statuses at all. A repo that reports only check-runs can therefore show `UNSTABLE` on every PR (2026-08). Look for a real failure in `repos/<owner>/<repo>/commits/<sha>/check-runs`. If every check-run succeeded and the combined status lists zero statuses, `UNSTABLE` is no reason to hold the merge. `BLOCKED` is the value that means branch protection will refuse.

## "Merge the ready PRs" can be slow, serial work
If a repo requires branches to be up to date and has auto-merge turned off, each merge puts the other open PRs behind again. Every PR then needs a branch update and a full CI run before it can merge. Check `gh pr view <n> --json mergeable,mergeStateStatus` first and tell the user the real cost. Merge one at a time, and re-check the next PR after each merge.

## `gh pr checks --watch` can exit successfully before any checks exist
Just after `gh pr update-branch` or any other change to the head commit, GitHub may not have registered the new runs. The watch finds an empty list and exits 0, the same code it gives when everything passes (2026-08). Poll `gh pr view <n> --json statusCheckRollup` until the list is not empty, then start watching. Better still, base the merge on `mergeStateStatus` being `CLEAN` rather than on the exit code.

## A copy in an archive folder does not mean a skill is retired
An archive can be a point-in-time snapshot that still includes skills in active use. Decide from the installed skills folder and the session's available-skills list. Before recording that a tool is gone, check whether it is still live: a wrong note is worse than none, because the next session takes it as fact.
