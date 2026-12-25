#!/usr/bin/env python3
"""Check relative Markdown links against tracked files."""
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LINK_RE = re.compile(r"\]\(([^)]+)\)")
BAD = []


def git_ls_files(*args):
    out = subprocess.check_output(["git", "-C", str(ROOT), "ls-files", "-z", *args])
    return [p for p in out.decode().split("\0") if p]


TRACKED = set(git_ls_files())
TRACKED_DIRS = {p.rsplit("/", i)[0] for p in TRACKED for i in range(1, p.count("/") + 1)}

for name in sorted(p for p in TRACKED if p.endswith(".md")):
    md = ROOT / name
    if not md.is_file():
        continue
    text = md.read_text(errors="replace")
    for target in LINK_RE.findall(text):
        target = target.strip()
        if target.startswith(("http://", "https://", "mailto:", "#")):
            continue
        path = target.split("#", 1)[0]
        if not path:
            continue
        rel = os.path.normpath(os.path.join(os.path.dirname(name), path))
        if rel.startswith("..") or not (rel in TRACKED or rel in TRACKED_DIRS):
            BAD.append(f"{name}: {target}")

if BAD:
    print("broken or untracked relative links:", file=sys.stderr)
    print("\n".join(BAD), file=sys.stderr)
    raise SystemExit(1)
print("documentation links: ok")
