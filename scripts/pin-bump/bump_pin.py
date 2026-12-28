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
    if desc_old != desc_new and out.count(desc_old) == 1:
        out = out.replace(desc_old, desc_new)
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
        new = gh(f"repos/{repo}/commits/{ref}")["sha"] if cmp["status"] != "identical" else old
        files = changed_under([f["filename"] for f in cmp.get("files", [])], sub)
        # The compare API lists at most 300 files; past that, assume the plugin changed.
        truncated = len(cmp.get("files", [])) >= 300
        moved = new != old and cmp["status"] == "ahead" and (bool(files) or truncated)
        if new != old and cmp["status"] != "ahead":
            raise ValueError(f"{args.plugin}: {ref} is '{cmp['status']}' relative to the pin {old[:7]}; "
                             "a person should look")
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
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as fh:
            fh.write(f"moved={'true' if moved else 'false'}\nold={old}\nnew={new}\nrepo={repo}\n")
            fh.write("files<<EOF_FILES\n" + "\n".join(f"- `{f}`" for f in files) + "\nEOF_FILES\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
