#!/usr/bin/env python3
"""Print a hash of everything the app build reads, which scripts/build-ui.sh keeps in dist/.inputs-sha256.

Usage: python3 scripts/ui_inputs.py [UI_DIR]     (default: apps/ui of this checkout)

It covers the path and the bytes of every file under UI_DIR but node_modules (pnpm-lock.yaml stands for it) and dist,
FEATURES.md included, since Tailwind looks for class names in every file there. Modification times do not count.
tests/test_browser.py compares it with the hash in dist to tell a stale build.
"""
import hashlib
import os
import sys
from pathlib import Path

UI_DIR = Path(__file__).resolve().parent.parent / "apps" / "ui"


def fingerprint(ui: Path = UI_DIR) -> str:
    files = {}
    for folder, dirs, names in os.walk(ui):
        folder = Path(folder)
        if folder == Path(ui):
            dirs[:] = [d for d in dirs if d not in ("node_modules", "dist")]
        files.update(((folder / n).relative_to(ui).as_posix(), folder / n) for n in names if n != ".DS_Store")
    lines = (f"{hashlib.sha256(files[name].read_bytes()).hexdigest()}  {name}\n" for name in sorted(files))
    return hashlib.sha256("".join(lines).encode()).hexdigest()


if __name__ == "__main__":
    print(fingerprint(Path(sys.argv[1]) if len(sys.argv) > 1 else UI_DIR))
