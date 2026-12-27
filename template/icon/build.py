#!/usr/bin/env -S uv run --script --quiet
# /// script
# requires-python = ">=3.9"
# dependencies = ["pillow", "playwright"]
# ///
"""Render every icon of the project from the two SVGs next to this script.

    uv run template/icon/build.py     # needs Playwright's Chromium, as `tidemark shot` does

icon.svg is the full drawing, icon-small.svg the bolder one for browser tabs. Each is a 64 x 64 tile whose
first <rect> is the full-bleed background with rx="0". Favicons get that rect rounded (rx 14) so they read
as a tile in a tab bar; iOS and the web app manifest get the square tile, since the system rounds it. Writes:
  template/favicon.ico, favicon.png (small), apple-touch-icon.png (full)   report and lesson pages, server root
  apps/ui/public/favicon.svg (small), icon-180.png, icon-192.png, icon-512.png (full)   the library app
  apps/ui/public/icon-maskable-512.png   the full drawing, smaller on its tile, for Android launchers with a round mask
  apps/ui/src/logo.svg (small)   the mark in the app's sidebar
"""

import base64
import io
import sys
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
TEMPLATE, PUBLIC = HERE.parent, HERE.parents[1] / "apps/ui/public"


def source(name: str) -> str:
    svg = (HERE / name).read_text()
    if 'rx="0"' not in svg:
        sys.exit(f'{name}: the background <rect> needs rx="0" so the favicons can round it')
    return svg


full = source("icon.svg")
# the bottle within the central 80 % that every launcher mask keeps
head, drawing = full.split("/>", 1)
masked = head + '/><g transform="translate(32 32) scale(.76) translate(-32 -32)">' + drawing.replace("</svg>", "</g></svg>")
small = source("icon-small.svg").replace('rx="0"', 'rx="14"', 1)

with sync_playwright() as pw:
    browser = pw.chromium.launch()

    def render(svg: str, size: int) -> Image.Image:
        page = browser.new_page(viewport={"width": size, "height": size})
        uri = "data:image/svg+xml;base64," + base64.b64encode(svg.encode()).decode()
        page.set_content(f'<body style="margin:0"><img style="display:block" width="{size}" height="{size}" src="{uri}">')
        page.evaluate("document.images[0].decode()")
        png = page.screenshot(omit_background=True)
        page.close()
        return Image.open(io.BytesIO(png))

    render(small, 64).save(TEMPLATE / "favicon.png", optimize=True)
    render(full, 180).convert("RGB").save(TEMPLATE / "apple-touch-icon.png", optimize=True)
    ico = [render(small, size) for size in (48, 32, 16)]
    ico[0].save(TEMPLATE / "favicon.ico", sizes=[i.size for i in ico], append_images=ico[1:])
    (PUBLIC / "favicon.svg").write_text(small)
    (PUBLIC.parent / "src/logo.svg").write_text(small)
    for size in (180, 192, 512):
        render(full, size).convert("RGB").save(PUBLIC / f"icon-{size}.png", optimize=True)
    render(masked, 512).convert("RGB").save(PUBLIC / "icon-maskable-512.png", optimize=True)
    browser.close()
print(f"icons written from {HERE}")
