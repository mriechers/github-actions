#!/usr/bin/env python3
"""Do any files here name a private repo? Python stdlib + gh, read-only.

This repo is public, and its skills keep notes about real sessions. Run this
before pushing a change to them:

    python3 scripts/check-private-names.py                # .claude/skills
    python3 scripts/check-private-names.py PATH [PATH...]

It is not a CI job because the list of private names is itself private. It is
read from GitHub at run time and never written down.

A distinctive name (one with a hyphen, digit or capital) fails wherever it appears.
A name that is also an ordinary word fails only where it is clearly a repo
(`owner/name`, `name#12`, a checkout path, or `code style`); other uses print
as LOOK for a person to judge. Home folders and email addresses also fail.

Exit codes: 0 = clean, 1 = found something, 2 = could not check. Never read 2
as clean.
"""

import json
import os
import re
import subprocess
import sys
from typing import Dict, List, Sequence, Tuple

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
OWNERS_FILE = os.path.join(ROOT, "scripts", "fleet-sweep", "owners.txt")
ALWAYS = [
    ("home folder", re.compile(r"/Users/[A-Za-z]|/home/[a-z]")),
    ("email address", re.compile(r"[\w.+-]+@(?!example\.|users\.noreply)[\w-]+\.(?:com|org|net|edu|co)\b")),
]
EMAIL_OK = ("noreply@anthropic.com", "git@github.com")


def owners() -> List[str]:
    with open(OWNERS_FILE, encoding="utf-8") as file:
        return [w for w in (line.split("#")[0].strip() for line in file) if w]


def list_repos(owner: str) -> List[Dict]:
    out = subprocess.run(
        ["gh", "repo", "list", owner, "--limit", "1000", "--json", "name,visibility"],
        capture_output=True, text=True, check=True, timeout=60).stdout
    return json.loads(out)


def private_names(repos: Sequence[Dict]) -> List[str]:
    """Private names that no public repo shares."""
    public = {r["name"].lower() for r in repos if r["visibility"] == "PUBLIC"}
    return sorted({r["name"] for r in repos if r["visibility"] != "PUBLIC"
                   and r["name"].lower() not in public and not r["name"].startswith(".")})


def distinctive(name: str) -> bool:
    return bool(re.search(r"[-_0-9]", name)) or name[1:] != name[1:].lower()


def scan(text: str, names: Sequence[str]) -> List[Tuple[int, str, str]]:
    """[(line number, FAIL|LOOK, what)]"""
    found = []
    for number, line in enumerate(text.splitlines(), 1):
        for what, pattern in ALWAYS:
            for match in pattern.finditer(line):
                if match.group(0) not in EMAIL_OK:
                    found.append((number, "FAIL", f"{what}: {match.group(0)}"))
        for name in names:
            word = rf"(?<![\w-]){re.escape(name)}(?![\w-])"
            if not re.search(word, line, re.IGNORECASE):
                continue
            # `/name` alone is a skill or a route, so a slash needs an owner or
            # a checkout folder in front of it.
            as_repo = (rf"[\w-]+/{re.escape(name)}(?![\w-])|{word}#\d|`{re.escape(name)}`"
                       rf"|{word} (?:repo|checkout|PR)\b")
            hard = distinctive(name) or re.search(as_repo, line, re.IGNORECASE)
            found.append((number, "FAIL" if hard else "LOOK", name))
    return found


def files(paths: Sequence[str]) -> List[str]:
    out = []
    for path in paths:
        if os.path.isfile(path):
            out.append(path)
        elif not os.path.isdir(path):
            raise FileNotFoundError(path)
        for base, dirs, names in os.walk(path):
            dirs[:] = [d for d in dirs if d != "__pycache__"]
            out += [os.path.join(base, n) for n in names]
    return sorted(out)


def main(argv: Sequence[str]) -> int:
    try:
        repos = [r for owner in owners() for r in list_repos(owner)]
        names = private_names(repos)
        targets = files(argv or [os.path.join(ROOT, ".claude", "skills")])
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"COULD NOT CHECK: {exc}", file=sys.stderr)
        return 2
    if not names or not targets:
        print("COULD NOT CHECK: no private repos listed (is gh signed in?) or no files",
              file=sys.stderr)
        return 2
    failed = 0
    for path in targets:
        with open(path, encoding="utf-8", errors="replace") as file:
            for number, level, what in scan(file.read(), names):
                failed += level == "FAIL"
                print(f"{level} {os.path.relpath(path)}:{number}  {what}")
    print(f"-- {len(targets)} files checked against {len(names)} private names, {failed} to fix")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
