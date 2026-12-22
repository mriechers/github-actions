#!/usr/bin/env bash
# lint-marketplace.sh [repo-root] — check a domain marketplace repo against the
# authoring standard (skill-ops ADRs 0014, 0015, 0018).
#
# Deterministic: no model, no network. Reads .claude-plugin/marketplace.json and
# every plugin under ./plugins/. `claude plugin validate` runs too when the
# `claude` CLI is on PATH (set LINT_REQUIRE_CLAUDE=1 to fail when it is not).
#
# The repo owner, needed for the first-party rule on remote entries, comes from
# LINT_OWNER, then GITHUB_REPOSITORY_OWNER (set by GitHub Actions), then the
# origin remote.
#
# Exit 0 = no errors (warnings allowed), 1 = at least one error, 2 = usage.
# Bash 3.2-safe: no mapfile, no associative arrays.
set -uo pipefail

ROOT="${1:-.}"
MANIFEST="$ROOT/.claude-plugin/marketplace.json"
command -v jq >/dev/null 2>&1 || { echo "lint-marketplace: jq is required"; exit 2; }
[ -d "$ROOT" ] || { echo "usage: lint-marketplace.sh [repo-root]"; exit 2; }

errors=0
warnings=0
err(){ printf '  [ERROR] %s\n' "$1"; errors=$((errors+1)); }
warn(){ printf '  [WARN]  %s\n' "$1"; warnings=$((warnings+1)); }
# A note is printed and not counted: it makes a standing exemption visible on every run.
note(){ printf '  [NOTE]  %s\n' "$1"; }

BANNER_AI='🌐 CLAUDE.AI + CODE'
BANNER_CODE='💻 CODE ONLY'
NAME_RE='^[a-z0-9]+(-[a-z0-9]+)*$'
# ADR 0018: a plugin reads a credential by name and never names the store.
STORE_RE='get-secret\.sh|op read|security find-generic-password|infisical'

# skill_reaches_out <skill-dir>: print the skill's text files that point outside
# the skill folder. Two signs: a name for the plugin's root, or a relative path
# with more "../" steps than the file is deep, counted from the skill folder.
skill_reaches_out(){
  local sdir="$1" f rel depth out=""
  while IFS= read -r f; do
    [ -n "$f" ] || continue
    grep -Iq . "$f" 2>/dev/null || continue   # skip binary and empty files
    rel="${f#"$sdir"/}"
    depth="$(printf '%s' "$rel" | tr -cd '/' | wc -c | tr -d ' ')"
    if grep -qE 'CLAUDE_PLUGIN_ROOT|<plugin-root>' "$f" || awk -v d="$depth" '
        { s = $0
          while (match(s, /(\.\.\/)+/)) {
            pre = (RSTART > 1) ? substr(s, RSTART - 1, 1) : ""
            # ".../x" and "a../x" are not a step up; only a bare ".." segment is.
            if (pre !~ /[.A-Za-z0-9_]/ && RLENGTH / 3 > d) { found = 1; exit }
            s = substr(s, RSTART + RLENGTH)
          } }
        END { exit found ? 0 : 1 }' "$f"; then
      out="$out${f#"$ROOT"/} "
    fi
  done <<EOF
$(find "$sdir" -type f 2>/dev/null | sort)
EOF
  printf '%s' "$out"
}

echo "== marketplace lint: $MANIFEST =="
if [ ! -f "$MANIFEST" ]; then
  err "no .claude-plugin/marketplace.json"
  echo "LINT FAILED (1 error)"; exit 1
fi
if ! jq -e '.plugins | type == "array"' "$MANIFEST" >/dev/null 2>&1; then
  err "marketplace.json does not parse, or has no plugins array"
  echo "LINT FAILED (1 error)"; exit 1
fi

OWNER="${LINT_OWNER:-${GITHUB_REPOSITORY_OWNER:-}}"
if [ -z "$OWNER" ]; then
  # git@github.com:owner/repo.git and https://github.com/owner/repo both end
  # in owner/repo, so take the second-to-last path segment.
  _url="$(git -C "$ROOT" remote get-url origin 2>/dev/null || true)"
  _url="${_url%.git}"
  _url="${_url%/*}"
  OWNER="${_url##*[:/]}"
fi

# Every local plugin's debug-report folder, one per line, in manifest order.
dr_dirs=""

dupes="$(jq -r '.plugins[].name' "$MANIFEST" | sort | uniq -d)"
[ -z "$dupes" ] || err "duplicate plugin names: $(printf '%s' "$dupes" | tr '\n' ' ')"

count="$(jq '.plugins | length' "$MANIFEST")"
i=0
while [ "$i" -lt "$count" ]; do
  name="$(jq -r ".plugins[$i].name // \"\"" "$MANIFEST")"
  desc="$(jq -r ".plugins[$i].description // \"\"" "$MANIFEST")"
  stype="$(jq -r ".plugins[$i].source | type" "$MANIFEST")"
  i=$((i+1))
  echo "-- $name"

  # Name format (ADR 0014).
  if ! grep -qE "$NAME_RE" <<<"$name" || [ "${#name}" -gt 64 ]; then
    err "$name: name must be lowercase letters, digits and single hyphens, at most 64 characters"
  fi

  # Portability banner (ADR 0015). The description is the text people see at install.
  class=""
  case "$desc" in
    "$BANNER_AI"*)   class="claude-ai" ;;
    "$BANNER_CODE"*) class="code-only" ;;
    *) err "$name: description must start with '$BANNER_AI' or '$BANNER_CODE'" ;;
  esac

  if [ "$stype" = "string" ]; then
    src="$(jq -r ".plugins[$((i-1))].source" "$MANIFEST")"
    if [ "$src" != "./plugins/$name" ]; then
      err "$name: local source must be ./plugins/$name (found '$src')"
      continue
    fi
    dir="$ROOT/plugins/$name"
    if [ ! -d "$dir" ]; then err "$name: $src does not exist"; continue; fi

    pj="$dir/.claude-plugin/plugin.json"
    if [ ! -f "$pj" ] || ! jq -e . "$pj" >/dev/null 2>&1; then
      err "$name: missing or unparseable .claude-plugin/plugin.json"
    else
      pname="$(jq -r '.name // ""' "$pj")"
      [ "$pname" = "$name" ] || err "$name: plugin.json name is '$pname'"
      # The keyword is the same class, stated for tooling. It must agree with the banner.
      kw="$(jq -r '[.keywords[]? | select(startswith("surface:"))] | join(",")' "$pj")"
      if [ -z "$kw" ]; then
        err "$name: plugin.json keywords needs surface:claude-ai or surface:code-only"
      elif [ -n "$class" ] && [ "$kw" != "surface:$class" ]; then
        err "$name: banner says $class but plugin.json keyword is '$kw'"
      fi
    fi

    if [ ! -f "$dir/README.md" ]; then
      err "$name: no README.md"
    elif [ "$(wc -w < "$dir/README.md")" -lt 40 ]; then
      err "$name: README.md is under 40 words"
    fi
    [ -f "$dir/LICENSE" ] || err "$name: no LICENSE"
    # claude.ai refuses a plugin that ships bin/.
    [ ! -e "$dir/bin" ] || err "$name: ships bin/, which claude.ai refuses"

    # A skill folder that only reads its own files can also be installed by hand
    # (copied into ~/.claude/skills, or uploaded to claude.ai). Warned, not failed:
    # the path check is a text match and cannot tell an example from a real path.
    while IFS= read -r sk; do
      [ -n "$sk" ] || continue
      outside="$(skill_reaches_out "$(dirname "$sk")")"
      [ -z "$outside" ] || warn "$name: skill '$(basename "$(dirname "$sk")")' reads files outside its own folder, so it will not work installed by hand: $outside"
    done <<EOF
$(find "$dir" -name SKILL.md -type f 2>/dev/null | sort)
EOF

    # The standard session export ships in every plugin, so a session with any
    # of its skills can be packaged and reviewed. Warned, not failed.
    # Two places count, and no others: the plugin's top level, and the stock
    # skills/ folder that Claude Code reads when a manifest lists no skills.
    drrel=""
    if [ -f "$dir/debug-report/SKILL.md" ]; then drrel="debug-report"
    elif [ -f "$dir/skills/debug-report/SKILL.md" ]; then drrel="skills/debug-report"
    fi
    if [ -n "$drrel" ]; then
      dr_dirs="$dr_dirs$dir/$drrel
"
      # A manifest with an explicit skills list loads only what it lists.
      if jq -e --arg p "./$drrel" '(.skills | type == "array") and (any(.skills[]; (tostring | sub("/+$"; "")) == $p) | not)' "$pj" >/dev/null 2>&1; then
        warn "$name: debug-report is in the folder but not in plugin.json skills, so it will not load"
      fi
    else
      warn "$name: no debug-report skill (the standard session export every plugin carries)"
    fi

    stores="$(grep -rIlE "$STORE_RE" "$dir" 2>/dev/null | sed "s#^$ROOT/##" | tr '\n' ' ')"
    if [ "$class" = "claude-ai" ]; then
      # A claude.ai plugin has only connectors and its own folder to work with.
      [ -z "$stores" ] || err "$name: 🌐 plugin names a credential store: $stores"
      # shellcheck disable=SC2016  # a literal $HOME is what we are looking for
      hits="$(grep -rIlE '(^|[^A-Za-z0-9_])(~|\$HOME)/|/Users/[A-Za-z]' "$dir" 2>/dev/null | sed "s#^$ROOT/##")"
      # One exemption: the standard debug-report skill, at the plugin's top level
      # or in its skills/ folder, reads session and plugin records under the home
      # folder by design. Its files are left out of this rule only, and the lint
      # says so each time.
      dr="${dir#"$ROOT"/}/$drrel/"
      exempt=""
      if [ -n "$drrel" ]; then
        # Plugin names are lowercase letters, digits and hyphens, so only the dots need escaping.
        dr_re="^$(printf '%s' "$dr" | sed 's/[.]/\\&/g')"
        exempt="$(grep -E -- "$dr_re" <<<"$hits" | tr '\n' ' ')"
        hits="$(grep -vE -- "$dr_re" <<<"$hits")"
      fi
      paths="$(printf '%s' "$hits" | tr '\n' ' ')"
      [ -z "$paths" ] || err "$name: 🌐 plugin reaches outside its folder (home or absolute path): $paths"
      [ -z "$exempt" ] || note "$name: debug-report is exempt from the outside-its-folder rule (it reads session records under the home folder): $exempt"
      case "$desc" in
        *"Cowork, not Chat"*) ;;
        *) if [ -d "$dir/agents" ] || [ -d "$dir/hooks" ] || [ -f "$dir/.mcp.json" ]; then
             warn "$name: has agents, hooks or local MCP, which Chat ignores; add ' · Cowork, not Chat' to the banner"
           fi ;;
      esac
    else
      [ -z "$stores" ] || warn "$name: names a credential store (ADR 0018 says read by name): $stores"
    fi

  elif [ "$stype" = "object" ]; then
    kind="$(jq -r ".plugins[$((i-1))].source.source // \"\"" "$MANIFEST")"
    repo="$(jq -r ".plugins[$((i-1))].source.repo // .plugins[$((i-1))].source.url // \"\"" "$MANIFEST")"
    sha="$(jq -r ".plugins[$((i-1))].source.sha // \"\"" "$MANIFEST")"
    # Every remote entry is pinned to a full commit SHA (ADR 0014).
    grep -qE '^[0-9a-f]{40}$' <<<"$sha" || err "$name: remote entry needs a 40-character commit sha"
    # First-party only: the plugin repo has the same owner as the marketplace.
    repo="${repo%.git}"
    rowner="${repo%/*}"; rowner="${rowner##*[:/]}"
    if [ -z "$OWNER" ]; then
      err "$name: cannot tell this repo's owner; set LINT_OWNER"
    elif [ "$rowner" != "$OWNER" ]; then
      err "$name: $kind source '$repo' is not owned by $OWNER (marketplaces list first-party plugins only)"
    fi
  else
    err "$name: source must be ./plugins/$name or a pinned remote object"
  fi
done

# The debug-report copies in one marketplace are meant to be the same files, so
# one fix reaches every plugin. Each is compared with the first one listed;
# dotfiles are ignored. Warned, not failed.
dr_ref=""
while IFS= read -r d; do
  [ -n "$d" ] || continue
  if [ -z "$dr_ref" ]; then dr_ref="$d"; continue; fi
  # Run from the repo root so the report names repo-relative paths.
  delta="$(cd "$ROOT" && diff -rq -x '.*' "${dr_ref#"$ROOT"/}" "${d#"$ROOT"/}" 2>&1)"
  [ -n "$delta" ] || continue
  warn "${d#"$ROOT"/} is not the same as ${dr_ref#"$ROOT"/}; debug-report copies in one marketplace should be identical: $(printf '%s' "$delta" | tr '\n' ';')"
done <<EOF
$dr_dirs
EOF

# A plugin folder nobody lists is dead weight or a forgotten entry.
if [ -d "$ROOT/plugins" ]; then
  for d in "$ROOT"/plugins/*/; do
    [ -d "$d" ] || continue
    b="$(basename "$d")"
    jq -e --arg n "$b" '.plugins[] | select(.name == $n)' "$MANIFEST" >/dev/null 2>&1 \
      || warn "plugins/$b has no marketplace entry"
  done
fi

echo "-- claude plugin validate"
if command -v claude >/dev/null 2>&1; then
  if out="$(claude plugin validate "$ROOT" 2>&1)"; then
    echo "  marketplace: ok"
  else
    err "claude plugin validate failed on the marketplace"; printf '%s\n' "$out" | sed 's/^/      /'
  fi
  for d in "$ROOT"/plugins/*/; do
    [ -f "$d.claude-plugin/plugin.json" ] || continue
    if out="$(claude plugin validate "$d" 2>&1)"; then
      echo "  $(basename "$d"): ok"
    else
      err "claude plugin validate failed on plugins/$(basename "$d")"; printf '%s\n' "$out" | sed 's/^/      /'
    fi
  done
elif [ "${LINT_REQUIRE_CLAUDE:-0}" = "1" ]; then
  err "claude CLI not found and LINT_REQUIRE_CLAUDE=1"
else
  warn "claude CLI not found; skipped claude plugin validate"
fi

echo "== end lint: $errors error(s), $warnings warning(s) =="
if [ "$errors" -eq 0 ]; then echo "LINT OK"; exit 0; fi
echo "LINT FAILED"; exit 1
