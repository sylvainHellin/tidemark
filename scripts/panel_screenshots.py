"""Render template/example.html with comments, general notes and one answered question, and take the panel screenshots.

Usage: uv run python scripts/panel_screenshots.py [OUT_DIR]
Writes template/screenshot-comments.png (1440 by 1100) and, in OUT_DIR (default /var/tmp/tidemark-panel), the
panel open at iPad landscape, iPad portrait and phone sizes, and the general notes dialog at each size.
"""

import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
PAGE = (ROOT / "template" / "example.html").as_uri() + "?theme=light"
NOTES = ("Good overview.\nShorten the reading section to the three items that matter before 30 October.\n"
         "Move the deadline callout above the key figures.")
SIZES = {"ipad-landscape": (1180, 820), "ipad-portrait": (820, 1180), "phone": (390, 844)}


def seed(page):
    """Two comments, the general notes and one answered question, through the page's own API and controls."""
    page.evaluate("""() => {
      const quote = 'State on 16 October 2026';
      const walk = document.createTreeWalker(document.querySelector('main'), NodeFilter.SHOW_TEXT);
      let n; while ((n = walk.nextNode()) && !n.nodeValue.includes(quote));
      const r = document.createRange(), at = n.nodeValue.indexOf(quote);
      r.setStart(n, at); r.setEnd(n, at + quote.length);
      bn.review.addForRange(r, 'Say which commit this state is drawn from.');
      const cards = [...document.querySelectorAll('main *')].filter(e =>
        e.textContent.includes('D1 to D27') && e.textContent.includes('decision-log.md'));
      cards.sort((a, b) => a.textContent.length - b.textContent.length);
      bn.review.addForElement(cards[0], 'D27 is the last one in the log, but D28 is drafted; mention it.');
    }""")
    page.evaluate("s => bn.review.setNotes(s)", NOTES)
    card = page.locator(".question[data-id='tp-82-accept']")
    for value in ("split", "device"):
        card.locator(f"li.q-opt[data-value='{value}'] input").check()
    card.locator("li.q-opt[data-value='split'] .q-opt-btn").click()
    card.locator("li.q-opt[data-value='split'] textarea.q-opt-note").fill("Thinning needs a field test first.")
    page.evaluate("document.activeElement.blur(); window.scrollTo(0, 0)")


def main(out):
    out.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for name, (w, h) in [("comments", (1440, 1100)), *SIZES.items()]:
            page = browser.new_page(viewport={"width": w, "height": h})
            page.goto(PAGE)
            page.evaluate("localStorage.clear()")
            page.reload()
            seed(page)
            if name == "comments":
                page.evaluate("bn.review.vim(false)")  # no page cursor in the template's picture
            page.evaluate("bn.review.open()")
            page.wait_for_timeout(400)
            target = ROOT / "template" / "screenshot-comments.png" if name == "comments" else out / f"panel-{name}.png"
            page.screenshot(path=str(target))
            if name != "comments":
                page.evaluate("bn.review.openNotes()")
                page.wait_for_timeout(300)
                page.screenshot(path=str(out / f"notes-{name}.png"))
            page.close()
        browser.close()


if __name__ == "__main__":
    main(Path(sys.argv[1] if len(sys.argv) > 1 else "/var/tmp/tidemark-panel"))
