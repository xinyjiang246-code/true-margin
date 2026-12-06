"""把 docs/film.html 实时录成母带（11 章，左文右屏 + PROOF 全宽）。

用法：python3 -B -m scripts.record_film http://127.0.0.1:8790/docs/film.html docs/film-take.webm
"""
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright


def main(url, output):
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    frames = output.parent / "frames-film"
    frames.mkdir(parents=True, exist_ok=True)
    for stale in frames.glob("*.webm"):
        stale.unlink()

    with sync_playwright() as play:
        browser = play.chromium.launch(
            channel="chrome", headless=True,
            args=["--autoplay-policy=no-user-gesture-required", "--force-device-scale-factor=1",
                  "--hide-scrollbars", "--disable-renderer-backgrounding"])
        context = browser.new_context(
            viewport={"width": 1920, "height": 1080},
            record_video_dir=str(frames),
            record_video_size={"width": 1920, "height": 1080},
        )
        page = context.new_page()
        page.goto(url, wait_until="load")
        total = page.evaluate("window.__total")
        print("total", round(total, 2))
        page.wait_for_timeout(int((total + 5) * 1000))
        context.close()
        browser.close()

    time.sleep(2)
    produced = max(frames.glob("*.webm"), key=lambda p: p.stat().st_mtime)
    output.write_bytes(produced.read_bytes())
    print(output)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
