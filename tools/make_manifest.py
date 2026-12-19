#!/usr/bin/env python3
"""Regenerate SHA256SUMS for the repo (T6 manifest).

Lists every tracked file of the deliverable: source, spec, docs, scheduler,
tests (incl. fixtures), ledger (incl. snapshots), tooling.  Excludes runtime
caches (.git, data/, state.json, logs/, __pycache__) and SHA256SUMS itself.

    python3 tools/make_manifest.py            # rewrite ./SHA256SUMS
    python3 tools/make_manifest.py --check    # verify without writing (exit 1 on drift)
"""
from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
EXCLUDE_DIRS = {".git", "data", "logs", "__pycache__", ".venv", "node_modules"}
EXCLUDE_FILES = {"SHA256SUMS", "state.json"}
EXCLUDE_SUFFIXES = (".pyc", ".pyo", ".tmp")


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def collect():
    """Collect committed/staged repo files, never local untracked exports."""
    raw = subprocess.run(
        ["git", "ls-files", "-z"], cwd=BASE, check=True, capture_output=True
    ).stdout
    out = []
    for item in raw.split(b"\0"):
        if not item:
            continue
        rel = Path(item.decode("utf-8"))
        p = BASE / rel
        if any(part in EXCLUDE_DIRS for part in rel.parts):
            continue
        if p.name in EXCLUDE_FILES or p.name.endswith(EXCLUDE_SUFFIXES):
            continue
        if not p.is_file():
            raise FileNotFoundError(f"tracked file missing from worktree: {rel}")
        out.append((rel.as_posix(), p))
    return out


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    check = "--check" in argv
    entries = collect()
    lines = [f"{sha256_file(p)}  {rel}" for rel, p in entries]
    text = "\n".join(lines) + "\n"
    manifest = BASE / "SHA256SUMS"
    if check:
        if not manifest.exists():
            print("SHA256SUMS missing"); return 1
        cur = manifest.read_text(encoding="utf-8")
        if cur != text:
            curmap = dict(l.split(None, 1)[::-1] for l in cur.strip().splitlines() if l.strip())
            newmap = {rel: s for s, (rel, _) in zip([l.split(None, 1)[0] for l in lines], entries)}
            print("SHA256SUMS drift:")
            for k in sorted(set(curmap) | set(newmap)):
                if curmap.get(k) != newmap.get(k):
                    print(f"  changed: {k}")
            return 1
        print(f"SHA256SUMS OK ({len(entries)} files)")
        return 0
    manifest.write_text(text, encoding="utf-8")
    print(f"wrote {manifest} ({len(entries)} files)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
