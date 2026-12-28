#!/usr/bin/env python3
"""Move one plugin's pin in .claude-plugin/marketplace.json to its source repo's newest commit.

    bump_pin.py <plugin> [--marketplace PATH] [--check]

A pinned plugin ships only when its sha moves. This finds
out whether the plugin's files changed since the pinned commit and, if so,
rewrites the sha and the "@ <short sha>" at the end of the description. It
never commits or opens a pull request; the workflow does that, and a person
merges it. --check reports without writing.

Reads GitHub through `gh api`, so it needs GH_TOKEN with read access to the
source repo. Exit 0 whether or not the pin moved; exit 1 if it could not tell.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import subprocess
import sys
from pathlib import Path


def source_of(entry: dict) -> tuple[str, str, str]:
    """(owner/repo, path inside it or "", branch or "") for a pinned remote entry."""
    src = entry.get("source")
    if not isinstance(src, dict) or "sha" not in src:
        raise ValueError(f"{entry.get('name')}: not a pinned remote entry")
    if src.get("source") == "github":
        return src["repo"], "", src.get("ref", "")
    if src.get("source") == "git-subdir":
        m = re.fullmatch(r"https://github\.com/([^/]+/[^/]+?)(?:\.git)?/?", src["url"])
        if not m:
            raise ValueError(f"{entry.get('name')}: url is not a github.com repo: {src['url']}")
        return m.group(1), src.get("path", "").strip("/"), src.get("ref", "")
    raise ValueError(f"{entry.get('name')}: unknown source type {src.get('source')!r}")


def changed_under(files: list[str], path: str) -> list[str]:
    """The files that belong to the plugin: everything, or only what sits under its folder."""
    return [f for f in files if not path or f == path or f.startswith(path + "/")]


COMPARE_FILE_CAP = 300   # the compare API lists at most this many files


def judge(old: str, status: str, compared: list[dict], head: str, sub: str) -> tuple[bool, str, list[str], bool]:
    """(moved, new sha, plugin files changed, file list truncated) from one compare result.

    ``compared`` is the compare API's ``files``. A rename counts under both names, so a file
    moved out of the plugin's folder is still a change to the plugin.
    """
    if status == "identical":
        return False, old, [], False
    if status != "ahead":
        raise ValueError(f"the branch is '{status}' relative to the pin {old[:7]}; a person should look")
    names: list[str] = []
    for f in compared:
        for n in (f.get("previous_filename"), f.get("filename")):
            if n and n not in names:
                names.append(n)
    files = changed_under(names, sub)
    truncated = len(compared) >= COMPARE_FILE_CAP
    # Past the cap the list is incomplete, so assume the plugin changed.
    return bool(files) or truncated, head, files, truncated


def rewrite(text: str, name: str, old: str, new: str) -> str:
    """The marketplace file with one plugin's sha moved, and nothing else touched.

    Edits the text, not the parsed JSON, so the diff is the two lines a reviewer expects.
    """
    doc = json.loads(text)
    entry = next(p for p in doc["plugins"] if p["name"] == name)
    if entry["source"]["sha"] != old:
        raise ValueError(f"{name}: pinned sha is not {old}")
    if text.count(f'"sha": "{old}"') != 1:
        raise ValueError(f"{name}: expected exactly one entry pinned to {old}")
    out = text.replace(f'"sha": "{old}"', f'"sha": "{new}"')
    # "Pinned to owner/repo @ 572acf9" in the description names the same commit.
    desc_old = json.dumps(entry["description"], ensure_ascii=False)
    desc_new = desc_old.replace(f"@ {old[:7]}", f"@ {new[:7]}")
    if desc_old != desc_new:
        if out.count(desc_old) == 1:
            out = out.replace(desc_old, desc_new)
        else:
            # The file spells the description differently from json.dumps (escaped
            # characters, say). The sha still moves; say the description did not.
            print(f"::warning::{name}: the description names {old[:7]} but its text was not "
                  f"found as written, so it still says {old[:7]}. Edit it by hand.",
                  file=sys.stderr)
    json.loads(out)   # still a JSON file, or raise
    return out


def gh(endpoint: str) -> dict:
    r = subprocess.run(["gh", "api", endpoint], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"gh api {endpoint}: {(r.stderr or r.stdout).strip().splitlines()[-1]}")
    return json.loads(r.stdout)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("plugin")
    ap.add_argument("--marketplace", default=".claude-plugin/marketplace.json")
    ap.add_argument("--check", action="store_true", help="Report only; write nothing.")
    args = ap.parse_args(argv)
    path = Path(args.marketplace)
    text = path.read_text(encoding="utf-8")
    try:
        entry = next((p for p in json.loads(text)["plugins"] if p["name"] == args.plugin), None)
        if entry is None:
            raise ValueError(f"{args.plugin}: no such plugin in {path}")
        repo, sub, ref = source_of(entry)
        old = entry["source"]["sha"]
        ref = ref or gh(f"repos/{repo}")["default_branch"]
        cmp = gh(f"repos/{repo}/compare/{old}...{ref}")
        # The branch head, asked for directly: compare lists at most 250 commits, so its
        # last one is not the head once the pin is further behind than that.
        head = old if cmp["status"] == "identical" else gh(f"repos/{repo}/commits/{ref}")["sha"]
        moved, new, files, truncated = judge(old, cmp["status"], cmp.get("files", []), head, sub)
        if moved and not args.check:
            path.write_text(rewrite(text, args.plugin, old, new), encoding="utf-8")
    except (ValueError, RuntimeError, KeyError, StopIteration) as e:
        print(f"bump_pin: {e}", file=sys.stderr)
        return 1
    where = f"{repo}/{sub}" if sub else repo
    if not moved:
        print(f"{args.plugin}: pin {old[:7]} is current ({where} unchanged on {ref})")
    else:
        print(f"{args.plugin}: {old[:7]} -> {new[:7]} ({len(files)} file(s) changed in {where})")
        for f in files:
            print(f"  {f}")
        if truncated:
            print(f"  (more than {COMPARE_FILE_CAP} files changed in the repo; this list is incomplete)")
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as fh:
            fh.write(f"moved={'true' if moved else 'false'}\nold={old}\nnew={new}\nrepo={repo}\n")
            listed = [f"- `{f}`" for f in files]
            if truncated:
                listed.append(f"- (more than {COMPARE_FILE_CAP} files changed in the repo; this list is incomplete)")
            # A random delimiter: a file name cannot close the block and add outputs of its own.
            mark = f"EOF_{secrets.token_hex(8)}"
            fh.write(f"files<<{mark}\n" + "\n".join(listed) + f"\n{mark}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
