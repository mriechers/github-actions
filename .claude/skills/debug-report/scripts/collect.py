"""Collector for the debug-report skill: reads a session's job folders and plugin, writes metadata.json and
ledgers.json into WORK, and in Claude Code also transcript.md. Read-only outside WORK: it never writes into a
job folder or the outputs.

Two surfaces. Cowork keeps no transcript on disk and syncs plugins under ~/.claude/plugins/synced. Claude Code
keeps the session as ~/.claude/projects/<project>/<session id>.jsonl and lists plugins in
~/.claude/plugins/installed_plugins.json. The surface is "claude-code" when that session file is found.

DEBUG_REPORT_FS_ROOT (tests only) prefixes every fixed system path (/mnt/user-data, /home/claude, /tmp and the
lock-file glob), so a test can build a fake filesystem. Unset, the collector reads the real paths.
"""
import argparse, datetime, fnmatch, glob, hashlib, json, os, pathlib, re, shutil, subprocess, sys

ap = argparse.ArgumentParser()
ap.add_argument("work")
ap.add_argument("--plugin", default="", help="the plugin that drove the session, if any: name or name@marketplace")
ap.add_argument("--keep-caption", action="store_true", help="also copy caption files (.srt/.scc/.vtt)")
a = ap.parse_args()
FS = os.environ.get("DEBUG_REPORT_FS_ROOT", "").rstrip("/")
work = pathlib.Path(a.work)
work.mkdir(parents=True, exist_ok=True)
home = pathlib.Path.home()
CAPTION = (".srt", ".scc", ".vtt")
AIRTABLE_ID = re.compile(r"(rec|fld|tbl|app|viw|sel)[A-Za-z0-9]{14}")
NAME_OK = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}")
notes, symlinks = [], []
known_opts = set()   # option names the driving plugin's own files spell out; filled once the driver is known

def iso(ts): return datetime.datetime.fromtimestamp(ts).astimezone().isoformat(timespec="seconds")
def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def readjson(p):
    try: return json.loads(pathlib.Path(p).read_text())
    except Exception: return None
def safe(v):
    """For fields the plugin's own code writes (script, subcommand, skill): pass enum-like values, turn anything
    else into a length. Lowercase and short is NOT proof of no content: "smith" passes here, so values the agent
    or the user can supply (argv, error) go through arg() and err(), and build fields through ver() and commit()."""
    if v is None or isinstance(v, (bool, int, float)): return v
    s = str(v)
    if AIRTABLE_ID.fullmatch(s): return "<record id>"
    return s if re.fullmatch(r"[a-z0-9][a-z0-9_.:/-]{0,39}", s) else f"<{len(s)} chars>"
def arg(v):
    """An argv word passes only if it is a short number ("3", "0.5"; six digits at most, so not a phone number
    or an ID) or an option name the driving plugin's own files
    spell out ("--job"). An option-shaped word the plugin never names ("--smith") is content: it becomes a
    length, and so does every option when no plugin was named."""
    if v is None or isinstance(v, (bool, int, float)): return v
    s = str(v)
    if AIRTABLE_ID.fullmatch(s): return "<record id>"
    if re.fullmatch(r"[0-9]{1,6}(\.[0-9]{1,6})?", s) or s in known_opts: return s
    return f"<{len(s)} chars>"
def ver(v):
    """A version: dotted numbers with an optional suffix ("0.3.0", "1.2.0-rc1"). A word is not a version."""
    if v is None or isinstance(v, (bool, int, float)): return v
    s = str(v)
    return s if re.fullmatch(r"[0-9]{1,6}(\.[0-9]{1,6}){1,3}([-+][0-9a-z.]{1,20})?", s) else f"<{len(s)} chars>"
def commit(v):
    """A commit: 7 to 40 hex characters."""
    if v is None or isinstance(v, (bool, int, float)): return v
    s = str(v)
    return s if re.fullmatch(r"[0-9a-f]{7,40}", s) else f"<{len(s)} chars>"
def err(v):
    """`error` is documented as an exception class name; pass only that shape ("ValueError", "TimeoutExpired")."""
    if v is None: return None
    s = str(v)
    return s if re.fullmatch(r"(?:[A-Za-z_][A-Za-z0-9_]*\.)*[A-Z][A-Za-z0-9]*(?:Error|Exception|Expired|Exit|Interrupt|Timeout)",
                             s) else f"<{len(s)} chars>"
def skill_name(v):
    """A skill name passes only if the driving plugin ships a skill of that name."""
    if v is None: return None
    if not driver: return safe(v)
    return v if v in driver["skills"] else f"<{len(str(v))} chars>"
def opaque(v):
    """A job value with no declared `allowed` list: its type and size, never the value."""
    if v is None or isinstance(v, (bool, int, float)): return v
    return "<record id>" if AIRTABLE_ID.fullmatch(str(v)) else f"<{len(str(v))} chars>"
def ts(s):
    """Always timezone-aware (a naive stamp is read as UTC), so two stamps can always be subtracted."""
    try: d = datetime.datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except Exception: return None
    return d if d.tzinfo else d.replace(tzinfo=datetime.timezone.utc)
def num(v):
    """A numeric run-log field: a number passes, anything else becomes a length."""
    return v if v is None or (isinstance(v, (int, float)) and not isinstance(v, bool)) else opaque(v)
def inside(child, parent):
    """True when child, with links resolved, is parent or sits under it."""
    c, p = os.path.realpath(child), os.path.realpath(parent)
    return c == p or c.startswith(p.rstrip("/") + "/")

# --- session metadata (safe fields only: no email, tokens, account or org IDs) ---
m = {"report_generated": datetime.datetime.now().astimezone().isoformat(timespec="seconds")}
locks = glob.glob(FS + "/tmp/environment-manager-cse_*.lock")
if locks:
    sid = os.path.basename(locks[0])[len("environment-manager-cse_"):-len(".lock")]
    m["claude_session_id"] = "session_" + sid
    m["claude_session_url"] = "https://claude.ai/code/session_" + sid
m["agent_session_id"] = os.environ.get("CLAUDE_CODE_SESSION_ID")
for k, env in [("claude_code_version", "CLAUDE_CODE_VERSION"), ("entrypoint", "CLAUDE_CODE_ENTRYPOINT"),
               ("environment_type", "CLAUDE_CODE_REMOTE_ENVIRONMENT_TYPE"),
               ("container_id", "CLAUDE_CODE_CONTAINER_ID"), ("effort", "CLAUDE_EFFORT")]:
    m[k] = os.environ.get(env)
m["outputs_dir"] = next((d for d in [FS + "/mnt/user-data/outputs", str(home / "mnt/outputs")] if os.path.isdir(d)), None)

# --- Claude Code: the session file on disk. The id is checked before it goes into a glob. ---
session_file = None
asid = m["agent_session_id"] or ""
if re.fullmatch(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}", asid):
    hits = sorted(home.glob(f".claude/projects/*/{asid}.jsonl"))
    session_file = next((h for h in hits if h.is_file() and not h.is_symlink()), None)
m["surface"] = "claude-code" if session_file else "cowork"

# --- installed plugins and skills, with build identity ---
def plugin_record(root, fallback_name, extra):
    """One installed plugin. Its skills are the folders plugin.json lists, or skills/* when it lists none."""
    root = pathlib.Path(root)
    info = readjson(root / ".claude-plugin" / "plugin.json") or {}
    listed = info.get("skills")
    if isinstance(listed, list):
        dirs = [root / str(s) for s in listed]
    else:
        dirs = sorted(d for d in (root / "skills").glob("*") if d.is_dir())
    # a listed path that climbs out of the plugin through parent folders is dropped, not followed
    dirs = [d for d in dirs if d.is_dir() and inside(d, root) and NAME_OK.fullmatch(d.name)]
    skill_dirs = {d.name: d for d in dirs}
    builds = {}
    for s, d in skill_dirs.items():
        b = readjson(d / "reference" / "BUILD.json") or readjson(d / "BUILD.json")
        if b is not None: builds[s] = b
    uniq = {json.dumps(b, sort_keys=True) for b in builds.values()}
    name = info.get("name", fallback_name)
    return {"name": name if isinstance(name, str) else fallback_name, "version": info.get("version"),
            "path": str(root), "skills": sorted(skill_dirs),
            "skill_dirs": {s: os.path.relpath(d, root) for s, d in sorted(skill_dirs.items())},
            "build": json.loads(next(iter(uniq))) if len(uniq) == 1 else (builds or None),
            "build_mismatch": len(uniq) > 1, **extra}

plugins = []
for man in home.glob(".claude/plugins/synced/*/manifest.json"):          # Cowork
    for p in (readjson(man) or {}).get("plugins", []):
        pname = p.get("name") if isinstance(p, dict) else None
        if not isinstance(pname, str) or not NAME_OK.fullmatch(pname):   # the name becomes a path: one plain part only
            notes.append("a synced plugin with an unusable name was skipped"); continue
        plugins.append(plugin_record(man.parent / pname, pname,
                                     {"updated": p.get("updatedAt"), "marketplace": p.get("marketplaceName")}))
installed = readjson(home / ".claude/plugins/installed_plugins.json") or {}   # Claude Code
for pid, recs in (installed.get("plugins") or {}).items() if isinstance(installed.get("plugins"), dict) else []:
    for r in recs if isinstance(recs, list) else []:
        root = r.get("installPath") if isinstance(r, dict) else None
        if not isinstance(root, str) or not os.path.isdir(root): continue    # a stale record: the folder is gone
        if not inside(root, home / ".claude" / "plugins") or os.path.realpath(root) == os.path.realpath(home / ".claude" / "plugins"):
            # a path, or a link, that leads out of the plugin folder would have the snapshot copy that place
            notes.append("an installed-plugin record points outside ~/.claude/plugins and was skipped"); continue
        pname, _, market = str(pid).partition("@")
        plugins.append(plugin_record(root, pname, {"updated": r.get("lastUpdated"), "marketplace": market or None,
                                                   "install_commit": commit(r.get("gitCommitSha")),
                                                   "install_version": r.get("version"), "scope": r.get("scope")}))
m["installed_plugins"] = plugins
m["installed_skills"] = []
for man in home.glob(".claude/skills/synced/*/manifest.json"):
    for s in (readjson(man) or {}).get("skills", []):
        m["installed_skills"].append({"name": s.get("name"), "source": s.get("source"),
                                      "updated": s.get("updatedAt"), "path": str(man.parent / s.get("name", ""))})
want, _, want_market = a.plugin.partition("@")
cands = [p for p in plugins if p["name"] == want and (not want_market or p.get("marketplace") == want_market)]
cands.sort(key=lambda p: str(p.get("updated") or ""), reverse=True)
driver = cands[0] if cands else None
if a.plugin and not driver: notes.append(f"plugin '{a.plugin}' not found among installed plugins")
if len(cands) > 1:
    notes.append(f"plugin '{want}' is installed from {len(cands)} places ("
                 + ", ".join(str(p.get("marketplace")) for p in cands)
                 + f"); took the most recently updated, {driver.get('marketplace')}. Pass name@marketplace to choose")
def skill_dir(s): return pathlib.Path(driver["path"]) / driver["skill_dirs"][s]

# --- the plugin's debug.json (optional): how its jobs and run logs look ---
cfg = {}
if driver:
    root = pathlib.Path(driver["path"])
    for c in [root / "debug.json", *[skill_dir(s) / "reference" / "debug.json" for s in driver["skills"]],
              *[skill_dir(s) / "debug.json" for s in driver["skills"]]]:
        if c.exists():
            cfg = readjson(c)
            if not isinstance(cfg, dict):
                notes.append(f"{c.name} in the plugin is not a JSON object"); cfg = {}
            else: m["plugin_debug_config"] = str(c.relative_to(root))
            break
    # option names the plugin's own scripts and instructions spell out: the only argv options arg() lets through
    for s in driver["skills"]:
        for p in skill_dir(s).rglob("*"):
            if p.suffix in (".py", ".sh", ".md", ".js", ".mjs", ".ts") and p.is_file() and not p.is_symlink() \
               and p.stat().st_size < 1_000_000:
                known_opts.update(re.findall(r"(?<![\w-])--?[a-z][a-z0-9-]{0,39}(?![\w-])", p.read_text(errors="ignore")))
job_globs = cfg.get("job_files", ["*.job.json"])
log_globs = cfg.get("run_logs", ["*.runs.jsonl"])
gap_s = cfg.get("stop_gap_seconds", 90)
m["untruncated_commands"] = cfg.get("untruncated_commands", [])
m["connectors_to_report"] = cfg.get("connectors", [])

# --- which skill's instructions name which other skill (for the skill-load ledger) ---
if driver:
    named_by = {s: [] for s in driver["skills"]}
    for s in driver["skills"]:
        sk = skill_dir(s) / "SKILL.md"
        text = sk.read_text(errors="ignore") if sk.exists() else ""
        for other in driver["skills"]:
            if other != s and re.search(rf"(?<![\w-]){re.escape(other)}(?![\w-])", text):
                named_by[other].append(s)
    m["skill_named_by"] = named_by
    # The folder name comes from plugin.json, which the plugin's author wrote: keep it to one plain path part,
    # so a name that climbs through parent folders cannot place the copy outside WORK.
    snap = re.sub(r"[^A-Za-z0-9._-]", "_", str(driver["name"])).strip(".") or "plugin"
    # No symlink goes into the snapshot, not even as a link: the plugin's author chooses where it points, and
    # a link kept as a link is followed by whatever zips the folder later. Each is listed, like those in a job.
    def snap_ignore(dirpath, names):
        out = {n for n in names if n in (".in_use", ".git", "node_modules")}
        for n in names:
            if (pathlib.Path(dirpath) / n).is_symlink():
                out.add(n); symlinks.append(str(pathlib.Path(dirpath) / n))
        return out
    shutil.copytree(driver["path"], work / "skill-snapshot" / snap, dirs_exist_ok=True, ignore=snap_ignore)

# --- Claude Code: write transcript.md from the session file ---
# The session file is never copied: besides the conversation it holds account and organisation IDs and raw
# API request records. Only the user and assistant turns of the main conversation are read.
SECRET = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)"
    # the look-behinds keep ordinary hyphenated words whole ("task-management-dashboard-redesign")
    r"|(?<![A-Za-z0-9])sk-[A-Za-z0-9_-]{20,}|(?<![A-Za-z0-9])[sr]k_(?:live|test)_[A-Za-z0-9]{16,}|AIza[0-9A-Za-z_-]{35}"
    r"|gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}"
    r"|AKIA[0-9A-Z]{16}|xox[abprs]-[A-Za-z0-9-]{10,}|eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"
    r"|(?i:bearer)\s+[A-Za-z0-9._~+/=-]{20,}"
    r"|(?i:(?:api[_-]?key|secret|token|passw(?:or)?d)[\"']?\s*[=:]\s*[\"']?)[^\s\"',;]{12,}", re.S)
redactions = 0
def red(text):
    """Replace secret-shaped strings. Always called on the whole text, before any cutting: a key that loses its
    last line to a cut would no longer look like a key."""
    global redactions
    text, n = SECRET.subn("[REDACTED]", str(text))
    redactions += n
    return text
def clip(text, keep_all=False, head=10, tail=10, limit=40):
    """Redact, then cut long text to its first and last lines. keep_all cuts nothing."""
    text = red(text)
    if keep_all: return text
    lines = [l if len(l) <= 2000 else l[:2000] + f" … [line cut: {len(l)} chars]" for l in text.splitlines()]
    if len(lines) <= limit: return "\n".join(lines)
    return "\n".join(lines[:head] + [f"… [truncated: {len(lines)} lines total] …"] + lines[-tail:])
def block_text(c):
    if isinstance(c, str): return c
    out = []
    for b in c if isinstance(c, list) else []:
        if isinstance(b, dict): out.append(b.get("text") if b.get("type") == "text" else f"[{b.get('type')}]")
    return "\n".join(str(x) for x in out)
def fence(text): return "````\n" + text + "\n````"

session_start = None
if session_file:
    out, usage, models = [], {}, set()
    st = {"turns": 0, "tool_calls": 0, "thinking_blocks_left_out": 0, "injected_messages_left_out": 0,
          "subagent_lines_left_out": 0, "unreadable_lines": 0, "compactions": 0}
    first = last = cwd = version = None
    keep_full = set()   # tool calls whose result the plugin asked never to truncate
    with open(session_file, errors="replace") as fh:
        for line in fh:
            try: d = json.loads(line)
            except ValueError: st["unreadable_lines"] += 1; continue
            if not isinstance(d, dict): continue
            t = d.get("type")
            if t == "system" and d.get("subtype") == "compact_boundary":
                st["compactions"] += 1
                out.append(f"> [Compacted here, after turn {st['turns']}: the model went on from a summary, "
                           "not from the turns above]")
                continue
            if t not in ("user", "assistant"): continue
            if d.get("isSidechain"): st["subagent_lines_left_out"] += 1; continue
            msg = d.get("message") if isinstance(d.get("message"), dict) else {}
            c = msg.get("content")
            stamp = d.get("timestamp")
            if stamp: first, last = first or stamp, stamp
            cwd, version = cwd or d.get("cwd"), version or d.get("version")
            if t == "assistant":
                if msg.get("model"): models.add(str(msg["model"]))
                if msg.get("id") and isinstance(msg.get("usage"), dict): usage[msg["id"]] = msg["usage"]
                for b in c if isinstance(c, list) else []:
                    if not isinstance(b, dict): continue
                    if b.get("type") == "text" and str(b.get("text", "")).strip():
                        out.append("### Assistant\n\n" + red(b["text"]))
                    elif b.get("type") == "thinking": st["thinking_blocks_left_out"] += 1
                    elif b.get("type") == "tool_use":
                        st["tool_calls"] += 1
                        inp = b.get("input") if isinstance(b.get("input"), dict) else {}
                        cmd = str(inp.get("command", ""))
                        if any(u and u in cmd for u in m["untruncated_commands"]): keep_full.add(b.get("id"))
                        out.append(f"**Tool:** {b.get('name')}\n\n"
                                   + fence(clip(json.dumps(inp, indent=1, ensure_ascii=False), limit=15, head=15, tail=0)))
            elif d.get("isCompactSummary"):
                out.append("## Summary that replaced the earlier turns\n\n" + fence(clip(block_text(c), keep_all=True)))
            elif d.get("isMeta"): st["injected_messages_left_out"] += 1
            else:
                said = c if isinstance(c, str) else "\n".join(
                    str(b.get("text", "")) for b in c or [] if isinstance(b, dict) and b.get("type") == "text")
                if said.strip():
                    st["turns"] += 1
                    out.append(f"## Turn {st['turns']} — User ({stamp})\n\n" + "\n".join("> " + l for l in red(said).splitlines()))
                for b in c if isinstance(c, list) else []:
                    if isinstance(b, dict) and b.get("type") == "tool_result":
                        full = bool(b.get("is_error")) or b.get("tool_use_id") in keep_full
                        out.append(("**Result (error):**" if b.get("is_error") else "**Result:**") + "\n\n"
                                   + fence(clip(block_text(b.get("content")), keep_all=full)))
    body = "\n\n".join(out)
    head = ("# Transcript\n\n> Written by the collector from the session file on disk, not from the model's memory.\n"
            "> Holds the main conversation: what the user typed, what the assistant showed, each tool call and its\n"
            "> result. Thinking, harness-injected messages and subagent conversations are left out and counted in\n"
            "> metadata.json. Long results are cut to their first and last lines and a tool call's input to its\n"
            "> first 15 lines; errors are kept whole.\n"
            "> Secret-shaped strings are replaced by pattern: a backstop, not a guarantee.\n\n")
    (work / "transcript.md").write_text(head + body + "\n")
    tot = {k: sum(u.get(k) or 0 for u in usage.values() if isinstance(u.get(k), (int, float)))
           for k in ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")}
    side = session_file.parent / asid / "subagents"
    m["transcript"] = {**st, "source": "session file on disk", "written": "transcript.md", "redactions": redactions,
                       "first_timestamp": first, "last_timestamp": last,
                       "subagent_transcripts_left_out": len(list(side.glob("*"))) if side.is_dir() else 0}
    m["usage_from_transcript"] = {"requests": len(usage), **tot}
    m["models"] = sorted(models)
    m["compaction_happened"] = st["compactions"] > 0
    m["session_cwd"] = cwd
    m["claude_code_version"] = m["claude_code_version"] or version
    m["session_started"] = first
    t0 = ts(first)
    session_start = t0.timestamp() if t0 else None
    # the zip holds real content and the session's folder is usually a repo: deliver it somewhere else
    m["deliver_dir"] = str(home / "Downloads") if (home / "Downloads").is_dir() else str(home)
else:
    starts = [p.stat().st_mtime for p in [home / ".claude.json", *home.glob(".claude/sessions/*.key")] if p.exists()]
    session_start = min(starts) if starts else None
    m["deliver_dir"] = m["outputs_dir"]
m["session_container_started"] = iso(session_start) if session_start else None

# --- copy outputs, then every job folder found elsewhere ---
skipped, hardlinks = [], []
def ignore(dirpath, names):
    out = {n for n in names if n.startswith("debug-report_") or n == ".in_use"}
    for n in names:   # a symlink or a hard link could be a file from anywhere on disk; never take one into the report
        p = pathlib.Path(dirpath) / n
        if p.is_symlink():
            out.add(n); symlinks.append(str(p))
        elif p.is_file() and p.stat().st_nlink > 1:
            out.add(n); hardlinks.append(str(p))
    if not a.keep_caption:
        for n in names:
            p = pathlib.Path(dirpath) / n
            if n.lower().endswith(CAPTION) and p.is_file() and n not in out:
                out.add(n)
                skipped.append({"path": str(p), "bytes": p.stat().st_size, "sha256": sha(p)})
    return out

dest = work / "outputs"; dest.mkdir(parents=True, exist_ok=True)
if m["outputs_dir"]:
    shutil.copytree(m["outputs_dir"], dest, dirs_exist_ok=True, ignore=ignore)
out_real = os.path.realpath(m["outputs_dir"]) if m["outputs_dir"] else None

TMP = FS + "/tmp"
here = os.getcwd()
if inside(home, here):
    # six folders deep from the home folder, or from anywhere above it, reaches most of what a person keeps
    notes.append("the current folder is the home folder or a folder above it, so it was not searched for job "
                 "files; run from the job's folder")
    here = None
roots = [m["outputs_dir"], FS + "/mnt/user-data/uploads", FS + "/mnt/user-data/working", FS + "/home/claude",
         here, TMP]
root_set = {os.path.realpath(r) for r in roots if r}
SKIP = {".cache", ".npm", ".git", "node_modules", "__pycache__", "skill-snapshot"}
def walk(root, max_depth=6):
    base = root.rstrip("/").count("/")
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP and not d.startswith("debug-report")
                       and dirpath.count("/") - base < max_depth]
        for fn in filenames: yield os.path.join(dirpath, fn)
def stem(name, globs):
    """NAME for a file matching a '*<suffix>' pattern, else None."""
    for g in globs:
        if g.startswith("*") and "*" not in g[1:] and name.endswith(g[1:]): return name[: -len(g) + 1]
    return None
found = {}  # folder -> set of NAMEs
for r in filter(None, roots):
    if not os.path.isdir(r): continue
    for p in walk(r):
        name = os.path.basename(p)
        if not any(fnmatch.fnmatch(name, g) for g in job_globs + log_globs): continue
        if os.path.islink(p): symlinks.append(p); continue   # its target's folder could be anywhere
        if r == TMP and session_start and os.path.getmtime(p) < session_start: continue  # older sessions/tests
        real = os.path.realpath(p)
        found.setdefault(os.path.dirname(real), set()).add(stem(name, job_globs + log_globs) or name)
folders = sorted(found)
ledgers = {"jobs": [], "notes": notes}
for folder in folders:
    f = pathlib.Path(folder)
    # in a shared folder (uploads, home, /tmp...) take only the job's own NAME.* files, not everything beside it
    shared = folder in root_set
    names = found[folder]
    # the app prefixes uploads with 8 hex characters ("1a2b3c4d-NAME.srt"): that file is still the job's own
    def mine(p): return not shared or any(p.name.startswith(n + ".") or p.name == n
                                          or re.fullmatch(r"[0-9a-f]{8}-" + re.escape(n) + r"\..+", p.name)
                                          for n in names)
    files = []
    for p in sorted(f.rglob("*") if not shared else f.glob("*")):
        if not mine(p): continue
        # a symlink, or anything under a symlinked folder, could resolve outside the job: list it, never copy it
        if p.is_symlink() or os.path.realpath(p) != os.path.join(os.path.realpath(f), str(p.relative_to(f))):
            if p.is_symlink(): symlinks.append(str(p))
            continue
        if not p.is_file(): continue
        # a hard link is the same file under a second name, and that file may live outside the job
        if p.stat().st_nlink > 1: hardlinks.append(str(p)); continue
        files.append(p)
    if out_real and (folder + "/").startswith(out_real + "/"):
        in_report = "outputs/" + os.path.relpath(folder, out_real)
    else:
        sub = (f.name if not shared else sorted(names)[0]).strip(".").replace("/", "_") or "job"
        target = dest / "job" if len(folders) == 1 else dest / "job" / sub
        for p in files:
            rel = p.relative_to(f)
            if p.name.startswith("debug-report_") or ".in_use" in rel.parts: continue
            if not a.keep_caption and p.name.lower().endswith(CAPTION):
                skipped.append({"path": str(p), "bytes": p.stat().st_size, "sha256": sha(p)}); continue
            (target / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, target / rel)
        in_report = str(target.relative_to(work))
    job = {"folder": folder, "shared_folder": shared, "names": sorted(names), "in_report": in_report}
    label = ", ".join(sorted(names)) if shared else f.name

    # file inventory: names, sizes, hashes, times; never contents
    job["inventory"] = [{"file": str(p.relative_to(f)), "bytes": p.stat().st_size, "sha256": sha(p),
                         "modified": iso(p.stat().st_mtime)} for p in files]

    # run log -> script runs, skill loads, possible stops, builds seen
    logs = sorted({p for g in log_globs for p in f.glob(g) if p in files})
    runs, bad = [], 0
    for lp in logs:
        for line in lp.read_text(errors="replace").splitlines():
            if not line.strip(): continue
            try:
                d = json.loads(line)
                if not isinstance(d, dict): raise ValueError
            except ValueError:
                bad += 1; continue
            # the raw log is copied into outputs/job; here every word must be enum-like (see safe)
            argv = [arg(x) for x in (d.get("argv") or [])]
            t = ts(d.get("ts"))
            runs.append({"ts": t.isoformat() if t else opaque(d.get("ts")), "command": " ".join(str(x) for x in
                         [safe(d.get("script")), safe(d.get("subcommand")), *argv] if x),
                         "skill": skill_name(d.get("skill")), "exit_code": num(d.get("exit_code")), "error": err(d.get("error")),
                         "stdout_bytes": num(d.get("stdout_bytes")), "stderr_bytes": num(d.get("stderr_bytes")),
                         "wall_ms": num(d.get("wall_ms")), "build": [ver(d.get("suite_version")), commit(d.get("commit"))]})
    job["run_log"] = [p.name for p in logs] or None
    if not logs:
        notes.append(f"{label}: no run log (older build, or the plugin doesn't keep one); script runs are recalled")
    if bad: notes.append(f"{label}: skipped {bad} unreadable run-log line(s)")
    job["script_runs"] = runs
    gaps = []
    for i, (prev, nxt) in enumerate(zip(runs, runs[1:]), start=1):
        t0, t1 = ts(prev["ts"]), ts(nxt["ts"])
        if t0 and t1:
            idle = (t1 - t0).total_seconds() - (prev["wall_ms"] if isinstance(prev["wall_ms"], (int, float)) else 0) / 1000
            if idle > gap_s:
                gaps.append({"after_run": i, "idle_seconds": round(idle),
                             "label": "possible stop or long model step"})
    job["possible_stops"] = gaps
    seen = sorted({r["skill"] for r in runs if r["skill"]})
    all_skills = driver["skills"] if driver else seen
    job["skill_loads"] = [{"skill": s, "loaded": s in seen,
                           "runs": sum(1 for r in runs if r["skill"] == s)} for s in all_skills]
    job["builds_in_log"] = sorted({tuple(r["build"]) for r in runs if any(r["build"])}, key=str)
    if driver and isinstance(driver.get("build"), dict) and job["builds_in_log"]:
        cur = (ver(driver["build"].get("version")), commit(driver["build"].get("commit")))
        if any(tuple(b) != cur for b in job["builds_in_log"]):
            notes.append(f"{label}: run log shows a build other than the one installed now")

    # job-file summary from the plugin's debug.json rules: counts and enum-like values only
    summary = []
    jfiles = sorted({p for g in job_globs for p in f.glob(g) if p in files})
    jdata = readjson(jfiles[0]) if jfiles else None
    if jfiles and jdata is None: notes.append(f"{jfiles[0].name}: not valid JSON")
    for rule in cfg.get("job_summary", []):
        node = jdata
        for key in str(rule.get("path", "")).split("."):
            if isinstance(node, dict): node = node.get(key)
            elif isinstance(node, list) and key.isdigit() and int(key) < len(node): node = node[int(key)]
            else: node = None
        row = {"label": rule.get("label", rule.get("path")), "path": rule.get("path")}
        allowed = rule.get("allowed")  # optional list of known values; anything else is reported as "<other>"
        val = (lambda v: v if v in allowed else "<other>") if allowed else opaque
        if node is None: row["value"] = "missing"
        elif rule.get("count_by"):
            items = node.values() if isinstance(node, dict) else node if isinstance(node, list) else []
            counts = {}
            for it in items:
                k = val(it.get(rule["count_by"]) if isinstance(it, dict) else None)
                counts[str(k)] = counts.get(str(k), 0) + 1
            row["counts"] = counts
        elif isinstance(node, (list, dict)): row["count"] = len(node)
        else: row["value"] = val(node)
        summary.append(row)
    job["job_summary"] = summary
    ledgers["jobs"].append(job)
m["caption_files_left_out"] = skipped
m["symlinks_left_out"] = sorted(set(symlinks))
m["hardlinks_left_out"] = sorted(set(hardlinks))

# --- usage, if the agent saved it (from the explain-usage skill) ---
usage = readjson(work / "usage.json")
if usage:
    m["usage"] = usage
    m["compaction_happened"] = m.get("compaction_happened") or "summary" in {g.get("group") for g in usage.get("groups", [])}

# --- optional plugin hook for anything the rules above can't express ---
if driver:
    hooks = sorted(h for h in (skill_dir(s) / "scripts" / "debug_report.py" for s in driver["skills"]) if h.is_file())
    if hooks:
        args = [sys.executable, "-I", str(hooks[0]), "--json"]
        jf = [p for j in ledgers["jobs"] for g in job_globs for p in pathlib.Path(j["folder"]).glob(g)]
        if jf: args += ["--job", str(jf[0])]
        try:
            r = subprocess.run(args, capture_output=True, text=True, timeout=120)
            m["plugin_hook"] = {"script": str(hooks[0]), "exit_code": r.returncode}
            (work / "plugin-debug.json").write_text(r.stdout)
            try: json.loads(r.stdout)
            except ValueError: m["plugin_hook"]["error"] = "stdout is not valid JSON"
        except Exception as e:
            m["plugin_hook"] = {"script": str(hooks[0]), "error": repr(e)}

(work / "metadata.json").write_text(json.dumps(m, indent=2))
(work / "ledgers.json").write_text(json.dumps(ledgers, indent=2))
print(json.dumps({
    "surface": m["surface"], "claude_session_id": m.get("claude_session_id") or m.get("agent_session_id"),
    "report_generated": m["report_generated"],
    "driver": {k: driver.get(k) for k in ["name", "version", "marketplace", "install_commit", "build", "build_mismatch"]} if driver else None,
    "plugin_debug_config": m.get("plugin_debug_config"), "plugin_hook": m.get("plugin_hook"),
    "transcript": m.get("transcript"), "usage_from_transcript": m.get("usage_from_transcript"),
    "deliver_dir": m.get("deliver_dir"),
    "compaction_happened": m.get("compaction_happened"), "caption_files_left_out": len(skipped),
    "symlinks_left_out": len(m["symlinks_left_out"]), "hardlinks_left_out": len(m["hardlinks_left_out"]),
    "jobs": [{"in_report": j["in_report"], "files": len(j["inventory"]), "run_log": j["run_log"],
              "script_runs": len(j["script_runs"]), "possible_stops": len(j["possible_stops"]),
              "skills_loaded": [s["skill"] for s in j["skill_loads"] if s["loaded"]]} for j in ledgers["jobs"]],
    "notes": notes}, indent=2))
