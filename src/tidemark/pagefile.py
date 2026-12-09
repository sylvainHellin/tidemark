"""Lock and replace a page file. Every tidemark writer of a page (`tidemark page`, `tidemark session --add`, the
server's session line and lesson tag) goes through here, so none of them loses another's write."""

from __future__ import annotations

import contextlib
import os
import stat
import tempfile
from pathlib import Path
from typing import Callable


@contextlib.contextmanager
def locked(path: Path):
    """The page open and locked against other tidemark writes; a lock taken on a file a rename has since
    replaced is dropped and taken again on the new one."""
    import fcntl
    while True:
        with open(path, "rb") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            try:
                same = os.fstat(f.fileno()).st_ino == os.stat(path).st_ino
            except FileNotFoundError:
                same = False
            if same:
                yield f
                return


def replace(path: Path, data: bytes, times: tuple[int, int] | None = None) -> None:
    """Write data to a new private temporary file beside the page and rename it over the page, keeping the
    page's mode; with times (atime, mtime in ns), the file gets that date."""
    mode = stat.S_IMODE(path.stat().st_mode)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fchmod(f.fileno(), mode)
            os.fsync(f.fileno())
        if times is not None:
            os.utime(name, ns=times)
        os.replace(name, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(name)
        raise


def rewrite(path, change: Callable[[bytes], bytes | None], keep_date: bool = False) -> bool:
    """Under the page's lock, replace its bytes with change(bytes) unless that gives None or the same bytes;
    True when it wrote. A symlinked page: the target is written and the link stays. keep_date keeps the file's
    date, for a write that is no revision of the page."""
    real = Path(path).resolve()
    with locked(real) as f:
        data = f.read()
        new = change(data)
        if new is None or new == data:
            return False
        st = os.fstat(f.fileno())
        replace(real, new, (st.st_atime_ns, st.st_mtime_ns) if keep_date else None)
    return True
