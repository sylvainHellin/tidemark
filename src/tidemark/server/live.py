"""Live reload, the server half: an open page learns within about a second that its file changed on disk.

GET /api/pages/events?url=<page url> is an SSE stream for one page the server serves (a page under a root, a tutor
lesson). It opens with `retry: 2000` and the event `hello`, then sends `change` whenever the file's revision moves
and `gone` when the file is no longer there (deleted, or moved away); a file that comes back sends `change` again.
Every event's data is {"rev": <revision>|null}, the revision the page route answers with in X-Tidemark-Revision and in
its boot (live.rev). A comment line `: hb` every HEARTBEAT_S keeps proxies from closing an idle stream.

One poller thread per watched page URL stats its file every POLL_S (stdlib only, no inotify), shared by every stream
of that URL and stopped when its last stream closes. A stream select()s its socket, so a client that leaves ends the
handler thread at once; a client that stops reading fails the next write after 30 s. Before each stat the poller asks
`locate` (the server's page-route checks: served root, resolved symlink target, lesson folder) for the file the URL
serves now; a URL that no longer leads to a servable file reads as gone, so nothing outside the roots ever reports
its size or mtime. A page served through a symlink follows its target, and a link pointed elsewhere counts as a
change. Any write to the file counts, the server's own included (the lesson marker a PATCH /api/items adds or removes).
"""

from __future__ import annotations

import json
import select
import socket
import stat
import threading
import time
from pathlib import Path
from typing import Callable

POLL_S = 0.5  # how often a watched file is stat()ed
HEARTBEAT_S = 20.0  # a comment line on an idle stream
RETRY_MS = 2000  # how long EventSource waits before it reconnects (a server restart)

_lock = threading.Lock()
_watches: dict[str, "Watch"] = {}


def revision(path: Path) -> str | None:
    """The revision of a page file: size, mtime and inode in hex; None when there is no regular file."""
    try:
        st = path.stat()
    except OSError:
        return None
    if not stat.S_ISREG(st.st_mode):
        return None
    return f"{st.st_size:x}-{st.st_mtime_ns:x}-{st.st_ino:x}"


class Stream:
    def __init__(self):
        self.wake_r, self.wake_w = socket.socketpair()
        self.closing = False

    def wake(self) -> None:
        try:
            self.wake_w.send(b"x")
        except OSError:
            pass


def _located(locate: Callable[[], Path | None]) -> str | None:
    """The revision of the file a page URL serves now, None when it serves none (checked before the stat)."""
    try:
        real = locate()
    except OSError:
        return None
    return revision(real) if real is not None else None


class Watch:
    """One page URL's poller, shared by the streams of that URL."""

    def __init__(self, key: str, locate: Callable[[], Path | None]):
        self.key = key
        self.locate = locate
        self.rev = _located(locate)
        self.streams: set[Stream] = set()
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True, name=f"page-watch {key.rsplit('/', 1)[-1]}")

    def _run(self) -> None:
        while not self.stop.wait(POLL_S):
            rev = _located(self.locate)
            if rev == self.rev:
                continue
            self.rev = rev
            with _lock:
                streams = list(self.streams)
            for s in streams:
                s.wake()


def _subscribe(key: str, locate: Callable[[], Path | None]) -> tuple[Watch, Stream]:
    s = Stream()
    with _lock:
        w = _watches.get(key)
        if w is None:
            w = _watches[key] = Watch(key, locate)
            w.thread.start()
        w.streams.add(s)
    return w, s


def _unsubscribe(w: Watch, s: Stream) -> None:
    with _lock:
        w.streams.discard(s)
        if not w.streams:
            w.stop.set()
            if _watches.get(w.key) is w:
                del _watches[w.key]
    s.wake_r.close()
    s.wake_w.close()


def watches() -> dict[str, int]:
    """The watched files and how many streams each has."""
    with _lock:
        return {k: len(w.streams) for k, w in _watches.items()}


def close_all() -> None:
    """End every stream (tests; a server shutting down)."""
    with _lock:
        streams = [s for w in _watches.values() for s in w.streams]
    for s in streams:
        s.closing = True
        s.wake()


def _event(kind: str, rev: str | None) -> bytes:
    return f"event: {kind}\ndata: {json.dumps({'rev': rev})}\n\n".encode()


def stream(handler, key: str, locate: Callable[[], Path | None]) -> None:
    """GET /api/pages/events for the page URL `key`, whose file `locate` finds and checks on each poll: hold the
    stream until the client goes."""
    handler.close_connection = True
    handler.send_response(200)
    handler.send_header("Content-Type", "text/event-stream; charset=utf-8")
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("X-Accel-Buffering", "no")
    handler.end_headers()
    w, s = _subscribe(key, locate)
    conn = handler.connection
    try:
        conn.settimeout(30)  # a client that stops reading fails the write instead of holding the thread
        sent = w.rev
        handler.wfile.write(f"retry: {RETRY_MS}\n\n".encode() + _event("hello", sent))
        beat = time.monotonic() + HEARTBEAT_S
        while not s.closing:
            ready, _, _ = select.select([conn, s.wake_r], [], [], max(0.0, beat - time.monotonic()))
            if conn in ready and not conn.recv(4096):
                break  # EOF: the page was closed
            if s.wake_r in ready:
                s.wake_r.recv(4096)
            rev = w.rev
            if rev != sent:
                handler.wfile.write(_event("change" if rev else "gone", rev))
                sent = rev
            if time.monotonic() >= beat:
                handler.wfile.write(b": hb\n\n")
                beat = time.monotonic() + HEARTBEAT_S
    except (OSError, ValueError):
        pass
    finally:
        _unsubscribe(w, s)
