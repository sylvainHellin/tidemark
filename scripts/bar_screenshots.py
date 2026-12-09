"""Render template/example.html with every bar item available and take the top bar screenshots.

Usage: uv run python scripts/bar_screenshots.py [OUT_DIR]
Writes to OUT_DIR (default /var/tmp/tidemark-bar), at iPad landscape, iPad portrait and phone sizes with empty
storage (so each shows its screen's default bar), light theme: the bar alone (bar-<size>.png), the More menu open
(menu-<size>.png) and the Customize bar dialog open (customize-<size>.png). The page gets a send route (Send to agent)
and a stored baseline with two blocks reworded (Changes, Previous, Next, Mark as read).
"""

import json
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
PAGE = (ROOT / "template" / "example.html").as_uri() + "?theme=light"
SEND = (ROOT / "template" / "agent-send.js").read_text()
SIZES = {"ipad-landscape": (1180, 820), "ipad-portrait": (820, 1180), "phone": (390, 844)}


def revise(page):
    """Store a baseline of an older revision: two paragraphs read differently, so the page shows two changes."""
    page.evaluate("""() => {
      const k = 'bn-read:' + document.documentElement.getAttribute('data-doc-id');
      const b = JSON.parse(localStorage.getItem(k));
      b.rev = 'older'; b.src = 'read';
      const ps = b.blocks.map((x, i) => [x, i]).filter(([x]) => x[0] === 'p').slice(1, 3);
      ps.forEach(([x, i]) => { b.blocks[i] = ['p', x[1].split(' ').slice(0, -3).join(' ') + ' as first drafted.']; });
      localStorage.setItem(k, JSON.stringify(b));
    }""")


def main(out):
    out.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for name, (w, h) in SIZES.items():
            ctx = browser.new_context(viewport={"width": w, "height": h}, has_touch=True)
            ctx.add_init_script(SEND + "\nAgentSend.page({api: 'http://tidemark.test/api/', page: 'p1', new: true});")
            ctx.route("http://tidemark.test/api/**", lambda route: route.fulfill(
                status=200, content_type="application/json", body='{"route": "none", "state": "none"}'))
            page = ctx.new_page()
            page.goto(PAGE)
            page.evaluate("localStorage.clear()")
            page.reload()
            page.wait_for_selector(".bn-bar")
            revise(page)
            page.reload()
            page.wait_for_selector("#bn-chg:not([hidden])", state="attached")
            page.evaluate("bn.review.vim(false); window.scrollTo(0, 0)")
            page.wait_for_timeout(300)
            print(name, json.dumps(page.evaluate("bn.bar.state()")))
            bar = page.locator(".bn-bar").bounding_box()
            page.screenshot(path=str(out / f"bar-{name}.png"),
                            clip={"x": 0, "y": 0, "width": w, "height": bar["y"] + bar["height"] + 8})
            page.click("#bn-more")
            page.wait_for_timeout(200)
            page.screenshot(path=str(out / f"menu-{name}.png"))
            page.keyboard.press("Escape")
            page.evaluate("bn.bar.open()")
            page.wait_for_timeout(300)
            page.screenshot(path=str(out / f"customize-{name}.png"))
            ctx.close()
        browser.close()


if __name__ == "__main__":
    main(Path(sys.argv[1] if len(sys.argv) > 1 else "/var/tmp/tidemark-bar"))
