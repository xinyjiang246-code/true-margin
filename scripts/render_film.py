"""逐帧渲染 docs/film.html（确定性时钟），再交给 ffmpeg 编码。

用法：python3 -B -m scripts.render_film http://127.0.0.1:8790/docs/film.html /tmp/filmframes 25
"""
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright


def main(url, outdir, fps=25):
    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    for f in out.glob("*.png"):
        f.unlink()

    with sync_playwright() as play:
        browser = play.chromium.launch(
            channel="chrome", headless=True,
            args=["--force-device-scale-factor=1", "--hide-scrollbars", "--disable-renderer-backgrounding"])
        ctx = browser.new_context(viewport={"width": 1920, "height": 1080}, device_scale_factor=1)
        page = ctx.new_page()
        page.goto(url, wait_until="load")
        page.wait_for_timeout(1500)
        total = page.evaluate("window.__total")
        n = int(total * fps)
        print("total", round(total, 2), "frames", n, flush=True)
        t0 = time.time()
        for i in range(n):
            t = i / fps
            page.evaluate("t => window.__render(t)", t)
            page.screenshot(path=str(out / f"f{i:05d}.png"), animations="disabled")
            if i % 200 == 0:
                el = time.time() - t0
                print(f"{i}/{n}  {el:.0f}s  eta {el/(i+1)*(n-i-1):.0f}s", flush=True)
        ctx.close()
        browser.close()
    print("done", n)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 25)
