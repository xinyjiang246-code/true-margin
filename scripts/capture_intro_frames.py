"""抓 1920×1080 的干净截屏，供片头快切用（无光标、无弹窗）。

用法：python3 -B -m scripts.capture_intro_frames http://127.0.0.1:8783 docs/frames
"""

import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

VIEWS = [
    ("investigate", "#investigate", 0),
    ("results", "#results", 0),
    ("results-diff", "#results", 620),
    ("triage", "#triage", 0),
    ("evidence", "#evidence-entry", 0),
    ("data", "#data", 0),
    ("settings", "#settings", 0),
]


def main(url, out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as play:
        browser = play.chromium.launch(channel="chrome", headless=True)
        context = browser.new_context(viewport={"width": 1920, "height": 1080}, device_scale_factor=2)
        page = context.new_page()
        page.goto(url.rstrip("/") + "/investigation#investigate", wait_until="domcontentloaded")
        page.wait_for_timeout(1800)
        if page.locator("#welcome").count():
            try:
                if page.locator("#welcome").evaluate("(d) => d.open"):
                    page.click("#welcome-skip")
            except Exception:
                pass
        page.fill("#question", "最近生意怎么变差了？")
        page.click("#ask")
        page.wait_for_timeout(2500)
        page.locator("#clarify button").nth(1).click()
        page.wait_for_timeout(4000)

        for name, href, scroll in VIEWS:
            page.goto(url.rstrip("/") + "/investigation" + href, wait_until="domcontentloaded")
            page.wait_for_timeout(1600)
            if scroll:
                page.mouse.wheel(0, scroll)
                page.wait_for_timeout(900)
            else:
                page.mouse.wheel(0, -4000)
                page.wait_for_timeout(600)
            page.mouse.move(4, 4)
            page.wait_for_timeout(400)
            page.screenshot(path=str(out / f"{name}.png"))
            print(name, flush=True)
        context.close()
        browser.close()


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
