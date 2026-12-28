#!/usr/bin/env bash
# Tests for bump_pin.py's own logic. No network: the GitHub calls are not exercised here.
set -euo pipefail
cd "$(dirname "$0")"
python3 - <<'PY'
import json, bump_pin as b

OLD, NEW = "a" * 40, "b" * 40
doc = {"plugins": [
    {"name": "local", "source": "./plugins/local", "description": "Local."},
    {"name": "sub", "source": {"source": "git-subdir", "url": "https://github.com/o/r.git", "path": "plugins/sub",
                               "ref": "main", "sha": OLD},
     "description": "💻 Does things. Pinned to o/r @ aaaaaaa, path plugins/sub."},
    {"name": "whole", "source": {"source": "github", "repo": "o/w", "sha": "c" * 40}, "description": "Whole repo."},
]}
text = json.dumps(doc, indent=2, ensure_ascii=False) + "\n"

# Only the one sha and the short sha in that plugin's description change.
out = b.rewrite(text, "sub", OLD, NEW)
changed = [(x, y) for x, y in zip(text.splitlines(), out.splitlines()) if x != y]
assert len(changed) == 2, changed
after = json.loads(out)["plugins"]
assert after[1]["source"]["sha"] == NEW and after[1]["description"].endswith("@ bbbbbbb, path plugins/sub.")
assert after[0] == doc["plugins"][0] and after[2] == doc["plugins"][2]
assert "💻" in out   # real characters stay; nothing is re-encoded

# A pin that is not the one expected is refused instead of guessed at.
try:
    b.rewrite(text, "sub", "d" * 40, NEW)
    raise SystemExit("rewrite accepted a sha the entry is not pinned to")
except ValueError:
    pass

# A description the file spells with escapes is left alone, and the script says so.
import contextlib, io
escaped = json.dumps(doc, indent=2)   # ensure_ascii: the emoji becomes \ud83d\udcbb
err = io.StringIO()
with contextlib.redirect_stderr(err):
    out2 = b.rewrite(escaped, "sub", OLD, NEW)
sub2 = json.loads(out2)["plugins"][1]
assert sub2["source"]["sha"] == NEW and "@ aaaaaaa" in sub2["description"]
assert "::warning::sub:" in err.getvalue() and "aaaaaaa" in err.getvalue()

assert b.source_of(doc["plugins"][1]) == ("o/r", "plugins/sub", "main")
assert b.source_of(doc["plugins"][2]) == ("o/w", "", "")
try:
    b.source_of(doc["plugins"][0])
    raise SystemExit("a local plugin was treated as pinned")
except ValueError:
    pass

files = ["plugins/sub/a.md", "plugins/subway/b.md", "README.md"]
assert b.changed_under(files, "plugins/sub") == ["plugins/sub/a.md"]   # a sibling folder is not the plugin
assert b.changed_under(files, "") == files
# The decision, from compare results as the API returns them.
A, B = "plugins/sub/a.md", "docs/b.md"
f = lambda name, prev=None: {"filename": name, **({"previous_filename": prev} if prev else {})}
assert b.judge(OLD, "identical", [], OLD, "plugins/sub") == (False, OLD, [], False)
assert b.judge(OLD, "ahead", [f(B)], NEW, "plugins/sub") == (False, NEW, [], False)   # repo moved, plugin did not
assert b.judge(OLD, "ahead", [f(A), f(B)], NEW, "plugins/sub") == (True, NEW, [A], False)
assert b.judge(OLD, "ahead", [f(B)], NEW, "") == (True, NEW, [B], False)              # whole-repo plugin
# A file renamed out of the plugin's folder is a change to the plugin.
assert b.judge(OLD, "ahead", [f("docs/a.md", A)], NEW, "plugins/sub") == (True, NEW, [A], False)
# Past the API's cap the list is incomplete: move the pin and say so.
many = [f(f"docs/{i}.md") for i in range(b.COMPARE_FILE_CAP)]
assert b.judge(OLD, "ahead", many, NEW, "plugins/sub") == (True, NEW, [], True)
for status in ("behind", "diverged"):
    try:
        b.judge(OLD, status, [], NEW, "")
        raise SystemExit(f"a {status} branch moved the pin")
    except ValueError:
        pass
print("bump_pin: ok")
PY
