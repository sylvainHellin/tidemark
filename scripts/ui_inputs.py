#!/usr/bin/env python3
"""Print a hash of everything the app build reads, which scripts/build-ui.sh keeps in dist/.inputs-sha256.

Usage: uv run --no-project scripts/ui_inputs.py [UI_DIR]     (default: apps/ui of this checkout)

It covers the path and the bytes of every file under UI_DIR but node_modules (pnpm-lock.yaml stands for it) and dist,
FEATURES.md included, since Tailwind looks for class names in every file there; and the ignore files above UI_DIR, since
Tailwind skips what they name. Modification times do not count.
tests/test_browser.py compares it with the hash in dist to tell a stale build.
"""
import hashlib
import os
import subprocess
import sys
from pathlib import Path

UI_DIR = Path(__file__).resolve().parent.parent / "apps" / "ui"


def ignore_files_above(ui: Path) -> list[Path]:
    """The ignore files Tailwind's scanner obeys above `ui`: .ignore in every folder, .gitignore up to the top of the
    repository, and the repository's info/exclude."""
    files, in_repo = [], True
    for folder in ui.parents:
        files.append(folder / ".ignore")
        if in_repo:
            files.append(folder / ".gitignore")
        if in_repo and (folder / ".git").exists():
            in_repo = False
            exclude = subprocess.run(["git", "-C", folder, "rev-parse", "--git-path", "info/exclude"],
                                     check=True, capture_output=True, text=True).stdout.strip()
            files.append(folder / exclude)  # a worktree's is in the main checkout
    return [f for f in files if f.is_file()]


def fingerprint(ui: Path = UI_DIR) -> str:
    ui = Path(ui).resolve()
    files = {os.path.relpath(f, ui): f for f in ignore_files_above(ui)}
    for folder, dirs, names in os.walk(ui):
        folder = Path(folder)
        if folder == ui:
            dirs[:] = [d for d in dirs if d not in ("node_modules", "dist")]
        files.update(((folder / n).relative_to(ui).as_posix(), folder / n) for n in names if n != ".DS_Store")
    lines = (f"{hashlib.sha256(files[name].read_bytes()).hexdigest()}  {name}\n" for name in sorted(files))
    return hashlib.sha256("".join(lines).encode()).hexdigest()


if __name__ == "__main__":
    print(fingerprint(Path(sys.argv[1]) if len(sys.argv) > 1 else UI_DIR))
