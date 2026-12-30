"""tidemark shot: PNG pictures of a rendered page, for an agent that checks how its page looks.

The page opens from its file in a headless Chromium of its own, with empty storage, so a shot never marks anything read
and needs no server. Links written on another machine (its home folder, a former template folder) are read from their
place on this one, as the server does. The picture is taken once the page, its images (those that load lazily too) and
its fonts are there. A page that does not get there within --timeout is an error that names what it waits for, and a
watchdog ends the command and its browser GRACE_S later whatever hangs.
A frame that scrolls down (a long table) is let out to its full height, so that the pictures hold all of it; what is
still cut off is named on stderr. Pictures inside web components are not waited for.
The page may fetch what it shows, but only GET and HEAD requests leave the browser: comments and answers are never
sent. A GET that writes on the server would still go through; no template script makes one.

Playwright is a dev dependency, which `uv run --project` installs; its browser comes once per machine from
`playwright install chromium-headless-shell`.
"""

from __future__ import annotations

import argparse
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

from . import TEMPLATE_DIR
from .config import Config
from .report import PAGE_SUFFIXES, die
from .server.reports import Site

SHOTS = Path("/var/tmp/tidemark-shot")
PART, OVERLAP = 1200, 80  # height of a part, and what it repeats of the one before so that no line is lost at a cut
GRACE_S = 5
INSTALL = f"uv run --project {TEMPLATE_DIR.parent} playwright install chromium-headless-shell"

# Asks for the lazy images as well, then says whether every image has arrived (or failed) and the fonts are set.
LOADED = """() => {
  const images = [...document.images];
  images.forEach(i => { i.loading = 'eager'; });
  return images.every(i => i.complete) && document.fonts.status === 'loaded';
}"""

# The images that arrived but cannot be shown (torn, empty, no image at all).
UNREADABLE = """async () => {
  const bad = await Promise.all([...document.images].filter(i => i.currentSrc)
    .map(i => i.decode().then(() => null, () => i.currentSrc)));
  return bad.filter(Boolean);
}"""

# Lets every frame in or around the content that scrolls down grow to its full height, the inner ones first, then names
# what the frames still cut off.
UNFOLD = """() => {
  const main = document.querySelector('main') || document.body;
  const all = [...main.querySelectorAll('*')].reverse();
  for (let e = main; e && e !== document.body; e = e.parentElement) all.push(e);
  const scrolls = v => v === 'auto' || v === 'scroll';
  const below = e => scrolls(getComputedStyle(e).overflowY) ? e.scrollHeight - e.clientHeight : 0;
  const right = e => scrolls(getComputedStyle(e).overflowX) ? e.scrollWidth - e.clientWidth : 0;
  for (const e of all) {
    if (below(e) > 1) {
      e.style.setProperty('max-height', 'none', 'important');
      e.style.setProperty('height', 'auto', 'important');
    }
  }
  const cut = (e, px, side) => px > 1 ?
    [`${px} px of <${e.localName}> "${e.textContent.trim().replace(/\\s+/g, ' ').slice(0, 40)}" are cut off ${side}`] : [];
  return all.reverse().flatMap(e => [...cut(e, below(e), 'at the bottom'), ...cut(e, right(e), 'on the right')]);
}"""


def add_parser(sub) -> None:
    p = sub.add_parser("shot", help="take PNG pictures of a rendered page and print their paths, one per line")
    p.add_argument("path")
    p.add_argument("--mode", choices=("light", "dark", "both"), default="light", help="default: light")
    p.add_argument("--width", type=positive, default=1280, metavar="PX",
                   help="width of the window (default: 1280; a phone has about 390)")
    p.add_argument("--full", action="store_true",
                   help=f"one picture of the whole page instead of parts at most {PART} px high, from top to bottom")
    p.add_argument("--out", metavar="DIR", type=Path, default=SHOTS,
                   help=f"where each shot makes a new folder for its pictures (default: {SHOTS})")
    p.add_argument("--timeout", type=positive, default=30, metavar="S",
                   help=f"how long the page may take to load (default: 30); the command ends at most {GRACE_S} s later")
    p.set_defaults(fn=cmd_shot)


def positive(text: str) -> int:
    n = int(text)
    if n < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return n


def cmd_shot(cfg: Config, args) -> None:
    page = Path(args.path).expanduser().resolve()
    if not page.is_file() or page.suffix.lower() not in PAGE_SUFFIXES:
        die(f"{page} is not an HTML file")
    try:
        from playwright.sync_api import Error, sync_playwright
    except ImportError:
        die(f"shot needs Playwright, a dev dependency: run uv sync in {TEMPLATE_DIR.parent}")
    parent = args.out.expanduser().absolute()
    parent.mkdir(parents=True, exist_ok=True)
    out = Path(tempfile.mkdtemp(prefix=f"{page.stem}-", dir=parent))

    def give_up() -> None:
        try:
            kill_children()
            print(f"tidemark: gave up on {page} after {args.timeout + GRACE_S} s", file=sys.stderr, flush=True)
        finally:
            os._exit(1)
    watchdog = threading.Timer(args.timeout + GRACE_S, give_up)
    watchdog.daemon = True
    watchdog.start()
    deadline = time.monotonic() + args.timeout
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            for mode in ("light", "dark") if args.mode == "both" else (args.mode,):
                for shot in shoot(cfg, browser, page, out, mode, args.width, args.full, deadline):
                    print(shot, flush=True)
            browser.close()
    except Error as e:
        if "Executable doesn't exist" in e.message:
            die(f"Playwright's Chromium is missing on this machine: {INSTALL}")
        die(f"no picture of {page}: {e.message}")
    finally:
        watchdog.cancel()


def kill_children() -> None:
    """End every process below this one: a frozen browser does not go when its parent does."""
    listed = subprocess.run(["ps", "-A", "-o", "pid=", "-o", "ppid="], capture_output=True, text=True, timeout=2).stdout
    pairs = [tuple(map(int, line.split())) for line in listed.splitlines()]
    level, below = {os.getpid()}, set()
    while level:
        level = {pid for pid, parent in pairs if parent in level}
        below |= level
    for pid in below:
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def shoot(cfg: Config, browser, page: Path, out: Path, mode: str, width: int, full: bool, deadline: float) -> list[Path]:
    from playwright.sync_api import TimeoutError as Late

    def left() -> float:
        return max(1, (deadline - time.monotonic()) * 1000)  # 0 would mean no limit
    ctx = browser.new_context(viewport={"width": width, "height": 900}, color_scheme=mode, reduced_motion="reduce")
    ctx.route("**", lambda route: route.abort() if route.request.method not in ("GET", "HEAD") else route.continue_())
    ctx.route("file://**", lambda route: from_here(cfg, route))
    tab = ctx.new_page()
    waiting: list[str] = []
    missing: list[str] = []
    tab.on("request", lambda r: waiting.append(r.url))
    tab.on("requestfinished", lambda r: r.url in waiting and waiting.remove(r.url))
    tab.on("requestfailed", lambda r: (r.url in waiting and waiting.remove(r.url), missing.append(r.url)))
    tab.on("response", lambda r: r.status >= 400 and missing.append(r.url))
    try:
        tab.goto(f"{page.as_uri()}?theme={mode}", wait_until="load", timeout=left())
        tab.wait_for_function(LOADED, timeout=left())
        missing += tab.evaluate(UNREADABLE)
        cut = tab.evaluate(UNFOLD)
        tab.evaluate("window.bn && bn.paintCode && bn.paintCode()")  # code far from the window has no colours yet
        wide, height = tab.evaluate("[document.documentElement.scrollWidth, document.documentElement.scrollHeight]")
        if wide > width:
            cut.append(f"the page is {wide} px wide in a window of {width}")
        shots = []
        for name, top, h in [("full", 0, height)] if full else parts(height):
            shots.append(out / f"{mode}-{width}-{name}.png")
            tab.screenshot(path=shots[-1], full_page=True, animations="disabled", timeout=left(),
                           clip={"x": 0, "y": top, "width": wide, "height": h})
    except Late:
        waiting = [url for url in waiting if not url.startswith(page.as_uri())]
        die(f"{page} was not ready in time; " + (f"still waiting for {', '.join(waiting)}" if waiting
                                                 else "a script on it may keep the browser busy"))
    for url in dict.fromkeys(missing):
        print(f"tidemark: did not load: {url[:200] if url.startswith('data:') else url}", file=sys.stderr)
    for line in cut:
        print(f"tidemark: {line}", file=sys.stderr)
    ctx.close()
    return shots


def parts(height: int) -> list[tuple[str, int, int]]:
    """Name, top and height of each part of a page."""
    tops = [0]
    while tops[-1] + PART < height:
        tops.append(tops[-1] + PART - OVERLAP)
    return [(f"{n:02}", top, min(PART, height - top)) for n, top in enumerate(tops, 1)]


def from_here(cfg: Config, route) -> None:
    """Answer a file:// request with the file's place on this machine."""
    site = Site(cfg.roots, TEMPLATE_DIR, cfg.template_aliases, cfg.data_dir)
    asked = Path(site.local_path(urlsplit(route.request.url).path))
    here = site.template_file(asked) or asked
    if here.as_uri() != route.request.url.split("?")[0].split("#")[0] and here.is_file():
        route.fulfill(path=here)
    else:
        route.continue_()
