"""tidemark serve: one HTTP server (stdlib ThreadingHTTPServer) for the report pages, the lessons and the library app.

  GET  /                         the library app (apps/ui/dist, built with pnpm in apps/ui): lessons and report pages
  GET  /<root>/<path>            a report page under a configured root, file:// links rewritten; only indexed
                                 pages and the files they reference are served (reports.py). A page with the
                                 review layer (report.js) gets review-sync.js and its stored review state in
                                 its head, so comments follow the reader between devices (review_boot), and
                                 agent-send.js with its page id for the Send to agent button. A font file there or
                                 under /_template/ gets Access-Control-Allow-Origin: * for the sandboxed ?round=N view
  GET  /p/<id>                   permanent link: a 302 (no-store) to the app's reader (/#/r/<url>) on the page whose
                                 data-doc-id is <id>, or the tutor lesson whose slug it is, and with a query string to
                                 the page itself, the query kept; 404 page for an unknown
                                 or malformed id (read from the path as sent: no %, /, or leading dot), 409 page
                                 naming every page that shares it. A page whose file is gone forces a rescan first
  GET  /_template/<path>         the repo template (report.css, report.js, themes, fonts, favicons); folders the
                                 config lists in template_aliases, and /lessons/_assets/, map to it too
  GET  /favicon.ico, /favicon.png, /apple-touch-icon.png   the template's icons
  GET  /api/items[?project=x]    every page in one list, newest change first: the pages under the roots and the tutor
                                 lessons, each with id (its review id), key, url, title, path, mtime, root, area, status
                                 (open, sent, done, archived), tags ("lesson" for marked pages and tutor lessons),
                                 projects, topic, summary, sessions, origin ("report" or "tutor"), slug (lessons)
                                 "apps" beside "items": the pages marked as apps (tidemark-kind app), which are in no
                                 list, each with url, title, path and changed
  PATCH /api/items/<id>          {status?, tags?, projects?, topic?, summary?, title?}: stored in _data/items.json; the
                                 lesson tag of a page under a root adds or removes the lesson marker in its file.
                                 {add_tags?, remove_tags?} instead of tags: only the tags named, on the tags stored
                                 when the server writes, so a tag set elsewhere meanwhile stays (400 beside tags, or
                                 for a tag in both)
  PATCH /api/items               {"ids": [...], "status": open|done|archived}: one status for several pages, all or
                                 none (404 for an unknown id, 409 for a shared data-doc-id), in one write
  POST /api/items/<id>/sent      the page's export was copied or downloaded: status sent from now, open again once
                                 the file changes (agent-send.js, after Export, Download or No's copy); the item
  GET  /index.json               the indexed pages without the lesson marker, newest first, for scripts
  GET  /api/pages/status?url=u   {"sha256" of the page file, "shared": other pages with its data-doc-id}: what
                                 `tidemark open` waits for before it opens the server's copy
  GET  /api/pages/events?url=u   SSE stream of the page file's revision (live.py): "hello" then "change" with
                                 {"rev": "<size>-<mtime_ns>-<ino>" hex}, "gone" {"rev": null} when the file goes;
                                 404 for a page the server does not serve. Served pages carry X-Tidemark-Revision
  GET/POST /api/reviews/<id>     answers, comments, notes of a report page (409 when its data-doc-id is shared);
                                 POST {"data", "at"}: 409 {"stale": true} when another device saved since "at"
  POST /api/assets?page=<url>    raw image body pasted into a comment or the notes of a page the server serves
                                 (PNG, JPEG, GIF, WebP by magic bytes; at most 10 MB): saved beside the page as
                                 <stem>.assets/<YYYYmmdd-HHMMSS>-<sha8>.<ext>, a name the server makes;
                                 {"path": absolute file path, "url": where the page loads it}; 403 other origin,
                                 404 page not served, 400 empty, 413 too large (unread), 415 not an image
  GET  /lessons/<slug>/...       a lesson page and its figures; /lessons/_assets/... shared CSS/JS
  GET  /api/projects             open projects and areas of the vault
  GET  /api/theme.css            the app theme's tokens, renamed --pg-*, for the app's own colours and fonts (theme.py)
  GET  /app/                     the same app for the phone Web Clip (same build, so old home-screen icons keep working)
  GET  /sw.js                    the app's service worker (apps/ui/public/sw.js, copied into dist), always revalidated;
                                 only at the root, so its scope covers the app, /app/ and every page: offline reading
  GET  /api/inbox                collected links + recent jobs
  POST /api/inbox                {"text": "<one or more links>", "note": "..."}  (also from an iOS Shortcut)
  DELETE /api/inbox/<id>
  POST /api/jobs                 {"items": [ids], "focus": "...", "project": "<id>", "search": true}: a lesson from links and/or a topic
  GET  /api/jobs/<id>/log        tail of the agent's output
  POST /api/jobs/<id>/cancel
  POST /api/jobs/<id>/report     {"slug", "status": "done|failed", "note"}: from tutor-job-done (agent)
  POST /api/lessons/<slug>/feedback  {"markdown": review export}: a revise job for the lesson's agent
  GET/POST /api/lessons/<slug>/review  answers, comments, notes of a lesson, shared by the web library and the phone
                                 (POST "at" as for /api/reviews)
  POST /api/send                 {"page": <id>, "id": <send id>, "markdown": <export>, "new"?: true}: Send to agent;
                                 answers at once with the route (live, pending, paseo, failed, confirm, new)
  GET  /api/sends?page=<id>      the page's sends, newest first; GET /api/sends/<id>/markdown: a send's export
  GET  /api/rounds?page=<id>     the page's rounds, newest first (rounds.py: a copy of the page file and the export at
                                 each Send to agent); GET /api/rounds/<id>/<n>: round n's page file as it was,
                                 /api/rounds/<id>/<n>/export: its export. <page url>?round=N shows round N read-only
                                 &q=<words>: the rounds whose page or export holds every word, each with snippets
                                 <page url>?round=M&compare=N: round M marked with its changes since round N (report.js
                                 under COMPARE_CSP); ?compare=N: the live page against round N
  GET  /api/agents/listen?session&pid&host&harness&where   a pi's SSE stream (tidemark-inbox extension)
  POST /api/agents/claim/<id> {pid, host}, /release/<id>, /started/<id>; DELETE /api/agents/<session>   the same pi

Every URL the UI uses is relative, so the app works at the server root and behind a path prefix.
The settings come from the tidemark config (host, port, roots, lessons_dir, vault, template_aliases).
The agent job runner is off (jobs.TUIOS) until it drives hc instead of tuios.
"""

from __future__ import annotations

import hashlib
import html
import json
import mimetypes
import re
import secrets
import sys
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlsplit

from .. import REPO, TEMPLATE_DIR
from ..config import Config, ConfigError
from . import agents, jobs, library, live, rounds
from .theme import app_theme_css
from .reports import (ASSET_EXT, DOC_ID_RE, INPLACE_PREFIX, PAGE_EXT, PASTED_DIR, Index, Site, hidden, page_id_ok,
                      page_kind, pasted_ext, review_id)

UI = REPO / "apps" / "ui" / "dist"  # one Vite build (base './') served at / and at /app/
ROOT_ICONS = {"/favicon.ico", "/favicon.png", "/apple-touch-icon.png"}  # from the template, for every page
RESERVED = {"api", "app", "assets", "lessons", "p", "_template", "healthz", "index.json", "index.html", "sw.js"}
SW = "sw.js"  # the service worker, served at the app root only (a copy under /app/ would get a narrower scope)
IMMUTABLE = "public, max-age=31536000, immutable"  # Vite's content-hashed files under assets/
REVIEW_JS = "/_template/review-sync.js"
SEND_JS = "/_template/agent-send.js"
ROUNDS_JS = "/_template/rounds.js"
HEAD_RE = re.compile(r"<head(?:\s[^>]*)?>", re.I)
CHARSET_RE = re.compile(r"<meta\b[^>]*\bcharset\b[^>]*>", re.I)
HTML_RE = re.compile(r"<html\b", re.I)
BODY_RE = re.compile(r"<body(?:\s[^>]*)?>", re.I)
DOCTYPE_RE = re.compile(r"\s*<!doctype[^>]*>", re.I)
# An earlier round is inert: none of its scripts run (its own, report.js, nor those of frames in it), so nothing it
# does reaches local storage, Send to agent or the page APIs, and it submits no form. Its links still open, and a
# file one leads to downloads.
ROUND_CSP = ("sandbox allow-popups allow-popups-to-escape-sandbox allow-downloads; script-src 'none'; "
             "object-src 'none'; form-action 'none'")
# The compare view (?round=M&compare=N, ?compare=N) runs one script, the template's report.js under a fresh nonce,
# to mark the changes; none of the page's own. Its sandbox has no same origin (no storage, cookies or page APIs)
# and connect-src 'none', so it writes and sends nothing; its links work as in the round view.
COMPARE_CSP = ("sandbox allow-scripts allow-popups allow-popups-to-escape-sandbox allow-downloads; "
               "script-src 'nonce-{nonce}'; connect-src 'none'; object-src 'none'; form-action 'none'")
FONT_EXT = {".woff", ".woff2", ".ttf", ".otf"}
DOWNLOAD_EXT = {".xlsx", ".docx", ".pptx", ".csv"}  # sent as an attachment
ROUND_BAR_STYLE = (".tm-round-bar{position:sticky;top:0;z-index:2147483000;display:flex;flex-wrap:wrap;"
                   "gap:.4rem 1rem;align-items:baseline;padding:.45rem 1rem;font:14px/1.4 system-ui,sans-serif;"
                   "background:#fff4c2;color:#3b3000;border-bottom:1px solid #d9c46a}.tm-round-bar a{color:inherit}")
def _hide(ids: str, items: str, more: str = "") -> str:
    """A rule hiding the report.js controls #<id> for each of ids, the bar and menu forms of each action in items
    (report.js shows each action in one of the two) and the selectors in more."""
    sel = [f"#{i}" for i in ids.split()]
    sel += [f"[data-{w}-item='{i}']" for i in items.split() for w in ("bar", "menu")]
    return ",".join(sel + more.split()) + "{display:none!important}"


# an earlier round is read-only: no comment, send, export or clear control of report.js, should a browser run it
ROUND_STYLE = _hide("bn-send bn-pick bn-hl bn-comments bn-chg bn-chg-prev bn-chg-next bn-chg-read bn-export bn-clear "
                    "bn-open-notes bn-download bn-restore",
                    "send pick highlight panel changes changes.prev changes.next changes.read export clear notes "
                    "download", ".anno-add .anno-drawer .anno-pop .bn-notes-modal") + ROUND_BAR_STYLE
# the compare view keeps the change count and steps, without Mark as read, nor Customize bar, which has no storage to
# save into there, nor the More menu's separator above it, which the menu would otherwise end on (it stays in the DOM,
# where rounds.js places Earlier rounds before it on a live page); its banner sticks under report.js's bar (z-index 40), so neither the bar nor its More menu, which
# holds the steps by default, goes under it
COMPARE_STYLE = _hide("bn-send bn-pick bn-hl bn-comments bn-chg-read bn-export bn-clear bn-open-notes bn-download "
                      "bn-restore bn-customize",
                      "send pick highlight panel changes.read export clear notes download",
                      ".anno-add .anno-drawer .anno-pop .bn-notes-modal #bn-menu>.bn-menu-sep") + ROUND_BAR_STYLE + (
                      ".tm-round-bar{top:var(--bar-h,0);z-index:39}")
PASTE_LIMIT = 10 * 1024 * 1024  # bytes of one image pasted into a comment box


def _js_arg(value: dict) -> str:
    return (json.dumps(value, ensure_ascii=False).replace("</", "<\\/").replace("<!--", "<\\!--")
            .replace("\u2028", "\\u2028").replace("\u2029", "\\u2029"))


def inject_boot(text: str, boot: dict, send: dict | None = None, rounds_boot: dict | None = None) -> str:
    """The page with review-sync.js and its TutorSync.page() call at the top of its head (after <meta charset>),
    so they run before report.js reads localStorage; with `send`, agent-send.js and its AgentSend.page() call too;
    with `rounds_boot`, rounds.js and its Rounds.page() call (the Earlier rounds item of the More menu)."""
    snippet = f'\n<script src="{REVIEW_JS}"></script>\n<script>TutorSync.page({_js_arg(boot)});</script>'
    if send is not None:
        snippet += f'\n<script src="{SEND_JS}"></script>\n<script>AgentSend.page({_js_arg(send)});</script>'
    if rounds_boot is not None:
        snippet += f'\n<script src="{ROUNDS_JS}"></script>\n<script>Rounds.page({_js_arg(rounds_boot)});</script>'
    head = HEAD_RE.search(text)
    if head is None:
        return snippet.lstrip() + "\n" + text
    charset = CHARSET_RE.search(text, head.end(), head.end() + 2000)
    at = (charset or head).end()
    return text[:at] + snippet + text[at:]


def round_view(text: str, rid: str, rnd: dict, count: int, path: str) -> str:
    """An earlier round of a page (text: its copy, links already rewritten; path: the URL it is served at, quoted),
    read-only: served under ROUND_CSP, so no script of it runs; as a second line, a data-doc-id of its own (report.js
    keys its localStorage by it, so nothing would mix with the live page's comments) and a style hiding the comment,
    send, export and clear controls; and a bar on top, in the HTML itself: "Round N of M, date", links to the live
    page, the rounds before and after it and the export it sent. No review sync, Send to agent or round menu is
    injected."""
    n = rnd["n"]
    when = time.strftime("%Y-%m-%d %H:%M", time.localtime(rnd["at"]))
    links = [_live_link(path)]
    if n > 1:
        links.append(f'<a href="?round={n - 1}">Round {n - 1}</a>')
    if n < count:
        links.append(f'<a href="?round={n + 1}">Round {n + 1}</a>')
    links.append(f'<a href="{"../" * (path.count("/") - 1)}api/rounds/{rid}/{n}/export">Export sent</a>')
    if n > 1:
        links.append(f'<a href="?round={n}&amp;compare={n - 1}">Changes from round {n - 1}</a>')
    links.append(f'<a href="?compare={n}">Changes since, on the live page</a>')
    bar = (f'<strong>Round {n} of {count}, {when}</strong>'
           f'<span>Read-only copy of the page as it was sent.</span>{"".join(links)}')
    return _inert_view(text, f"{rid}~round-{n}", f' data-tm-round="{n}"', ROUND_STYLE, bar)


def _live_link(path: str) -> str:
    return f'<a href="{html.escape(path.rsplit("/", 1)[-1] or "./")}">Live page</a>'


def _inert_view(text: str, doc: str, attrs: str, style: str, bar: str, head_end: str = "", body_end: str = "") -> str:
    """The page with a data-doc-id of its own (doc) and attrs on <html>, a <style> (and head_end) at the top of its
    head, the bar's HTML in a .tm-round-bar after <body> and body_end at its end."""
    doc = html.escape(doc)
    m = DOC_ID_RE.search(text)
    if m:
        text = text[:m.start(1)] + doc + text[m.end(1):]
    attrs += "" if m else f' data-doc-id="{doc}"'
    h = HTML_RE.search(text)
    if h:
        text = text[:h.end()] + attrs + text[h.end():]
    else:
        d = DOCTYPE_RE.match(text)
        at = d.end() if d else 0
        text = text[:at] + f"<html{attrs}>" + text[at:]
    top = f'<style data-tm-round>{style}</style>{head_end}'
    head = HEAD_RE.search(text)
    if head:
        text = text[:head.end()] + top + text[head.end():]
    bar = f'<div class="tm-round-bar" data-bn-ui role="note">{bar}</div>'
    if not head:
        bar = top + bar
    body = BODY_RE.search(text)
    text = text[:body.end()] + bar + text[body.end():] if body else text + bar
    if body_end:
        at = text.lower().rfind("</body>")
        text = text[:at] + body_end + text[at:] if at >= 0 else text + body_end
    return text


def compare_view(text: str, rid: str, base: dict, count: int, path: str, nonce: str, rnd: dict | None = None) -> str:
    """Round rnd of a page (text: its copy; rnd None: the live page, text its file) marked with what changed since
    round base, by the change view of report.js: the template's report.js, the one script allowed (its nonce in
    COMPARE_CSP), reads round base's page from the JSON block #bn-compare-base at the end of the body and compares
    with it instead of the stored last read. As inert as the round view: served sandboxed without same origin or
    connect, so no script of the page runs and report.js keeps nothing and sends nothing."""
    n = base["n"]
    links = [_live_link(path), f'<a href="?round={n}">Round {n}</a>']
    if rnd is None:
        what, doc = f"Changes from round {n} to the live page", f"{rid}~live"
    else:
        what, doc = f"Changes from round {n} to round {rnd['n']}", f"{rid}~round-{rnd['n']}"
        links.append(f'<a href="?round={rnd["n"]}">Round {rnd["n"]}</a>')
    bar = (f'<strong>{what}</strong><span>Read-only; inserted words are marked, deleted ones struck through.</span>'
           f'{"".join(links)}')
    data = json.dumps({"label": f"round {n}", "html": base["html"]}, ensure_ascii=False).replace("<", "\\u003c")
    return _inert_view(text, doc, f' data-tm-compare="{n}"', COMPARE_STYLE, bar,
                       f'<script nonce="{nonce}" src="/_template/report.js"></script>',
                       f'<script type="application/json" id="bn-compare-base">{data}</script>')


mimetypes.add_type("image/svg+xml", ".svg")
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("application/manifest+json", ".webmanifest")
mimetypes.add_type("video/mp4", ".mp4")
mimetypes.add_type("video/webm", ".webm")
mimetypes.add_type("image/webp", ".webp")
mimetypes.add_type("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", ".xlsx")
mimetypes.add_type("application/vnd.openxmlformats-officedocument.wordprocessingml.document", ".docx")
mimetypes.add_type("application/vnd.openxmlformats-officedocument.presentationml.presentation", ".pptx")


def _lesson_file(url: str) -> Path | None:
    """The tutor lesson page a /lessons/<slug>/ (or .../index.html) URL serves, judged as the lesson route judges it:
    no . or .. or hidden segment requested, the file it resolves to inside the lessons folder, outside _data, and a
    lesson's index.html. None for anything else, an in-place lesson's redirecting /lessons/page-... URL included."""
    segs = [s for s in unquote(url)[len("/lessons/"):].split("/") if s]
    if not segs or segs[1:] not in ([], ["index.html"]) or "." in segs or ".." in segs or hidden(segs) \
            or segs[0].startswith("page-"):
        return None
    return library.served_lesson_file(segs[0])


class Handler(BaseHTTPRequestHandler):
    server_version = "tidemark/1"
    site: Site
    index: Index
    theme: Path | None = None  # the app theme's stylesheet
    theme_name: str = ""

    def log_message(self, fmt, *args):  # quieter journal: only errors and mutations
        if self.command != "GET" or (args and str(args[1])[:1] in "45"):
            super().log_message(fmt, *args)

    # ---- helpers ----
    def _json(self, obj, status=HTTPStatus.OK):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _file(self, path: Path, base: Path, cache: str = "no-cache", headers: dict | None = None):
        try:
            path = path.resolve()
            path.relative_to(base.resolve())
        except (OSError, ValueError):
            return self.send_error(HTTPStatus.NOT_FOUND)
        if path.is_dir():
            if not self.path.split("?", 1)[0].endswith("/"):
                self.send_response(HTTPStatus.MOVED_PERMANENTLY)
                self.send_header("Location", self.path.split("?", 1)[0].rsplit("/", 1)[-1] + "/")
                self.end_headers()
                return
            path = path / "index.html"
        if not path.is_file():
            return self.send_error(HTTPStatus.NOT_FOUND)
        ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype.endswith(("javascript", "json", "svg+xml")):
            ctype += "; charset=utf-8"
        st = path.stat()
        size = st.st_size
        etag = f'"{size:x}-{st.st_mtime_ns:x}"'
        if self._not_modified(etag, cache):
            return
        start, end = 0, size - 1
        rng = re.fullmatch(r"bytes=(\d*)-(\d*)", (self.headers.get("Range") or "").strip())
        if rng and size:  # iOS Safari only plays <video> from servers that answer byte ranges
            a, b = rng.groups()
            if a:
                start, end = int(a), min(int(b) if b else size - 1, size - 1)
            elif b:
                start = max(size - int(b), 0)
            if start > end or start >= size:
                self.send_response(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
                self.send_header("Content-Range", f"bytes */{size}")
                self.end_headers()
                return
            self.send_response(HTTPStatus.PARTIAL_CONTENT)
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        else:
            self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(end - start + 1))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("ETag", etag)
        self.send_header("Cache-Control", cache)  # no-cache by default: lessons are revised in place
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command == "HEAD":
            return
        with path.open("rb") as f:
            f.seek(start)
            left = end - start + 1
            while left > 0:
                chunk = f.read(min(left, 1 << 20))
                if not chunk:
                    break
                self.wfile.write(chunk)
                left -= len(chunk)

    def _not_modified(self, etag: str, cache: str) -> bool:
        """Answer 304 when the client's copy is current: a revalidation then costs a round trip, not the file."""
        tags = [t.strip() for t in (self.headers.get("If-None-Match") or "").split(",")]
        if etag not in tags and f"W/{etag}" not in tags:
            return False
        self.send_response(HTTPStatus.NOT_MODIFIED)
        self.send_header("ETag", etag)
        self.send_header("Cache-Control", cache)
        self.end_headers()
        return True

    def _send(self, body: bytes, ctype: str, cache: str = "no-cache", headers: dict | None = None):
        etag = '"%s"' % hashlib.sha1(body).hexdigest()[:20]
        if self._not_modified(etag, cache):
            return
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("ETag", etag)
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _template(self, rel: str):
        """An asset of the repo template (stylesheets, scripts, fonts, icons); pages and build scripts stay private."""
        parts = Path(rel).parts
        if not rel or ".." in parts or hidden(parts) or Path(rel).suffix.lower() not in ASSET_EXT:
            return self.send_error(HTTPStatus.NOT_FOUND)
        # an earlier round is sandboxed to an opaque origin, for which a font is a cross-origin (CORS) load
        cors = {"Access-Control-Allow-Origin": "*"} if Path(rel).suffix.lower() in FONT_EXT else None
        return self._file(TEMPLATE_DIR / rel, TEMPLATE_DIR, headers=cors)

    def _report(self, name: str, rest: str):
        """A page or asset under a root: only what the index allows; pages get their file:// links rewritten."""
        rel = Path(rest)
        if not rest or ".." in rel.parts or hidden(rel.parts):
            return self.send_error(HTTPStatus.NOT_FOUND)
        target = self.site.roots[name] / rel
        t = self.site.template_file(target)
        if t is not None:  # an old template folder under a root, linked by a relative path
            return self._template(t.relative_to(TEMPLATE_DIR).as_posix())
        try:
            real = target.resolve()
        except OSError:
            return self.send_error(HTTPStatus.NOT_FOUND)
        ext = real.suffix.lower()
        if ext not in PAGE_EXT | ASSET_EXT or not real.is_file() or not self.index.is_allowed(real):
            return self.send_error(HTTPStatus.NOT_FOUND)
        if ext in PAGE_EXT:
            return self._page(real, rewrite=True)
        headers = None
        if ext in FONT_EXT:  # like the template's, a cross-origin load for the sandboxed round view
            headers = {"Access-Control-Allow-Origin": "*"}
        elif ext in DOWNLOAD_EXT:
            # in the reader's iframe, WebKit drops an Office file and shows a CSV as raw text unless it is an attachment,
            # and behind the service worker it loses the file's name unless the header gives it
            headers = {"Content-Disposition": f"attachment; filename*=UTF-8''{quote(rel.name, safe='')}"}
        return self._file(real, real.parent, headers=headers)

    def _page(self, real: Path, rewrite: bool):
        """An HTML page with its review boot (and, under a root, its file:// links rewritten). Its file's revision
        (live.revision, taken before the read) goes into X-Tidemark-Revision and the boot's live part, which
        review-sync.js compares with the events of /api/pages/events."""
        query = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
        if "compare" in query:  # ?round=M&compare=N, ?compare=N: round M or the live page against round N
            return self._compare_page(real, rewrite, query["compare"][0], query.get("round", [None])[0])
        if "round" in query:  # <page url>?round=N: round N of the page, read-only
            return self._round_page(real, rewrite, query["round"][0])
        rev = live.revision(real) or ""
        try:
            text = real.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return self.send_error(HTTPStatus.NOT_FOUND)
        if rewrite:
            text = self.site.rewrite(text)
        boot = self.review_boot(real, text)
        if boot is not None:
            boot["live"] = {"url": urlsplit(self.path).path, "rev": rev}
            text = inject_boot(text, boot, boot.pop("send", None), boot.pop("rounds", None))
        return self._send(text.encode("utf-8"), "text/html; charset=utf-8", headers={"X-Tidemark-Revision": rev})

    def _rounds_id(self, real: Path) -> str | None:
        """The id a page's rounds are kept under (rounds.py), as Send to agent names it (a page without a data-doc-id
        of its own is keyed by its URL); None for a page the server lists under no key."""
        slug = self._lesson_slug(real)
        key = library.tutor_key(slug) if slug else next(
            (e["key"] for e in self.index.all_entries() if e["file"] == real), None)
        return review_id(key) if key else None

    def _round_page(self, real: Path, rewrite: bool, n: str):
        rid = self._rounds_id(real)
        found = rounds.get(rid, n) if rid else None
        if found is None:
            return self._message(HTTPStatus.NOT_FOUND, "No such round",
                                 f"<p>This page has no round <code>{html.escape(n)}</code>. Its rounds are kept at each "
                                 "Send to agent; the More menu of the live page lists them.</p>")
        rnd, count, data = found
        text = data.decode("utf-8", errors="replace")
        if rewrite:
            text = self.site.rewrite(text)
        text = round_view(text, rid, rnd, count, urlsplit(self.path).path)
        return self._send(text.encode("utf-8"), "text/html; charset=utf-8", "no-store",
                          headers={"Content-Security-Policy": ROUND_CSP})

    def _compare_page(self, real: Path, rewrite: bool, n: str, m: str | None):
        rid = self._rounds_id(real)
        base = rounds.get(rid, n) if rid else None
        found = rounds.get(rid, m) if base and m is not None else None
        if base is None or (m is not None and found is None):
            missing = n if base is None else m
            return self._message(HTTPStatus.NOT_FOUND, "No such round",
                                 f"<p>This page has no round <code>{html.escape(missing or '')}</code> to compare. "
                                 "Its rounds are kept at each Send to agent; the More menu of the live page lists "
                                 "them.</p>")
        if found is None:
            try:
                data = real.read_bytes()
            except OSError:
                return self.send_error(HTTPStatus.NOT_FOUND)
        else:
            data = found[2]
        text = data.decode("utf-8", errors="replace")
        if rewrite:
            text = self.site.rewrite(text)
        nonce = secrets.token_urlsafe(18)
        old = dict(base[0], html=base[2].decode("utf-8", errors="replace"))
        text = compare_view(text, rid, old, base[1], urlsplit(self.path).path, nonce, found[0] if found else None)
        return self._send(text.encode("utf-8"), "text/html; charset=utf-8", "no-store",
                          headers={"Content-Security-Policy": COMPARE_CSP.format(nonce=nonce)})

    def _rounds_api(self, rest: str):
        """GET /api/rounds/<id>/<n> (the page file's bytes) and /api/rounds/<id>/<n>/export (the export it sent)."""
        parts = rest.split("/")
        if len(parts) == 2:
            found = rounds.get(*parts)
            if found is not None:
                return self._send(found[2], "text/plain; charset=utf-8", "no-store")
        elif len(parts) == 3 and parts[2] == "export":
            md = rounds.export(parts[0], parts[1])
            if md is not None:
                return self._send(md.encode("utf-8"), "text/markdown; charset=utf-8", "no-store")
        return self._json({"error": "no such round"}, HTTPStatus.NOT_FOUND)

    def _live_locator(self, url: str):
        """What /api/pages/events polls for a page URL: a function giving the file the URL serves now, through the
        page route's own checks (index.page_file under a root; the lesson route's resolved-path checks), or None;
        None instead of a function when the URL serves no page now. An in-place lesson's /lessons/page-... URL only
        redirects to its page under a root, which is the URL to watch, so it is refused here."""
        index = self.index

        def locate():
            if url.startswith("/lessons/"):
                return _lesson_file(url)
            return (index.page_file(url) or (None,))[0]

        return locate if locate() is not None else None

    def _lesson_slug(self, real: Path) -> str | None:
        """The slug of a tutor lesson's page (<lessons>/<slug>/index.html), else None."""
        try:
            rel = real.relative_to(library.LESSONS.resolve())
        except (OSError, ValueError):
            return None
        if len(rel.parts) == 2 and rel.name == "index.html" and library.page_file(rel.parts[0]) is not None:
            return rel.parts[0]
        return None

    def review_boot(self, real: Path, text: str) -> dict | None:
        """Where the page's review state lives and what it is now, for TutorSync.page(); None without report.js.
        Its key "send" is what AgentSend.page() gets: the page's id in /api/items and POST /api/send, and whether a
        new agent can start; absent when the page's data-doc-id is shared, since a send would be refused."""
        if "report.js" not in text:
            return None
        tutor = slug = self._lesson_slug(real)
        if slug is None and page_kind(text) == "lesson":
            slug = next((s for s, e in self.index.inplace_lessons().items() if e["file"] == real), None)
        r = None if slug else self.index.review_of(real)
        if tutor:
            key = library.tutor_key(tutor)
            send_id = review_id(key)
        else:  # a report page or a marked page under a root: the id of its key, as /api/items lists it
            key = next((e["key"] for e in self.index.all_entries() if e["file"] == real), None)
            send_id = review_id(key) if key is not None and len(self.index.urls_of(key)) == 1 else None
        send = {"api": "/api/", "page": send_id, "new": agents.can_start_new()} if send_id else None
        if slug is not None:
            try:
                state = jobs.get_review(slug)
            except KeyError:
                return None
            boot = {"api": "/api/", "path": f"lessons/{quote(slug)}/review", "lesson": True, "shared": [], "state": state}
        elif r is None:
            return None
        else:
            state = None if r["shared"] else jobs.get_page_review(r["id"])
            boot = {"api": "/api/", "path": f"reviews/{r['id']}", "lesson": False, "shared": r["shared"], "state": state}
        if send is not None:
            boot["send"] = send
            boot["rounds"] = {"api": "/api/", "page": send_id}  # what Rounds.page() gets: where its rounds are listed
        return boot

    def _page_real(self, url: str) -> Path | None:
        """The file behind a page's server URL: a page under a root or a lesson, else None."""
        if url.startswith("/lessons/"):  # /lessons/<slug>/ or /lessons/<slug>/index.html
            parts = url[len("/lessons/"):].strip("/").split("/")
            return library.page_file(parts[0]) if parts[1:] in ([], ["index.html"]) else None
        found = self.index.page_file(url)
        return found[0] if found else None

    def _page_status(self, url: str):
        """The version of a page the server would serve, for `tidemark open`."""
        real = self._page_real(url)
        if real is None:
            return self._json({"error": "no such page"}, HTTPStatus.NOT_FOUND)
        try:
            digest = hashlib.sha256(real.read_bytes()).hexdigest()
        except OSError:
            return self._json({"error": "no such page"}, HTTPStatus.NOT_FOUND)
        r = self.index.review_of(real.resolve())
        return self._json({"sha256": digest, "shared": r["shared"] if r else []})

    def _paste(self, page: str):
        """An image pasted into a comment box of a page, saved beside it as <stem>.assets/<time>-<hash>.<ext>."""
        if not self._same_origin():
            return self._json({"error": "cross-origin request refused"}, HTTPStatus.FORBIDDEN)
        real = self._page_real(page)
        if real is None:
            return self._json({"error": "no such page"}, HTTPStatus.NOT_FOUND)
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = -1
        if n > PASTE_LIMIT:  # refused before reading: the connection closes with the body unread
            return self._json({"error": f"images up to {PASTE_LIMIT // 1024 // 1024} MB"}, HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
        if n <= 0:
            return self._json({"error": "no image"}, HTTPStatus.BAD_REQUEST)
        data = self.rfile.read(n)
        ext = pasted_ext(data)
        if ext is None:
            return self._json({"error": "only PNG, JPEG, GIF and WebP images"}, HTTPStatus.UNSUPPORTED_MEDIA_TYPE)
        folder = real.parent / (real.stem + PASTED_DIR)
        name = time.strftime("%Y%m%d-%H%M%S-") + hashlib.sha256(data).hexdigest()[:8] + ext
        try:
            folder.mkdir(exist_ok=True)
            (folder / name).write_bytes(data)
        except OSError as e:
            return self._json({"error": f"could not save the image: {e.strerror or e}"}, HTTPStatus.INTERNAL_SERVER_ERROR)
        slug = self._lesson_slug(real)
        url = f"/lessons/{quote(slug)}/{quote(folder.name)}/{name}" if slug else self.site.url_for(folder / name)
        return self._json({"path": str(folder / name), "url": url})

    def _stale(self, e: "jobs.StaleReview"):
        return self._json({"error": str(e), "stale": True, "updated": e.updated}, HTTPStatus.CONFLICT)

    def _review(self, rid: str, data=None, at=None):
        """GET (data None) or POST a report's review record (at: the state the device last synced)."""
        t = self.index.review_target(rid)
        if t is None:
            return self._json({"error": "no such page"}, HTTPStatus.NOT_FOUND)
        if len(t["urls"]) > 1:
            return self._json({"error": f"data-doc-id {t['key']!r} is used by several pages: {', '.join(t['urls'])}",
                               "urls": t["urls"]}, HTTPStatus.CONFLICT)
        if data is None:
            return self._json(jobs.get_page_review(rid))
        try:
            return self._json(jobs.put_page_review(rid, data, t["key"], t["urls"], at))
        except jobs.StaleReview as e:
            return self._stale(e)
        except jobs.JobError as e:
            return self._json({"error": str(e)}, HTTPStatus.BAD_REQUEST)

    def _message(self, status: HTTPStatus, title: str, body: str, links: list[str] = ()):
        """A short HTML page that says why there is nothing here (body: HTML, already escaped); links go into Link
        headers too, for a client that reads only the head (tidemark url)."""
        page = (f'<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
                f'<title>{html.escape(title)}</title><body style="font:15px/1.5 system-ui,sans-serif;max-width:40rem;'
                f'margin:4rem auto;padding:0 1.25rem"><h1 style="font-size:1.2rem">{html.escape(title)}</h1>{body}</body>\n')
        data = page.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        for u in links:
            self.send_header("Link", f'<{u}>; rel="alternate"')
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def _permalink(self, raw: str, query: str):
        """GET /p/<id>: a 302 to the page whose data-doc-id is id (or the tutor lesson whose slug it is), opened in the
        app's reader (#/r/<url>) under the app's bar, as a link from the list opens it; with a query string (?round=N,
        ?theme=) to the page itself, which reads it. The id is read from the path as sent, so an encoded or dotted id
        is refused."""
        pid = raw[len("/p/"):]
        if not page_id_ok(pid):
            return self._message(HTTPStatus.NOT_FOUND, "Not a page id",
                                 "<p>A permanent link is <code>/p/&lt;data-doc-id&gt;</code>, with letters, digits, "
                                 "<code>. _ ~ -</code> only.</p>")
        urls = self.index.permalink(pid)
        if not pid.startswith(INPLACE_PREFIX) and library.page_file(pid) is not None:
            urls.append(f"/lessons/{pid}/")  # a tutor lesson, by its slug
        if not urls:
            return self._message(HTTPStatus.NOT_FOUND, "No such page",
                                 f"<p>No page served here has the data-doc-id <code>{html.escape(pid)}</code>. "
                                 "It may have been deleted, or given another id.</p>")
        if len(urls) > 1:
            items = "".join(f'<li><a href="../{html.escape(u.lstrip("/"))}">{html.escape(unquote(u))}</a></li>'
                            for u in urls)
            return self._message(HTTPStatus.CONFLICT, "Several pages share this id",
                                 f"<p>The data-doc-id <code>{html.escape(pid)}</code> is used by {len(urls)} pages, so "
                                 f"this link cannot choose; give each page its own data-doc-id.</p><ul>{items}</ul>",
                                 urls)
        self.send_response(HTTPStatus.FOUND)
        # relative to /p/, so the link also works behind a path prefix; the hash is the app's pageHash, the
        # (already encoded) server path encoded once more as encodeURIComponent does
        rel = urls[0].lstrip("/")
        where = f"{rel}?{query}" if query else "#/r/" + quote(rel, safe="!*'()")
        self.send_header("Location", "../" + where)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _ui(self, rel: str):
        """A file of the built app; rel '' is its index.html (always revalidated, it names the hashed assets)."""
        index = UI / "index.html"
        if not index.is_file():
            body = b"The library app is not built: run pnpm install, then pnpm build, in apps/ui\n"
            self.send_response(HTTPStatus.SERVICE_UNAVAILABLE)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)
            return
        if rel in ("", "index.html"):
            return self._file(index, UI)
        return self._file(UI / rel, UI, IMMUTABLE if rel.startswith("assets/") else "no-cache")

    def _same_origin(self) -> bool:
        """Mutations only from a page this server (or the tailscale proxy in front of it) served."""
        origin = self.headers.get("Origin")
        if not origin:
            return True  # curl / scripts on the tailnet
        host = urlsplit(origin).netloc
        allowed = {self.headers.get("Host"), self.headers.get("X-Forwarded-Host")}
        return host in allowed

    def _body(self, limit: int = 64_000) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        if n > limit:
            raise library.MetaError("body too large")
        try:
            return json.loads(self.rfile.read(n) or b"{}")
        except ValueError as e:
            raise library.MetaError(f"bad JSON: {e}") from e

    # ---- routes ----
    def do_GET(self):
        url = urlsplit(self.path)
        if url.path == "/p" or url.path.startswith("/p/"):
            return self._permalink(url.path, url.query)
        p = unquote(url.path)
        if p == "/api/items":
            items, apps = library.listing()
            proj = parse_qs(url.query).get("project", [None])[0]
            if proj:
                items = [m for m in items if proj in m["projects"]]
            return self._json({"items": items, "apps": apps})
        if p == "/api/projects":
            return self._json({"projects": library.registry_projects()})
        if p == "/api/agents/listen":
            return agents.listen(self, parse_qs(url.query))
        if p == "/api/sends":
            return self._json({"sends": agents.sends_of(parse_qs(url.query).get("page", [""])[0])})
        if p.startswith("/api/sends/") and p.endswith("/markdown"):
            try:
                md = agents.markdown(p[len("/api/sends/"):-len("/markdown")].strip("/"))
            except KeyError:
                return self._json({"error": "no such send"}, HTTPStatus.NOT_FOUND)
            return self._send(md.encode("utf-8"), "text/markdown; charset=utf-8", "no-store")
        if p == "/api/theme.css":
            if self.theme is None:
                return self.send_error(HTTPStatus.NOT_FOUND)
            return self._send(app_theme_css(self.theme, self.theme_name).encode("utf-8"), "text/css; charset=utf-8")
        if p == "/index.json":  # report-web's page list, kept for scripts that read it
            return self._json(self.index.snapshot()["pages"])
        if p == "/api/pages/status":
            return self._page_status(parse_qs(url.query).get("url", [""])[0])
        if p == "/api/pages/events":
            page_url = parse_qs(url.query).get("url", [""])[0]
            locate = self._live_locator(page_url)
            if locate is None:
                return self._json({"error": "no such page"}, HTTPStatus.NOT_FOUND)
            return live.stream(self, unquote(page_url), locate)
        if p == "/api/rounds":
            qs = parse_qs(url.query)
            rid, q = qs.get("page", [""])[0], " ".join(qs.get("q", [""])[0].split())
            try:
                found = rounds.list_rounds(rid)
                if q:  # the rounds whose page or export holds every word, each with where
                    return self._json({"page": rid, "count": len(found), "q": q, "rounds": rounds.search(rid, q)})
            except ValueError as e:
                return self._json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
            return self._json({"page": rid, "count": len(found), "rounds": found[::-1]})
        if p.startswith("/api/rounds/"):
            return self._rounds_api(p[len("/api/rounds/"):])
        if p.startswith("/api/reviews/"):
            return self._review(p[len("/api/reviews/"):].strip("/"))
        if p.startswith("/_template/"):
            return self._template(p[len("/_template/"):])
        if p in ROOT_ICONS:
            return self._template(p.lstrip("/"))
        if p.startswith("/lessons/"):  # no . or .. segment, no dot file or folder (hidden()) in the request, and no
            # _data: server state, read through the API only
            segs = [s for s in p[len("/lessons/"):].split("/") if s]
            if ".." in segs or hidden(segs) or library.names_data(segs):
                return self.send_error(HTTPStatus.NOT_FOUND)
        if p.startswith("/lessons/_assets/"):
            return self._file(library.ASSETS / p[len("/lessons/_assets/"):], library.ASSETS)
        if p.startswith("/lessons/page-"):  # an in-place lesson: its page lives where it was written
            e = self.index.inplace_lessons().get(p[len("/lessons/"):].strip("/").split("/")[0])
            if e is None:
                return self.send_error(HTTPStatus.NOT_FOUND)
            self.send_response(HTTPStatus.FOUND)
            self.send_header("Location", e["url"])
            return self.end_headers()
        if p.startswith("/lessons/"):
            target = library.LESSONS / p[len("/lessons/"):]
            if p.endswith("/"):
                target = target / "index.html"
            try:
                real = target.resolve()
                rel = real.relative_to(library.LESSONS.resolve()).parts
            except (OSError, ValueError):
                return self.send_error(HTTPStatus.NOT_FOUND)
            if hidden(rel) or library.is_data(real):  # judged on the file a symlink leads to, as servable() does
                return self.send_error(HTTPStatus.NOT_FOUND)
            if real.is_file() and self._lesson_slug(real) is not None:
                return self._page(real, rewrite=False)
            return self._file(library.LESSONS / p[len("/lessons/"):], library.LESSONS)
        if p == "/lessons":
            self.send_response(HTTPStatus.MOVED_PERMANENTLY)
            self.send_header("Location", "lessons/")
            return self.end_headers()
        if p in ("/", "/index.html"):
            return self._ui("")
        if p == "/app":
            self.send_response(HTTPStatus.MOVED_PERMANENTLY)
            self.send_header("Location", "app/")
            return self.end_headers()
        if p == "/" + SW:
            return self._ui(SW)
        if p.startswith("/app/"):
            if p == "/app/" + SW:
                return self.send_error(HTTPStatus.NOT_FOUND)
            return self._ui(p[len("/app/"):])
        if p == "/api/inbox":
            return self._json({"items": jobs.inbox(), "jobs": jobs.list_jobs()})
        if p.startswith("/api/jobs/") and p.endswith("/log"):
            try:
                return self._json({"log": jobs.job_log(p.split("/")[3])})
            except KeyError:
                return self._json({"error": "no such job"}, HTTPStatus.NOT_FOUND)
        if p.startswith("/api/lessons/") and p.endswith("/review"):
            try:
                return self._json(jobs.get_review(p[len("/api/lessons/"):-len("/review")].strip("/")))
            except KeyError:
                return self._json({"error": "no such lesson"}, HTTPStatus.NOT_FOUND)
        if p == "/healthz":
            return self._json({"ok": True})
        name, _, rest = p.lstrip("/").partition("/")
        if name in self.site.roots and name not in RESERVED:
            if not rest and not p.endswith("/"):
                return self.send_error(HTTPStatus.NOT_FOUND)
            return self._report(name, rest)
        if not p.startswith("/api/") and (p.startswith("/assets/") or (UI / p.lstrip("/")).is_file()):
            return self._ui(p.lstrip("/"))  # assets/, icons, manifest, reader.css
        self.send_error(HTTPStatus.NOT_FOUND)

    def do_HEAD(self):  # same routes as GET (the base class would serve the working directory)
        self.do_GET()

    def do_PATCH(self):
        p = unquote(urlsplit(self.path).path)
        if p != "/api/items" and not p.startswith("/api/items/"):
            return self.send_error(HTTPStatus.NOT_FOUND)
        if not self._same_origin():
            return self._json({"error": "cross-origin request refused"}, HTTPStatus.FORBIDDEN)
        rid = p[len("/api/items/"):].strip("/")
        try:
            if not rid:
                return self._json({"items": library.update_items(self._body())})
            return self._json(library.update_item(rid, self._body()))
        except KeyError as e:
            return self._json({"error": f"no such page: {e.args[0]}" if e.args else "no such page"}, HTTPStatus.NOT_FOUND)
        except library.SharedKey as e:
            return self._json({"error": str(e)}, HTTPStatus.CONFLICT)
        except library.MetaError as e:
            return self._json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
        except OSError as e:
            return self._json({"error": f"could not write the page: {e.strerror or e}"}, HTTPStatus.INTERNAL_SERVER_ERROR)

    def _agents_post(self, p: str):
        """POST /api/send (the app) and the claim, release and started calls of a pi's extension."""
        if not self._same_origin():
            return self._json({"error": "cross-origin request refused"}, HTTPStatus.FORBIDDEN)
        try:
            if p == "/api/send":
                return self._json(agents.send(self._body(2_000_000)))
            action, _, sid = p[len("/api/agents/"):].partition("/")
            fn = {"claim": agents.claim, "release": agents.release, "started": agents.started}.get(action)
            if fn is None or not sid or "/" in sid:
                return self.send_error(HTTPStatus.NOT_FOUND)
            if fn is agents.claim:
                return self._json(agents.claim(sid, self._body()))  # {pid, host} of the claiming pi
            return self._json(fn(sid))
        except KeyError:
            return self._json({"error": "no such page" if p == "/api/send" else "no such send"}, HTTPStatus.NOT_FOUND)
        except library.SharedKey as e:
            return self._json({"error": str(e), "urls": getattr(e, "urls", [])}, HTTPStatus.CONFLICT)
        except LookupError as e:
            return self._json({"error": str(e).strip("'")}, HTTPStatus.CONFLICT)
        except (agents.SendError, library.MetaError) as e:
            return self._json({"error": str(e)}, HTTPStatus.BAD_REQUEST)

    def do_POST(self):
        p = unquote(urlsplit(self.path).path)
        if p == "/api/send" or p.startswith("/api/agents/"):
            return self._agents_post(p)
        if p.startswith("/api/items/") and p.endswith("/sent"):
            if not self._same_origin():
                return self._json({"error": "cross-origin request refused"}, HTTPStatus.FORBIDDEN)
            rid = p[len("/api/items/"):-len("/sent")].strip("/")
            try:
                if not rid or "/" in rid:
                    raise KeyError(rid)
                return self._json(library.mark_exported(rid))
            except KeyError:
                return self._json({"error": f"no such page: {rid}"}, HTTPStatus.NOT_FOUND)
            except library.SharedKey as e:
                return self._json({"error": str(e)}, HTTPStatus.CONFLICT)
            except OSError as e:
                return self._json({"error": f"could not store the status: {e.strerror or e}"}, HTTPStatus.INTERNAL_SERVER_ERROR)
        if p == "/api/assets":
            return self._paste(parse_qs(urlsplit(self.path).query).get("page", [""])[0])
        if p.startswith("/api/lessons/") and p.endswith("/feedback"):
            # the lesson page's review export (answers, comments, notes) -> a revise job for the agent
            if not self._same_origin():
                return self._json({"error": "cross-origin request refused"}, HTTPStatus.FORBIDDEN)
            slug = p[len("/api/lessons/"):-len("/feedback")].strip("/")
            try:
                return self._json(jobs.create_revision(slug, str(self._body(600_000).get("markdown") or "")))
            except KeyError:
                return self._json({"error": f"no lesson {slug}"}, HTTPStatus.NOT_FOUND)
            except (jobs.JobError, library.MetaError) as e:
                return self._json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
        if p.startswith("/api/reviews/"):
            if not self._same_origin():
                return self._json({"error": "cross-origin request refused"}, HTTPStatus.FORBIDDEN)
            try:
                body = self._body(2_000_000)
            except library.MetaError as e:
                return self._json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
            data = body.get("data")
            return self._review(p[len("/api/reviews/"):].strip("/"), data if data is not None else "", body.get("at"))
        if p.startswith("/api/lessons/") and p.endswith("/review"):
            if not self._same_origin():
                return self._json({"error": "cross-origin request refused"}, HTTPStatus.FORBIDDEN)
            try:
                body = self._body(2_000_000)
                return self._json(jobs.put_review(p[len("/api/lessons/"):-len("/review")].strip("/"), body.get("data"), body.get("at")))
            except KeyError:
                return self._json({"error": "no such lesson"}, HTTPStatus.NOT_FOUND)
            except jobs.StaleReview as e:
                return self._stale(e)
            except (jobs.JobError, library.MetaError) as e:
                return self._json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
        if p.startswith("/api/jobs/") and p.endswith("/report"):
            # tutor-job-done, run by the agent on this machine
            if self.headers.get("Origin"):
                return self._json({"error": "agents report without a browser"}, HTTPStatus.FORBIDDEN)
            try:
                b = self._body()
                return self._json(jobs.report(p.split("/")[3], str(b.get("slug") or ""),
                                              str(b.get("status") or "done"), str(b.get("note") or "")))
            except KeyError:
                return self._json({"error": "no such job"}, HTTPStatus.NOT_FOUND)
            except (jobs.JobError, library.MetaError) as e:
                return self._json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
        if p in ("/api/inbox", "/api/jobs") or (p.startswith("/api/jobs/") and p.endswith("/cancel")):
            if not self._same_origin():
                return self._json({"error": "cross-origin request refused"}, HTTPStatus.FORBIDDEN)
            try:
                b = self._body()
                if p == "/api/inbox":
                    return self._json({"added": jobs.add_links(str(b.get("text") or b.get("url") or ""), str(b.get("note") or ""))})
                if p == "/api/jobs":
                    return self._json(jobs.create_job(b.get("items"), str(b.get("focus") or ""), str(b.get("project") or ""), b.get("search", True) is not False))
                return self._json(jobs.cancel_job(p.split("/")[3]))
            except KeyError:
                return self._json({"error": "no such job"}, HTTPStatus.NOT_FOUND)
            except (jobs.JobError, library.MetaError) as e:
                return self._json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
        self.send_error(HTTPStatus.NOT_FOUND)

    def do_DELETE(self):
        p = unquote(urlsplit(self.path).path)
        if p.startswith("/api/agents/"):
            if not self._same_origin():
                return self._json({"error": "cross-origin request refused"}, HTTPStatus.FORBIDDEN)
            try:
                agents.deregister(p[len("/api/agents/"):].strip("/"))
            except agents.SendError as e:
                return self._json({"error": str(e)}, HTTPStatus.BAD_REQUEST)
            return self._json({"ok": True})
        if not p.startswith("/api/inbox/"):
            return self.send_error(HTTPStatus.NOT_FOUND)
        if not self._same_origin():
            return self._json({"error": "cross-origin request refused"}, HTTPStatus.FORBIDDEN)
        try:
            jobs.remove_link(p[len("/api/inbox/"):].strip("/"))
            return self._json({"ok": True})
        except KeyError:
            return self._json({"error": "no such link"}, HTTPStatus.NOT_FOUND)


class Server(ThreadingHTTPServer):
    def handle_error(self, request, client_address):
        """One line for a client that hangs up before its answer is through; every other error keeps its traceback."""
        e = sys.exc_info()[1]
        if not isinstance(e, (BrokenPipeError, ConnectionResetError)):
            return super().handle_error(request, client_address)
        print(f"tidemark serve: {client_address[0]} closed the connection early ({type(e).__name__})",
              file=sys.stderr, flush=True)


def build(cfg: Config, host: str | None = None, port: int | None = None) -> tuple[Server, Index]:
    """The server for a config, its page index scanned once; serve_forever() runs it."""
    host = host or cfg.host
    port = cfg.port if port is None else port
    library.configure(cfg.lessons_dir, cfg.vault, cfg.data_dir)
    jobs.configure(library.DATA, f"http://{host}:{port}")
    agents.configure(library.DATA, cfg.paseo, cfg.amp, cfg.new_agent, cfg.pi)
    index = _scanned_index(cfg)
    site = index.site
    library.attach_pages(index)  # items.json is written by a PATCH only; lesson.json is read as it is
    try:
        theme = cfg.theme_css(cfg.app_theme)
    except ConfigError as e:  # the app keeps its own look
        print(f"tidemark serve: app theme: {e}", flush=True)
        theme = None
    handler = type("PagesHandler", (Handler,), {"site": site, "index": index, "theme": theme, "theme_name": cfg.app_theme})
    return Server((host, port), handler), index


def serve(cfg: Config, args) -> None:
    srv, index = build(cfg, args.host, args.port)
    library.LESSONS.mkdir(parents=True, exist_ok=True)
    library.DATA.mkdir(parents=True, exist_ok=True)
    jobs.start()
    agents.start()
    threading.Thread(target=index.loop, daemon=True, name="page-index").start()
    host, port = srv.server_address[:2]
    roots = ", ".join(f"{k}={v}" for k, v in cfg.roots.items()) or "none"
    print(f"tidemark serve: http://{host}:{port}/  {len(index.pages)} report pages (roots: {roots})  "
          f"lessons: {library.LESSONS}  vault: {library.VAULT}", flush=True)
    srv.serve_forever()


def _scanned_index(cfg: Config) -> Index:
    """The page index of the config's roots, scanned once."""
    index = Index(Site(cfg.roots, TEMPLATE_DIR, cfg.template_aliases, cfg.data_dir, exclude=[cfg.lessons_dir]))
    index.scan()
    return index


def migrate_items(cfg: Config, _args) -> None:
    """tidemark migrate-items: move <lessons_dir>/_data/pages.json into items.json once (library.migrate_items)."""
    library.configure(cfg.lessons_dir, cfg.vault, cfg.data_dir)
    try:
        lines = library.migrate_items(_scanned_index(cfg))
    except library.MigrationError as e:
        print(f"tidemark migrate-items: {e}", file=sys.stderr)
        sys.exit(1)
    for line in lines:
        print(line)


def add_parser(sub) -> None:
    p = sub.add_parser("serve", help="run the server: report pages, lessons and the library app")
    p.add_argument("--host", help="listen address (default: the config's host)")
    p.add_argument("--port", type=int, help="port (default: the config's port)")
    p.set_defaults(fn=serve)
    p = sub.add_parser("migrate-items", help="once: move the statuses and tags of _data/pages.json into items.json")
    p.set_defaults(fn=migrate_items)
