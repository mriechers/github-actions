#!/usr/bin/env bash
# Tests for lint-marketplace.sh: one good fixture, then one broken fixture per rule.
# Each case rebuilds the good marketplace, breaks exactly one thing, and checks
# both the exit status and the message, so a rule cannot pass for the wrong reason.
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
LINT="${LINT:-$HERE/lint-marketplace.sh}"
[ -f "$LINT" ] || LINT="$HERE/../scripts/lint-marketplace.sh"
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
pass=0; fail=0

# A README comfortably over the 40-word floor.
readme(){ printf 'word %.0s' $(seq 1 45) > "$1"; }

# build <dir>: a marketplace with one local code-only plugin and one pinned remote.
build(){
  local r="$1"; rm -rf "$r"
  mkdir -p "$r/.claude-plugin" "$r/plugins/alpha/.claude-plugin"
  cat > "$r/.claude-plugin/marketplace.json" <<'JSON'
{"name":"t-skills","owner":{"name":"T"},"plugins":[
 {"name":"alpha","source":"./plugins/alpha","description":"💻 CODE ONLY · A test plugin."},
 {"name":"beta","source":{"source":"github","repo":"acme/beta","sha":"0123456789abcdef0123456789abcdef01234567"},"description":"💻 CODE ONLY · Remote."}
]}
JSON
  cat > "$r/plugins/alpha/.claude-plugin/plugin.json" <<'JSON'
{"name":"alpha","description":"x","keywords":["surface:code-only"]}
JSON
  readme "$r/plugins/alpha/README.md"
  echo MIT > "$r/plugins/alpha/LICENSE"
}

# run <label> <want-exit> <want-text> : lint $R and compare.
run(){
  local label="$1" want="$2" text="$3" out rc
  # PATH is stripped of `claude` so the suite is deterministic and fast; the
  # validate step is covered by its own two cases below.
  out="$(LINT_OWNER=acme PATH="$NOCLAUDE" bash "$LINT" "$R" 2>&1)"; rc=$?
  if [ "$rc" -eq "$want" ] && grep -qF -- "$text" <<<"$out"; then
    pass=$((pass+1)); echo "ok   $label"
  else
    fail=$((fail+1)); echo "FAIL $label (exit $rc, wanted $want, text '$text')"; printf '%s\n' "$out" | sed 's/^/     /'
  fi
}

# A PATH with jq and coreutils but no claude.
NOCLAUDE="$TMP/bin:/usr/bin:/bin"
mkdir -p "$TMP/bin"; ln -s "$(command -v jq)" "$TMP/bin/jq"
R="$TMP/m"
M(){ jq "$1" "$R/.claude-plugin/marketplace.json" > "$TMP/x.json" && mv "$TMP/x.json" "$R/.claude-plugin/marketplace.json"; }
P(){ jq "$1" "$R/plugins/alpha/.claude-plugin/plugin.json" > "$TMP/x.json" && mv "$TMP/x.json" "$R/plugins/alpha/.claude-plugin/plugin.json"; }

build "$R"; run "good marketplace passes" 0 "LINT OK"

build "$R"; rm "$R/.claude-plugin/marketplace.json"; run "no manifest" 1 "no .claude-plugin/marketplace.json"
build "$R"; echo '{' > "$R/.claude-plugin/marketplace.json"; run "unparseable manifest" 1 "does not parse"
build "$R"; M '.plugins[0].name="Alpha_One"'; run "bad name format" 1 "name must be lowercase"
build "$R"; M '.plugins[1].name="alpha"'; run "duplicate name" 1 "duplicate plugin names"
build "$R"; M '.plugins[0].description="A test plugin."'; run "missing banner" 1 "description must start with"
build "$R"; M '.plugins[0].source="./"'; run "source ./ refused" 1 "local source must be ./plugins/alpha"
build "$R"; M '.plugins[0].source="./alpha"'; run "source outside plugins/" 1 "local source must be ./plugins/alpha"
build "$R"; rm -rf "$R/plugins/alpha"; run "missing plugin dir" 1 "does not exist"
build "$R"; rm "$R/plugins/alpha/.claude-plugin/plugin.json"; run "missing plugin.json" 1 "missing or unparseable"
build "$R"; P '.name="other"'; run "plugin.json name mismatch" 1 "plugin.json name is 'other'"
build "$R"; P 'del(.keywords)'; run "missing surface keyword" 1 "keywords needs surface:"
build "$R"; P '.keywords=["surface:claude-ai"]'; run "banner and keyword disagree" 1 "banner says code-only"
build "$R"; rm "$R/plugins/alpha/README.md"; run "no README" 1 "no README.md"
build "$R"; echo "too short" > "$R/plugins/alpha/README.md"; run "short README" 1 "under 40 words"
build "$R"; rm "$R/plugins/alpha/LICENSE"; run "no LICENSE" 1 "no LICENSE"
build "$R"; mkdir "$R/plugins/alpha/bin"; run "ships bin/" 1 "ships bin/"
build "$R"; M '.plugins[1].source.sha="main"'; run "remote not sha-pinned" 1 "40-character commit sha"
build "$R"; M 'del(.plugins[1].source.sha)'; run "remote with no sha" 1 "40-character commit sha"
build "$R"; M '.plugins[1].source.repo="stranger/beta"'; run "third-party remote" 1 "is not owned by acme"
build "$R"; M '.plugins[1].source=42'; run "source wrong type" 1 "source must be"

# Code-only plugins may name a store for now: warned, not failed.
build "$R"; echo 'run get-secret.sh KEY' > "$R/plugins/alpha/notes.md"; run "store name warns on code-only" 0 "names a credential store"
build "$R"; mkdir "$R/plugins/gamma"; run "unlisted plugin folder warns" 0 "plugins/gamma has no marketplace entry"

# claude.ai plugins: stricter.
ai(){ build "$R"; M '.plugins[0].description="🌐 CLAUDE.AI + CODE · A test plugin."'; P '.keywords=["surface:claude-ai"]'; }
ai; run "good claude.ai plugin passes" 0 "LINT OK"
ai; echo 'run get-secret.sh KEY' > "$R/plugins/alpha/notes.md"; run "claude.ai plugin names a store" 1 "names a credential store"
ai; echo 'see ~/Developer/x' > "$R/plugins/alpha/notes.md"; run "claude.ai plugin uses a home path" 1 "reaches outside its folder"
ai; mkdir "$R/plugins/alpha/hooks"; run "claude.ai plugin with hooks warns" 0 "Cowork, not Chat"

# The one exemption: the standard debug-report skill at the plugin's top level.
# It passes, and the lint names the exemption every time.
dr(){ ai; mkdir -p "$R/plugins/alpha/debug-report/scripts"; echo ok > "$R/plugins/alpha/debug-report/SKILL.md"; echo '# reads ~/.claude/projects' > "$R/plugins/alpha/debug-report/scripts/collect.py"; }
dr; run "debug-report home path is exempt, and said so" 0 "[NOTE]  alpha: debug-report is exempt"
dr; run "the exemption names the file" 0 "plugins/alpha/debug-report/scripts/collect.py"
dr; echo 'see ~/Developer/x' > "$R/plugins/alpha/notes.md"; run "a home path beside debug-report still fails" 1 "home or absolute path): plugins/alpha/notes.md"
ai; mkdir -p "$R/plugins/alpha/debug-report"; echo 'see ~/x' > "$R/plugins/alpha/debug-report/notes.md"; run "a debug-report folder with no skill is not exempt" 1 "reaches outside its folder"
ai; mkdir -p "$R/plugins/alpha/other/debug-report"; echo ok > "$R/plugins/alpha/other/debug-report/SKILL.md"; echo 'see ~/x' > "$R/plugins/alpha/other/debug-report/a.md"; run "a nested debug-report is not exempt" 1 "reaches outside its folder"
ai; mkdir -p "$R/plugins/alpha/debug-report-extra"; echo ok > "$R/plugins/alpha/debug-report-extra/SKILL.md"; echo 'see ~/x' > "$R/plugins/alpha/debug-report-extra/a.md"; run "a lookalike folder name is not exempt" 1 "reaches outside its folder"
# The only warning left is the skipped `claude plugin validate`.
dr; runnot_note(){ local out; out="$(LINT_OWNER=acme PATH="$NOCLAUDE" bash "$LINT" "$R" 2>&1)"; if grep -q ' 1 warning' <<<"$out"; then pass=$((pass+1)); echo "ok   the note is not counted as a warning"; else fail=$((fail+1)); echo "FAIL the note is not counted as a warning"; printf '%s\n' "$out" | sed 's/^/     /'; fi; }; runnot_note

# A skill that reads outside its own folder cannot be installed by hand: warned.
# runnot <label> <text>: lint passes and the text is absent.
runnot(){
  local label="$1" text="$2" out rc
  out="$(LINT_OWNER=acme PATH="$NOCLAUDE" bash "$LINT" "$R" 2>&1)"; rc=$?
  if [ "$rc" -eq 0 ] && ! grep -qF -- "$text" <<<"$out"; then pass=$((pass+1)); echo "ok   $label"
  else fail=$((fail+1)); echo "FAIL $label (exit $rc, did not want '$text')"; printf '%s\n' "$out" | sed 's/^/     /'; fi
}
OUTSIDE="reads files outside its own folder"
skill(){ build "$R"; mkdir -p "$R/plugins/alpha/do-thing/scripts" "$R/plugins/alpha/do-thing/references"; printf '%s\n' "$1" > "$R/plugins/alpha/do-thing/SKILL.md"; }
skill 'Run scripts/go.sh, then read references/notes.md.'; runnot "self-contained skill is quiet" "$OUTSIDE"
skill 'Run ../scripts/go.sh'; run "skill steps up from SKILL.md" 0 "skill 'do-thing' $OUTSIDE"
skill 'Run <plugin-root>/scripts/go.sh'; run "skill names the plugin root" 0 "$OUTSIDE"
# shellcheck disable=SC2016  # the literal variable name is the fixture
skill 'Run ${CLAUDE_PLUGIN_ROOT}/scripts/go.sh'; run "skill names CLAUDE_PLUGIN_ROOT" 0 "$OUTSIDE"
skill 'ok'
# shellcheck disable=SC2016  # the literal $HERE is the fixture
echo 'REF="$HERE/../references/notes.md"' > "$R/plugins/alpha/do-thing/scripts/go.sh"
runnot "one step up from scripts/ stays inside" "$OUTSIDE"
skill 'ok'
# shellcheck disable=SC2016  # the literal $HERE is the fixture
echo 'CFG="$HERE/../../shared.json"' > "$R/plugins/alpha/do-thing/scripts/go.sh"
run "two steps up from scripts/ leaves" 0 "plugins/alpha/do-thing/scripts/go.sh"
skill 'Credentials live in .../personal/oauth.json'; runnot "an ellipsis path is not a step up" "$OUTSIDE"
skill 'ok'; echo 'Run ../x.sh' > "$R/plugins/alpha/notes.md"; runnot "a file outside any skill folder is not checked" "$OUTSIDE"

# Every plugin carries the standard debug-report skill, and the copies match: warned.
NODR="no debug-report skill"
build "$R"; run "a plugin with no debug-report warns" 0 "alpha: $NODR"
# drc <plugin>: give a plugin a small debug-report skill.
drc(){ mkdir -p "$R/plugins/$1/debug-report/scripts"; echo skill > "$R/plugins/$1/debug-report/SKILL.md"; echo 'print(1)' > "$R/plugins/$1/debug-report/scripts/collect.py"; }
# The remote entry (beta) has no folder to check, so it is never warned about.
build "$R"; drc alpha; runnot "a plugin with debug-report does not warn" "$NODR"
build "$R"; mkdir -p "$R/plugins/alpha/debug-report"; run "a debug-report folder with no SKILL.md still warns" 0 "alpha: $NODR"
build "$R"; mkdir -p "$R/plugins/alpha/other/debug-report"; echo skill > "$R/plugins/alpha/other/debug-report/SKILL.md"; run "a nested debug-report does not count" 0 "alpha: $NODR"
NOTLISTED="not in plugin.json skills"
build "$R"; drc alpha; P '.skills=["./do-thing"]'; run "debug-report left out of an explicit skills list warns" 0 "alpha: debug-report is in the folder but $NOTLISTED"
build "$R"; drc alpha; P '.skills=["./do-thing","./debug-report"]'; runnot "debug-report in the skills list does not warn" "$NOTLISTED"
build "$R"; drc alpha; P '.skills=["./debug-report/"]'; runnot "a trailing slash in the skills list is accepted" "$NOTLISTED"
build "$R"; drc alpha; runnot "no skills list means every skill loads, so no warning" "$NOTLISTED"
# two: add a second local plugin, gamma, with its own debug-report.
two(){
  build "$R"; drc alpha
  mkdir -p "$R/plugins/gamma/.claude-plugin"
  echo '{"name":"gamma","description":"x","keywords":["surface:code-only"]}' > "$R/plugins/gamma/.claude-plugin/plugin.json"
  readme "$R/plugins/gamma/README.md"; echo MIT > "$R/plugins/gamma/LICENSE"
  M '.plugins += [{"name":"gamma","source":"./plugins/gamma","description":"💻 CODE ONLY · Second."}]'
  drc gamma
}
SAME="should be identical"
two; runnot "identical debug-report copies do not warn" "$SAME"
two; echo changed > "$R/plugins/gamma/debug-report/scripts/collect.py"; run "a changed file in one copy warns, naming both copies" 0 "plugins/gamma/debug-report is not the same as plugins/alpha/debug-report"
two; echo changed > "$R/plugins/gamma/debug-report/scripts/collect.py"; run "the warning names the file that differs" 0 "debug-report/scripts/collect.py"
two; echo extra > "$R/plugins/gamma/debug-report/extra.md"; run "an extra file in one copy warns" 0 "$SAME"
two; rm "$R/plugins/alpha/debug-report/scripts/collect.py"; run "a missing file in one copy warns" 0 "$SAME"
two; echo junk > "$R/plugins/gamma/debug-report/.DS_Store"; runnot "a dotfile in one copy is ignored" "$SAME"
two; rm -rf "$R/plugins/gamma/debug-report"; runnot "one copy alone has nothing to differ from" "$SAME"
two; echo changed > "$R/plugins/gamma/debug-report/SKILL.md"
out="$(LINT_OWNER=acme PATH="$NOCLAUDE" bash "$LINT" "$R" 2>&1)"
warns="$(grep -F '[WARN]' <<<"$out")"
if [ -n "$warns" ] && ! grep -qF "$TMP" <<<"$warns"; then pass=$((pass+1)); echo "ok   the differ warning prints repo-relative paths"
else fail=$((fail+1)); echo "FAIL the differ warning prints repo-relative paths"; printf '%s\n' "$out" | sed 's/^/     /'; fi

# The stock skills/ folder is the one other place debug-report may sit.
# drs <plugin>: the same small skill as drc, under skills/.
drs(){ mkdir -p "$R/plugins/$1/skills/debug-report/scripts"; echo skill > "$R/plugins/$1/skills/debug-report/SKILL.md"; echo 'print(1)' > "$R/plugins/$1/skills/debug-report/scripts/collect.py"; }
build "$R"; drs alpha; runnot "debug-report under skills/ counts" "$NODR"
build "$R"; mkdir -p "$R/plugins/alpha/skills/x/debug-report"; echo skill > "$R/plugins/alpha/skills/x/debug-report/SKILL.md"; run "debug-report deeper under skills/ does not count" 0 "alpha: $NODR"
build "$R"; drs alpha; P '.skills=["./skills/do-thing"]'; run "skills/ copy left out of an explicit list warns" 0 "$NOTLISTED"
build "$R"; drs alpha; P '.skills=["./skills/debug-report"]'; runnot "skills/ copy in an explicit list does not warn" "$NOTLISTED"
build "$R"; drs alpha; P '.skills=["./debug-report"]'; run "the list must name where the copy really is" 0 "$NOTLISTED"
two; rm -rf "$R/plugins/gamma/debug-report"; drs gamma; runnot "a top-level copy and a skills/ copy that match do not warn" "$SAME"
two; rm -rf "$R/plugins/gamma/debug-report"; drs gamma; echo changed > "$R/plugins/gamma/skills/debug-report/SKILL.md"; run "a skills/ copy that differs warns" 0 "plugins/gamma/skills/debug-report is not the same as plugins/alpha/debug-report"
ai; drs alpha; echo '# reads ~/.claude/projects' > "$R/plugins/alpha/skills/debug-report/scripts/collect.py"; run "the exemption covers the skills/ copy, and says so" 0 "[NOTE]  alpha: debug-report is exempt"
ai; drs alpha; echo 'see ~/x' > "$R/plugins/alpha/skills/other.md"; run "a home path elsewhere under skills/ still fails" 1 "home or absolute path): plugins/alpha/skills/other.md"
ai; mkdir -p "$R/plugins/alpha/skills/x/debug-report"; echo ok > "$R/plugins/alpha/skills/x/debug-report/SKILL.md"; echo 'see ~/x' > "$R/plugins/alpha/skills/x/debug-report/a.md"; run "a deeper debug-report under skills/ is not exempt" 1 "reaches outside its folder"
# Top level wins when both exist, so the skills/ copy gets no exemption.
ai; drc alpha; drs alpha; echo 'see ~/x' > "$R/plugins/alpha/skills/debug-report/a.md"; run "with both present only the top-level copy is exempt" 1 "plugins/alpha/skills/debug-report/a.md"

# The validate step: a stub `claude` that fails, and the require flag with none.
build "$R"
out="$(LINT_OWNER=acme LINT_REQUIRE_CLAUDE=1 PATH="$NOCLAUDE" bash "$LINT" "$R" 2>&1)"; rc=$?
if [ "$rc" -eq 1 ] && grep -qF "claude CLI not found" <<<"$out"; then pass=$((pass+1)); echo "ok   require flag fails without claude"
else fail=$((fail+1)); echo "FAIL require flag fails without claude (exit $rc)"; fi
mkdir -p "$TMP/stub"; printf '#!/bin/sh\necho "stub: invalid"\nexit 1\n' > "$TMP/stub/claude"; chmod +x "$TMP/stub/claude"
out="$(LINT_OWNER=acme PATH="$TMP/stub:$NOCLAUDE" bash "$LINT" "$R" 2>&1)"; rc=$?
if [ "$rc" -eq 1 ] && grep -qF "claude plugin validate failed" <<<"$out"; then pass=$((pass+1)); echo "ok   failing validate fails the lint"
else fail=$((fail+1)); echo "FAIL failing validate fails the lint (exit $rc)"; fi

echo "== $pass passed, $fail failed =="
[ "$fail" -eq 0 ]
