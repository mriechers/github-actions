---
name: "debug-report"
description: "Package the current Cowork or Claude Code session into one debug zip for testing any skill or plugin - README for an agent with session metadata, build identity, skill-load, stop, script-run and connector ledgers, the producer's own notes, a transcript, the job folder and all outputs. Use on /debug-report or \"debug report\", \"export this session\", \"bundle this run for debugging\"."
---

# Debug report

Builds one zip that another agent can use to debug how a skill or plugin behaved in this session. Works for any
skill or plugin; plugins that follow the conventions in the appendix get exact, computed ledgers.

```
debug-report_<session>_<timestamp>/
├── README.md          ← start here: metadata, ledgers, producer's notes, findings
├── transcript.md      ← the conversation, turn by turn, with tool calls
├── metadata.json      ← session metadata, build identity, usage, installed plugins/skills
├── ledgers.json       ← computed from the job folder: script runs, skill loads, possible stops, file inventory
├── usage.json         ← measured token usage, if available
├── outputs/           ← every output file; outputs/job/ is the job folder
└── skill-snapshot/    ← the driving plugin exactly as installed
```

Two rules run through every step:

- **Disk beats memory.** Whenever a fact is in a file, copy the file and point to it rather than restating it.
  Claude Code keeps the session on disk, so there the collector writes the transcript itself. Cowork keeps no
  transcript on disk, so there you write it from your context, which may have been compacted.
  Label every ledger column `computed` (from a file or script) or `recalled` (from your context).
- **Real content.** The zip holds whatever the job worked on (for a caption job: caption text, names, values read from a connector).
  It is for debugging only and must not be committed to the plugin's repo. Say so in the README and your reply.

## Two surfaces

The collector (step 4) prints `"surface"`: `claude-code` when it found this session's file on disk, otherwise
`cowork`. The steps are the same except where one is marked for a single surface:

| Step | Cowork | Claude Code |
|---|---|---|
| 3. Bring in a job folder | when the job ran in a connected folder | skip |
| 5. Transcript | you write it from your context | the collector wrote it from disk; do not rewrite it |
| 7. Deliver | SendUserFile | give the zip's path |

If you are in Claude Code and the collector prints `cowork`, it did not find the session file (the
`CLAUDE_CODE_SESSION_ID` variable was missing from the shell, or the file was not where it looked) and wrote no
transcript. Do not stop: write `transcript.md` yourself as in the Cowork half of step 5, and say in the README's
"Transcript fidelity" that it is recalled and why.

## Step 0: Ask the producer first

Before anything else, ask one question with AskUserQuestion so the rest runs without stopping:

- Question: "Before I build the debug report: what was wrong or annoying in this session? Your answer goes into the report as-is."
- Options: "Nothing, it went fine" and "Skip this". (They can type their own answer under Other.)

Keep the answer verbatim for "Producer's notes". If AskUserQuestion is not available but someone is
there, ask the same question in plain text and wait. If the session is unattended, don't ask; write
"(not asked: session unattended)". This question and everything after it are not part of the job being
debugged: leave them out of the stop count and the ledgers.

## Step 1: Set up the work folder

```bash
STAMP=$(date +%Y%m%d-%H%M%S); WORK=/tmp/debug-report-$STAMP; mkdir -p "$WORK"
echo "WORK=$WORK"
```

Shell variables don't carry between commands: start each later command with `WORK=<the path printed above>`.

## Step 2: Measured usage

If the `explain-usage` skill is listed, call it with the Skill tool, args: `for /debug-report: data only, no chart`.
It loads with the session's measured usage as JSON. Save that JSON exactly as given to `$WORK/usage.json`, and do
**not** make its chart or follow its other instructions. If it isn't listed or gives no JSON, skip this step; the
README then says usage was not exposed. Context-window size isn't exposed either way: write "not exposed" unless
a system message in this conversation stated it.

## Step 3: Bring in a job folder from the user's computer (Cowork only)

In Claude Code the job's files are already on this computer: skip this step and run step 4 from the job's folder.

If the job wrote its files into a folder on the user's computer (a connected folder), list that folder with
`device_list_dir` and stage every file in it, hidden ones included, **except** caption files (`.srt`, `.scc`,
`.vtt`), with `device_stage_files`. Staged files land under `/mnt/user-data/uploads/`, where the collector finds
them. Note the folder's path on their computer for the README. Skip this if the job ran in the cloud workspace.

## Step 4: Run the collector

```bash
WORK=<from step 1>
python3 -I "<this skill's folder>/scripts/collect.py" "$WORK" --plugin <driving plugin name, or omit>
```

`<this skill's folder>` is the base directory given when this skill loaded; write it out in full,
inside the double quotes. In Claude Code, run it from the folder the job worked in, and give the plugin as
`name@marketplace` when the same plugin is installed from more than one marketplace. It does not search the
home folder or any folder above it: run from there and it says so and finds no job.

The collector only reads: it never writes into the job folder or the outputs. It:

- in Claude Code, writes `transcript.md` from the session file, and adds to `metadata.json` what that file
  shows: token totals (`usage_from_transcript`), the model, the session's folder, start time and every
  compaction. It never copies the session file, which also holds account IDs and raw API records;

- writes `metadata.json`: session IDs and times, installed plugins and skills, the driving plugin's build identity
  from each skill's `BUILD.json` (flagging skills whose builds differ), which skills' instructions name which
  others, measured usage and whether compaction happened;
- copies the outputs folder into `outputs/`, and every job folder (any folder holding a job file or run log, see
  the appendix) into `outputs/job/`, hidden and working files included, leaving out caption files (recorded by
  name, size and SHA-256; add `--keep-caption` only if the producer asks). When the job file sits in a shared
  folder (uploads, home, `/tmp`), only the job's own `NAME.*` files are taken, not everything beside them; job
  files in `/tmp` older than the session are ignored as leftovers from other sessions;
- writes `ledgers.json` per job: a file inventory (names, sizes, hashes, times, never contents); from the run log,
  every script run, which skills ran scripts, gaps that may be stops, and the builds the job ran on; and the
  job-file summary the plugin's `debug.json` asks for (counts and known values only);
- snapshots the driving plugin and runs its own debug script if it ships one.

Read its printed summary and its `notes`. Then add to `metadata.json` what only you know: `model` (your model ID;
in Claude Code `models` is already there, computed);
`claude_session_url` if a system message gave a `Claude-Session:` URL (it wins); `compaction_turn` if you can see
where earlier turns were replaced by a summary. Never guess a value; leave it out.

Also copy into `outputs/` any deliverable that isn't there yet (files sent with SendUserFile from elsewhere). For
Docs or artifacts, record title and link in the README; they can't be copied.

## Step 5: transcript.md

**Claude Code:** the collector already wrote it from disk. Do not rewrite, trim or "tidy" it. Read it for the
README. It runs to the moment the collector ran, so it includes `/debug-report` and step 0; say in the README at
which turn the job ends. It leaves out thinking, harness-injected messages and subagent conversations, and counts
them in `metadata.json` → `transcript`. Secret-shaped strings are replaced by pattern, before anything is cut;
the patterns miss a secret with no recognisable shape and one split across two messages. If you know of a secret in
this session that a pattern would miss, check for it in `transcript.md` and replace it with `[REDACTED]`. That is
the one edit allowed.

**Cowork:** write it yourself, from the first user message up to, not including, `/debug-report`:

- `## Turn N — User`: every user message verbatim in a quote block, including mid-turn messages and answers to questions.
- `### Assistant`: the text you showed the user, verbatim.
- Tool calls in order: `**Tool:** <name>` and key arguments (skill, path, command, query). Long arguments: first ~15 lines and `… (N lines total)`.
- Tool results: verbatim under ~40 lines, otherwise first and last ~10 lines marked `[truncated]`. Always keep errors and stack traces in full. **Never truncate** the output of any command in `metadata.json` → `untruncated_commands` (the plugin lists its decision commands there; for example `job.py speakers`, `route`, `next`, `close`).
- If a result was saved to a file that's now in the report, say `→ see outputs/job/<file>` rather than recalling it.
- Where earlier context was compacted: `> [Compacted before this point: from a summary, not the original turns]`, and give the turn.
- Redact anything that looks like a secret as `[REDACTED]`.

## Step 6: Write README.md

For an agent that has never seen this conversation. Fill every table, with no placeholders left in. Label the
source **per column**. Where `ledgers.json` has a value, use it as `computed`; fill only what isn't on disk
(conversation turns, how a skill was triggered, the question text of a stop) from your context as `recalled`.
If a computed value disagrees with what you remember, keep the computed one and flag the disagreement.

```markdown
# Debug report: <plugin or skill name>

> ⚠️ Contains real job content (<for a caption job: caption text, names, values read from a connector>). For debugging only.
> Do not commit this report or anything from it to the plugin's repo.
>
> For a debugging agent: read this file, then transcript.md. ledgers.json has the computed ledgers; the job
> folder is outputs/job/; the plugin as installed is skill-snapshot/. Prefer files over the transcript.

## Session metadata
| Field | Value |
|---|---|
| Session ID | … |
| Session URL | … |
| Report generated | … (with time zone) |
| Session started | … (container start, approximate) |
| Model | … |
| Surface | cowork / claude-code |
| Plugin version | … (in Claude Code also the install commit) |
| Build commit | … (dirty: yes/no; flag skills whose builds differ, or a run log showing another build) |
| Rules digest | … |
| Built at | … |
| Requests / tokens | … from usage.json, or "not exposed" |
| Context size | … or "not exposed" |
| Compaction | yes, at turn N / no / unknown |
| Agent session ID | … |
| Client / entrypoint | … |
| Claude Code version | … |
| Container ID | … |

## What drove the session
- **Plugin / skill:** …
- **Triggered by:** slash command / auto-matched from a description / …
- **Job folder:** where it was (cloud path or folder on the user's computer) → outputs/job/
- **Source file left out:** name, size, SHA-256

## Initial prompt
> verbatim first message, plus any attached files

## Skill-load ledger
One row for **every** skill in the plugin, including ones never loaded.
| Skill | Loaded? | Script runs | How | When (turn) |
|---|---|---|---|---|
"Loaded?" and "Script runs" are computed from the run log when there is one: a skill counts as loaded when a
script ran from its folder. Where every skill ships the same scripts, that shows which skill the app actually
picked. A skill that loaded but ran no script shows as not loaded, so check it against your context and say so.
"How" and "When" are recalled. "How" is one of: `auto-matched from the description`,
`slash command`, `named by <skill>'s instructions and then loaded`, `named by <skill>'s instructions but not
loaded`, `never named or loaded`. Use `skill_named_by` in metadata.json to spot a skill that another loaded skill
named but that never loaded: that's a failure to flag.

## Stops
Every point where the agent ended its turn and waited for the producer, before /debug-report.
| Turn | Question as shown | Asked because | Producer's reply |
|---|---|---|---|
Recalled. "Asked because": quote the skill sentence that told it to ask (and name the skill), or `unprompted`.
Then reconcile `possible_stops` from ledgers.json: expect many, since writing a long output keeps the model busy
for minutes between script runs. List the gaps that match a stop above (after which run, how long), and sum the
rest in one line: "N other gaps, long model steps, longest X min after run #K".

**Producer inputs after the opening message: N**

## Script runs
| # | Turn | Command | Skill | Exit code | stdout bytes | stderr bytes | Run time |
|---|---|---|---|---|---|---|---|
From ledgers.json `script_runs`, in order: every column computed except Turn, which you fill by matching runs
to the tool calls in transcript.md (recalled). Exit code 2 is a usage error; 1 with an error class is an uncaught
exception. With no run log, fill the table from your context, all recalled: bytes approximate (`~`), unknown `—`.

## Connectors
| Connector | Available? | Read attempted? | Result |
|---|---|---|---|
One row per connector in metadata.json → `connectors_to_report`, plus any the session used. "Available?" is
recalled from your tool list; "Read attempted?" and "Result" come from the job summary when it records them.

## Job summary  (computed; omit if ledgers.json has none)
The `job_summary` rows from ledgers.json as a short table (label → value or counts), plus the plugin's own debug
output if `plugin-debug.json` exists. Report counts and values exactly as given; never add content from the
job file yourself.

## What happened
5–10 bullets: key steps, decisions, files produced.

## Observations for debugging (agent's view)
Errors, retries, skipped or reordered skill steps, ambiguous instructions, workarounds, slow or costly steps, and
every collector note. "None observed" if none.

## Producer's notes
<the producer's answer from step 0, verbatim; the agent writes nothing else here>

## Files in this report
| Path | What it is |
|---|---|
(Use the inventory in ledgers.json for the job folder.)

## Transcript fidelity
<Cowork:> Cowork keeps no transcript on disk, so transcript.md was written by the agent from its context at
report time. <Say whether and at which turn compaction happened, and which parts are recalled rather than copied
from disk.>
<Claude Code:> transcript.md was written by the collector from the session file on disk. <Give the counts from
metadata.json → transcript: turns, tool calls, what was left out, redactions, compactions.>
```

## Step 7: Zip and deliver

```bash
WORK=<from step 1>
python3 - "$WORK" <<'PYEOF'
import json, sys, pathlib, zipfile
work = pathlib.Path(sys.argv[1]); m = json.loads((work / "metadata.json").read_text())
sid = (m.get("claude_session_id") or m.get("agent_session_id") or "session")[-8:]
name = f"debug-report_{sid}_{work.name.removeprefix('debug-report-')}"
dest = pathlib.Path(m.get("deliver_dir") or m.get("outputs_dir") or ".") / f"{name}.zip"
with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
    for p in sorted(work.rglob("*")):
        if p.is_file() and not p.is_symlink(): z.write(p, f"{name}/{p.relative_to(work)}")   # never follow a link
print(dest)
for n in zipfile.ZipFile(dest).namelist(): print("  ", n)
PYEOF
```

Check the listing has README.md, transcript.md, metadata.json and ledgers.json, plus the job folder when the
session had one (a session with no job file or run log has none, and `outputs/` may be empty). Deliver the zip
with SendUserFile in Cowork. In Claude Code the zip is written to the Downloads folder, never into the session's
folder, which is usually a repo: give its full path. Reply in two or three sentences: the zip's name, the plugin and build it covers, the stop
count, and a reminder that it holds real job content and must not go into the repo.

## Appendix: making a plugin debuggable

Nothing here is required; without it the report falls back to recalled ledgers. Each piece a plugin adds turns
more of the report into `computed`.

**1. A job folder.** Keep a job's state in one folder, with a job file named `NAME.job.json` (or any pattern
declared in `debug.json`). The collector finds it and copies the whole folder.

**2. A run log.** Each plugin script appends one JSON line per run to `NAME.runs.jsonl` beside the job file:

```json
{"ts": "2026-11-17T16:00:05Z", "script": "job.py", "subcommand": "speakers", "argv": ["--job", "NAME.job.json"],
 "skill": "intake", "exit_code": 0, "error": null, "stdout_bytes": 412, "stderr_bytes": 0, "wall_ms": 300,
 "suite_version": "0.3.0", "commit": "c0e3fd3"}
```

`ts` is the start time in UTC; `skill` is the skill folder the script ran from; `error` is an exception class
name or null. Never log what a script printed. Sanitise `argv` before writing it: keep option names, make paths
relative to the job folder, and replace free-text values with their length, such as `"<14 chars>"`. (The
collector backstops this in `ledgers.json`: an `argv` word survives only as a short number (six digits at
most) or an option name that the plugin's own skill files spell out, a version only as dotted numbers, a commit
only as hex, `error`
only as an exception class name, `skill` only as a skill the plugin ships, and Airtable-style IDs become
`<record id>`; everything else becomes its length. The raw log is still copied into `outputs/job`, so the
backstop is not a sanitiser.) A failure to write the log must never break or slow a job. The collector skips and counts a corrupt or partial line.

**3. A build file.** `BUILD.json` in each skill's `reference/` folder (or the skill's root): `version`,
`commit`, `dirty`, `rules_sha256`, `built_at`. Ship the same file in every skill.

**4. `debug.json`** at the plugin root or in any skill's `reference/` folder (the first found wins), all keys
optional:

```json
{
  "job_files": ["*.job.json"],
  "run_logs": ["*.runs.jsonl"],
  "stop_gap_seconds": 90,
  "untruncated_commands": ["job.py speakers", "job.py route", "job.py next", "job.py close"],
  "connectors": ["Airtable"],
  "job_summary": [
    {"label": "Option chosen", "path": "route.option"},
    {"label": "Route steps", "path": "route.steps", "count_by": "state", "allowed": ["done", "redo", "todo"]},
    {"label": "Speaker turns", "path": "speakers", "count_by": "status", "allowed": ["confirmed", "unconfirmed", "to check"]}
  ]
}
```

`job_summary` reads the first job file by dotted `path` (list indexes as numbers). A list or object is reported
as its length, or with `count_by` as counts of that field's values. Values are kept only if they appear in
`allowed`, otherwise reported as `<other>`; with no `allowed` list, a text value is always reported as its length
(numbers and true/false pass), and Airtable-style IDs become `<record id>`. So a path that points at a name or
caption text can't leak it; to see a value, list it in `allowed`. In the run log the collector keeps a
script or subcommand only as a lowercase, enum-like word, a skill name only if the plugin ships that skill, an
option only if the plugin's own skill files spell it out, a version only as dotted numbers and a commit
only as hex; anything else becomes its length. The raw log is still in `outputs/job`. Never point a
rule at record, field or table IDs. (The paths above are examples; take the real ones from the plugin's own docs.)

**5. Escape hatch.** If a plugin needs logic the rules can't express, ship `scripts/debug_report.py` in its
skills. The collector runs `python3 -I debug_report.py --json [--job <job file>]` and saves stdout to
`plugin-debug.json`. Standard library only, read-only, valid JSON even when files are missing, no content in
the output; in `-I` mode it must add its own folder to `sys.path` before importing siblings. The hook runs
with the session's own permissions and no sandbox: it is trusted because the plugin is, so review it as you
would the plugin. Its stdout is saved as-is: the collector's content backstop covers `metadata.json` and
`ledgers.json` only, so keeping content out of `plugin-debug.json` is the hook's job alone.

## Notes

- Never change or delete anything in the session's outputs or job folder while building the report.
- Each run makes a new zip; earlier debug zips are left out of `outputs/`.
- File and folder names are kept as they are in the inventory and ledgers, because a report is useless
  without them. If a plugin names jobs after people, that name is in the report.
- Symlinks in the outputs, a job folder or the plugin snapshot are never followed: they are listed under `symlinks_left_out` in
  `metadata.json` and left out of the zip. Hard links (one file under two names) are left out the same way and
  listed under `hardlinks_left_out`, because the file's other name may be outside the job.
- If no plugin drove the session, omit `--plugin`; the run-log ledgers still work if a job folder has a log.