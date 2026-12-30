"""`tidemark shot`: PNG pictures of a rendered page, taken once it has loaded and always within a time limit.

    uv run python -m unittest tests.test_shot

They need Chromium: `uv run playwright install chromium-headless-shell`; without it they skip.
"""

from __future__ import annotations

import base64
import http.server
import os
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zlib
from pathlib import Path

RED = (255, 0, 0)


def pixels(path: Path, colour: tuple[int, int, int]) -> int:
    """How many pixels of a PNG have a colour, counted by Chromium's own reader of pictures."""
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        tab = pw.chromium.launch().new_page()
        return tab.evaluate("""async ([png, want]) => { const i = new Image(); i.src = 'data:image/png;base64,' + png; await i.decode();
          const c = new OffscreenCanvas(i.width, i.height).getContext('2d'); c.drawImage(i, 0, 0);
          const d = c.getImageData(0, 0, i.width, i.height).data; let n = 0;
          for (let k = 0; k < d.length; k += 4) n += want.every((v, j) => d[k + j] === v);
          return n; }""", [base64.b64encode(path.read_bytes()).decode(), list(colour)])


def png(width: int, height: int, colour: tuple[int, int, int]) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    rows = (b"\0" + bytes(colour) * width) * height
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


def size(path: Path) -> tuple[int, int]:
    return struct.unpack(">II", path.read_bytes()[16:24])


def corner(path: Path) -> tuple[int, ...]:
    """The colour of the top left pixel, which every PNG row filter leaves as it is."""
    data, i, packed = path.read_bytes(), 8, b""
    while i < len(data):
        n = struct.unpack(">I", data[i:i + 4])[0]
        if data[i + 4:i + 8] == b"IDAT":
            packed += data[i + 8:i + 8 + n]
        i += 12 + n
    return tuple(zlib.decompressobj().decompress(packed, 4)[1:4])


class Pictures(http.server.BaseHTTPRequestHandler):
    """/slow.png answers after a second, /never.png not before the test ends, anything else is missing."""

    def do_GET(self):
        if self.path == "/never.png":
            self.server.over.wait(60)
            return
        if self.path != "/slow.png":
            self.send_error(404)
            return
        time.sleep(1)
        body = png(4, 4, RED)
        self.send_response(200)
        self.send_header("Content-Type", "image/png")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        self.server.changed.append(self.path)
        self.send_response(204)
        self.end_headers()

    def log_message(self, *args):
        pass


def chromium_missing() -> bool:
    try:
        from playwright.sync_api import Error, sync_playwright
    except ImportError:
        return True
    with sync_playwright() as pw:
        try:
            pw.chromium.launch().close()
        except Error as e:
            if "Executable doesn't exist" not in e.message:
                raise
            return True
    return False


def browsers() -> str:
    """Playwright's browser folder, for a test that gives the command another HOME."""
    if os.environ.get("PLAYWRIGHT_BROWSERS_PATH"):
        return os.environ["PLAYWRIGHT_BROWSERS_PATH"]
    cache = "Library/Caches" if sys.platform == "darwin" else ".cache"
    return str(Path.home() / cache / "ms-playwright")


def children(pid: int) -> dict[int, str]:
    """Every process below pid, with its command."""
    listed = subprocess.run(["ps", "-A", "-o", "pid=", "-o", "ppid=", "-o", "command="], capture_output=True, text=True)
    rows = [line.split(None, 2) for line in listed.stdout.splitlines()]
    below: dict[int, str] = {}
    level = {pid}
    while level:
        found = {int(r[0]): r[-1] for r in rows if int(r[1]) in level}
        below |= found
        level = set(found)
    return below


def alive(pids) -> list[int]:
    listed = subprocess.run(["ps", "-A", "-o", "pid=", "-o", "stat="], capture_output=True, text=True).stdout
    running = {int(line.split()[0]) for line in listed.splitlines() if not line.split()[1].startswith("Z")}
    return sorted(running & set(pids))


class Shot(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if chromium_missing():
            raise unittest.SkipTest("no Chromium for Playwright (uv run playwright install chromium-headless-shell)")

    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        (self.tmp / "config.toml").write_text("")
        self.out = self.tmp / "shots"
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Pictures)
        srv.daemon_threads = True
        srv.over = threading.Event()
        srv.changed = self.changed = []
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        self.addCleanup(srv.over.set)
        self.web = f"http://127.0.0.1:{srv.server_address[1]}"

    def page(self, body: str, name: str = "page.html") -> Path:
        path = self.tmp / name
        path.write_text(f"<!DOCTYPE html><html><head><title>T</title></head><body style='margin:0'>{body}</body></html>")
        return path

    def start_shot(self, page: Path, *argv: str, **env: str) -> subprocess.Popen:
        proc = subprocess.Popen([sys.executable, "-m", "tidemark.cli", "shot", str(page), *argv], text=True,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                env={**os.environ, "TIDEMARK_CONFIG": str(self.tmp / "config.toml"), **env})
        self.addCleanup(proc.wait)
        self.addCleanup(proc.kill)
        return proc

    def run_shot(self, page: Path, *argv: str, **env: str) -> subprocess.CompletedProcess:
        proc = self.start_shot(page, "--out", str(self.out), *argv, **env)
        out, err = proc.communicate(timeout=90)
        return subprocess.CompletedProcess(proc.args, proc.returncode, out, err)

    def shots(self, page: Path, *argv: str, **env: str) -> list[Path]:
        res = self.run_shot(page, *argv, **env)
        self.assertEqual(res.returncode, 0, res.stderr)
        return [Path(line) for line in res.stdout.splitlines()]

    def test_waits_for_a_slow_picture_far_down_that_loads_lazily(self):
        page = self.page("<div style='height:9000px'></div>"
                         f"<img loading='lazy' src='{self.web}/slow.png' style='display:block;width:100%;height:3000px'>")
        last = self.shots(page)[-1]
        self.assertEqual(corner(last), RED)

    def test_parts_cover_the_page_from_top_to_bottom_and_overlap(self):
        bands = "".join(f"<div style='height:100px;background:rgb({n},0,0)'></div>" for n in range(30))
        shots = self.shots(self.page(bands))
        self.assertEqual([size(s) for s in shots], [(1280, 1200), (1280, 1200), (1280, 760)])
        self.assertEqual([corner(s)[0] for s in shots], [0, 11, 22])  # tops at 0, 1120 and 2240

    def test_full_page_and_width(self):
        page = self.page("<div style='height:3000px'></div>")
        self.assertEqual([size(s) for s in self.shots(page, "--full", "--width", "390")], [(390, 3000)])

    def test_both_modes_show_the_template_in_its_light_and_dark_colours(self):
        page = self.tmp / "report.html"
        subprocess.run([sys.executable, "-m", "tidemark.cli", "new", str(page), "--title", "T"], check=True,
                       capture_output=True, env={**os.environ, "TIDEMARK_CONFIG": str(self.tmp / "config.toml")})
        light, dark = self.shots(page, "--mode", "both", "--full")
        self.assertGreater(min(corner(light)), 200)
        self.assertLess(max(corner(dark)), 80)

    def test_code_far_down_the_page_has_its_colours_and_the_page_is_not_told_it_prints(self):
        """The template colours a block when a reader comes near it; its print event could change what a page shows."""
        page = self.tmp / "report.html"
        template = (Path(__file__).parent.parent / "template").as_uri()
        for body, seen in (("<pre data-lang='python'><code>return</code></pre>", True), ("<pre><code>return</code></pre>", False)):
            page.write_text(f"<!DOCTYPE html><html data-doc-id='far'><head><title>T</title><link rel='stylesheet' href='{template}/report.css'>"
                            f"<script src='{template}/report.js'></script><style>:root {{ --code-keyword: rgb(255, 0, 0) !important }}"
                            "main pre { font: 900 200px monospace !important }</style>"
                            "<script>addEventListener('beforeprint', () => { document.body.style.display = 'none' })</script></head>"
                            f"<body><main><h1>T</h1><div style='height:6000px'></div>{body}</main></body></html>")
            for argv in ((), ("--full",)):
                with self.subTest(seen=seen, argv=argv):
                    self.assertEqual(pixels(self.shots(page, *argv)[-1], RED) > 1000, seen)

    def test_links_written_on_another_machine_are_found_here(self):
        (self.tmp / "config.toml").write_text('template_aliases = ["~/old/template"]\n')
        page = self.page("<link rel='stylesheet' href='file:///Users/someone/old/template/report.css'>"
                         "<link rel='stylesheet' href='file:///Users/someone/own.css'>")
        (self.tmp / "own.css").write_text("body { background: rgb(1, 2, 3) }")
        res = self.run_shot(page, HOME=str(self.tmp), PLAYWRIGHT_BROWSERS_PATH=browsers())
        self.assertEqual((res.returncode, res.stderr), (0, ""))
        self.assertEqual(corner(Path(res.stdout.strip())), (1, 2, 3))

    def test_names_what_did_not_load(self):
        page = self.page(f"<img src='{self.web}/gone.png'><img src='gone-too.png'>")
        res = self.run_shot(page)
        self.assertEqual(res.returncode, 0)
        self.assertIn(f"did not load: {self.web}/gone.png", res.stderr)
        self.assertIn(f"did not load: {self.tmp.as_uri()}/gone-too.png", res.stderr)

    def test_a_page_that_never_loads_ends_in_time_and_leaves_no_picture(self):
        began = time.monotonic()
        res = self.run_shot(self.page(f"<img src='{self.web}/never.png'>"), "--timeout", "3")
        self.assertLess(time.monotonic() - began, 12)
        self.assertEqual((res.returncode, res.stdout), (1, ""))
        self.assertIn(f"still waiting for {self.web}/never.png", res.stderr)
        self.assertEqual(list(self.out.rglob("*.png")), [])

    def test_a_page_whose_script_never_ends_ends_in_time(self):
        for script in ("while (true) {}", "addEventListener('load', () => setTimeout(() => { while (true) {} }))"):
            began = time.monotonic()
            res = self.run_shot(self.page(f"<script>{script}</script>"), "--timeout", "3")
            self.assertLess(time.monotonic() - began, 12)
            self.assertEqual((res.returncode, res.stdout), (1, ""))
            self.assertIn("tidemark: ", res.stderr)

    def test_a_browser_that_hangs_is_ended_with_the_command(self):
        for frozen in ("headless", "run-driver"):  # Chromium, then Playwright's own process that drives it
            with self.subTest(frozen=frozen):
                began = time.monotonic()
                proc = self.start_shot(self.page(f"<img src='{self.web}/never.png'>"), "--out", str(self.out),
                                       "--timeout", "4")
                while not any("--type=renderer" in c for c in children(proc.pid).values()):
                    self.assertLess(time.monotonic() - began, 4)
                    time.sleep(.05)
                if frozen == "run-driver":  # nobody reads the messages any more either
                    proc.stderr.close()
                    proc.stderr = None
                started = children(proc.pid)
                self.addCleanup(lambda pids=tuple(started): [os.kill(p, signal.SIGKILL) for p in alive(pids)])
                for pid, command in started.items():
                    if frozen in command:
                        os.kill(pid, signal.SIGSTOP)
                proc.communicate(timeout=30)
                self.assertLess(time.monotonic() - began, 4 + 5 + 3)
                self.assertEqual(proc.returncode, 1)
                time.sleep(1)
                self.assertEqual(alive(started), [])

    def test_two_shots_of_one_page_keep_both_sets_of_pictures(self):
        for where in ([], ["--out", str(self.out)]):
            with self.subTest(where=where):
                taken = []
                for height in (3000, 500):
                    page = self.page(f"<div style='height:{height}px'></div>")
                    out, err = self.start_shot(page, *where).communicate(timeout=60)
                    self.assertEqual(err, "")
                    taken.append([Path(line) for line in out.splitlines()])
                    self.addCleanup(shutil.rmtree, taken[-1][0].parent, ignore_errors=True)
                self.assertEqual([size(shot)[1] for shots in taken for shot in shots], [1200, 1200, 760, 900])

    def test_a_page_changes_nothing_on_a_server(self):
        page = self.page(f"<script>fetch('{self.web}/read', {{method: 'POST', mode: 'no-cors'}});"
                         f"navigator.sendBeacon('{self.web}/seen')</script><img src='{self.web}/slow.png' style='display:block'>")
        self.assertEqual(corner(self.shots(page)[0]), RED)
        self.assertEqual(self.changed, [])

    def test_a_scrolling_frame_shows_all_its_rows(self):
        rows = "<div style='height:2000px'></div>"
        frame = "<div style='max-height:{}px;overflow:auto'>{}</div>"
        for body in ("<main>" + frame.format(200, rows) + "</main>",
                     "<main>" + frame.format(300, frame.format(200, rows)) + "</main>",
                     frame.format(300, "<main>" + rows + "</main>")):
            with self.subTest(body=body):
                self.assertEqual([size(s) for s in self.shots(self.page(body), "--full")], [(1280, 2000)])

    def test_says_when_a_frame_still_hides_rows(self):
        res = self.run_shot(self.page("<main><div style='display:flex;flex-direction:column;height:200px'>"
                                      "<div style='overflow:auto'><p style='margin:0;height:900px'>rows</p></div></div></main>"))
        self.assertEqual(res.stderr, 'tidemark: 700 px of <div> "rows" are cut off at the bottom\n')

    def test_says_what_is_wider_than_its_place(self):
        page = self.page("<main><pre style='overflow:auto;margin:0'><div style='width:1580px'>long line</div></pre></main>")
        res = self.run_shot(page)
        self.assertIn("300 px of <pre> \"long line\" are cut off on the right", res.stderr)
        page = self.page("<main><div style='width:1500px;height:950px'></div></main>")
        res = self.run_shot(page)
        self.assertIn("the page is 1500 px wide in a window of 1280", res.stderr)
        self.assertEqual(size(Path(res.stdout.strip())), (1500, 950))

    def test_names_a_picture_that_cannot_be_read(self):
        (self.tmp / "torn.png").write_bytes(png(4, 4, RED)[:40])
        (self.tmp / "empty.png").write_bytes(b"")
        (self.tmp / "sizeless.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'><rect width='9' height='9'/></svg>")
        (self.tmp / "fine.png").write_bytes(png(4, 4, RED))
        res = self.run_shot(self.page("".join(f"<img src='{n}'>" for n in ("torn.png", "empty.png", "sizeless.svg", "fine.png"))))
        self.assertEqual(res.stderr.splitlines(), [f"tidemark: did not load: {self.tmp.as_uri()}/{n}.png" for n in ("torn", "empty")])
        res = self.run_shot(self.page(f"<img src='data:image/png;base64,{'A' * 5000}'>"))
        self.assertIn("did not load: data:image/png;base64,AAA", res.stderr)
        self.assertLess(len(res.stderr), 300)

    def test_a_missing_browser_or_page_says_what_to_do(self):
        res = self.run_shot(self.page(""), PLAYWRIGHT_BROWSERS_PATH=str(self.tmp / "none"))
        self.assertEqual(res.returncode, 1)
        self.assertIn("playwright install chromium-headless-shell", res.stderr)
        res = self.run_shot(self.tmp / "absent.html")
        self.assertEqual(res.returncode, 1)
        self.assertIn("is not an HTML file", res.stderr)


if __name__ == "__main__":
    unittest.main()
