"""把 docs/intro-cut.html 实时录成 45 秒片头。

用法：python3 -B -m scripts.record_intro_cut docs/intro-cut.html docs/intro-45s.webm
"""

import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright


def main(html, output):
    html, output = Path(html).resolve(), Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    frames = output.parent / "frames-intro"
    frames.mkdir(parents=True, exist_ok=True)
    for stale in frames.glob("*.webm"):
        stale.unlink()

    with sync_playwright() as play:
        browser = play.chromium.launch(channel="chrome", headless=True,
                                       args=["--force-device-scale-factor=1", "--hide-scrollbars"])
        context = browser.new_context(viewport={"width": 1920, "height": 1080},
                                      record_video_dir=str(frames),
                                      record_video_size={"width": 1920, "height": 1080})
        page = context.new_page()
        page.goto(html.as_uri(), wait_until="load")
        # 等 7 张大图解码完再起表，录制头几帧就是第一格切片，不是半张白屏
        page.evaluate("() => Promise.all([...document.images].map(img => img.decode().catch(() => null)))")
        page.wait_for_timeout(200)
        page.evaluate("window.__begin()")
        page.wait_for_timeout(45600)         # 45 秒正片 + 收尾余量
        context.close()
        browser.close()

    time.sleep(2)
    produced = max(frames.glob("*.webm"), key=lambda item: item.stat().st_mtime)
    output.write_bytes(produced.read_bytes())
    print(output)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
