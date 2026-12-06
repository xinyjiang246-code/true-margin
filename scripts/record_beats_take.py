"""录一条连续演练带，用来切成六个功能面板的素材。

用法：
    python3 -B -m scripts.record_beats_take http://127.0.0.1:8783 docs/beats-take.webm

和 record_full_demo 的区别：这条不追求走完所有分支，只按面板顺序把
ASK → SCOPE → LATE → RECEIPT → PROOF → SHIFT → SEND 七个动作各停够，
方便按时间点裁成七段。录的时候不插光标外的任何装饰。
"""

import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

CURSOR = """
const dot = document.createElement('div');
dot.id = '__cursor';
dot.style.cssText = 'position:fixed;left:0;top:0;width:14px;height:14px;margin:-7px 0 0 -7px;'
  + 'border-radius:50%;background:#fff;border:2px solid #165DFF;'
  + 'box-shadow:0 0 0 6px rgba(22,93,255,.14),0 2px 12px rgba(22,93,255,.45);opacity:.9;z-index:2147483647;pointer-events:none;'
  + 'transition:transform .08s linear,left .03s linear,top .03s linear';
document.body.appendChild(dot);
document.addEventListener('mousemove', e => {
  dot.style.left = e.clientX + 'px'; dot.style.top = e.clientY + 'px';
}, true);
document.addEventListener('mousedown', () => { dot.style.transform = 'scale(.7)'; }, true);
document.addEventListener('mouseup', () => { dot.style.transform = 'scale(1)'; }, true);
"""

MARKS = []


def glide(page, selector, steps=26):
    box = page.locator(selector).first.bounding_box()
    if not box:
        raise RuntimeError(f"看不到 {selector}")
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2, steps=steps)
    page.wait_for_timeout(180)


def press(page, selector, settle=700):
    glide(page, selector)
    page.locator(selector).first.click()
    page.wait_for_timeout(settle)


def type_into(page, selector, text, delay=55):
    press(page, selector, settle=250)
    page.locator(selector).first.fill("")
    page.type(selector, text, delay=delay)


def wait_text(page, selector, needle, timeout=60):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if needle in page.locator(selector).first.inner_text():
                return
        except Exception:
            pass
        page.wait_for_timeout(300)
    raise RuntimeError(f"{selector} 等不到「{needle}」")


def wait_enabled(page, selector, timeout=45):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if not page.locator(selector).first.is_disabled():
                return
        except Exception:
            pass
        page.wait_for_timeout(300)
    raise RuntimeError(f"{selector} 一直没变成可点")


def open_group(page, group):
    attr = page.locator(f'.nav-group[data-group="{group}"]').first.get_attribute("aria-expanded")
    if attr != "true":
        press(page, f'.nav-group[data-group="{group}"]', settle=420)


def go(page, group, href, settle=900):
    open_group(page, group)
    press(page, f'a[href="{href}"]', settle=settle)


def mark(t0, name):
    MARKS.append((round(time.time() - t0, 2), name))
    print(f"[{time.strftime('%H:%M:%S')}] {name} +{MARKS[-1][0]:.2f}s", flush=True)


def record(url, output):
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    frames = output.parent / "frames-beats"
    frames.mkdir(parents=True, exist_ok=True)
    for stale in frames.glob("*.webm"):
        stale.unlink()

    with sync_playwright() as play:
        browser = play.chromium.launch(channel="chrome", headless=True)
        context = browser.new_context(
            viewport={"width": 1920, "height": 1080},
            record_video_dir=str(frames),
            record_video_size={"width": 1920, "height": 1080},
        )
        page = context.new_page()
        page.goto(url.rstrip("/") + "/investigation", wait_until="domcontentloaded")
        page.wait_for_timeout(1500)
        page.evaluate(CURSOR)

        if page.locator("#welcome").count():
            try:
                if page.locator("#welcome").evaluate("(d) => d.open"):
                    press(page, "#welcome-skip", settle=700)
            except Exception:
                pass

        # 页内导航到「查单笔」，就位后再开始计时；这段之前都是准备，裁掉
        go(page, "aftersale", "#investigate", settle=1400)
        page.mouse.move(760, 560, steps=20)
        page.wait_for_timeout(700)
        t0 = time.time()
        mark(t0, "TAKE")

        # 01 ASK：问一句
        type_into(page, "#question", "最近生意怎么变差了？")
        page.wait_for_timeout(500)
        press(page, "#ask", settle=500)
        wait_text(page, "#clarify", "你想先看哪一项", timeout=40)
        page.mouse.move(1040, 690, steps=18)
        page.wait_for_timeout(1500)
        mark(t0, "02-SCOPE-IN")

        # 02 SCOPE：点「查晚到订单」，等结论
        press(page, "#clarify button:nth-of-type(2)", settle=800)
        wait_text(page, "#status", "完成", timeout=90)
        page.mouse.move(1180, 780, steps=16)
        page.wait_for_timeout(1800)
        mark(t0, "03-LATE-IN")

        # 03 LATE：滚到逐单晚到天数
        page.mouse.wheel(0, 520)
        page.wait_for_timeout(700)
        page.mouse.wheel(0, 380)
        page.wait_for_timeout(1900)
        mark(t0, "04-RECEIPT-IN")

        # 04 RECEIPT：全店待办
        go(page, "aftersale", "#triage", settle=1200)
        page.mouse.move(1130, 520, steps=18)
        page.wait_for_timeout(700)
        page.mouse.wheel(0, 330)
        page.wait_for_timeout(1600)
        mark(t0, "05-PROOF-IN")

        # 05 PROOF：补一条轨迹
        go(page, "aftersale", "#evidence-entry", settle=1000)
        press(page, "#tracking-example", settle=600)
        page.wait_for_timeout(500)
        press(page, "#tracking-extract", settle=900)
        wait_enabled(page, "#tracking-confirm")
        page.mouse.move(1180, 700, steps=16)
        page.wait_for_timeout(1300)
        press(page, "#tracking-confirm", settle=900)
        page.wait_for_timeout(1300)
        mark(t0, "06-SHIFT-IN")

        # 06 SHIFT：待办变化
        go(page, "aftersale", "#results", settle=1100)
        page.mouse.wheel(0, 940)
        page.wait_for_timeout(600)
        page.mouse.wheel(0, 360)
        page.wait_for_timeout(2000)
        mark(t0, "07-SEND-IN")

        # 07 SEND：推到飞书
        page.mouse.wheel(0, -1200)
        page.wait_for_timeout(600)
        press(page, "#push-feishu", settle=900)
        page.mouse.wheel(0, 260)
        page.wait_for_timeout(1800)
        mark(t0, "END")

        page.wait_for_timeout(400)
        context.close()
        browser.close()

    time.sleep(2)
    produced = max(frames.glob("*.webm"), key=lambda item: item.stat().st_mtime)
    output.write_bytes(produced.read_bytes())
    print(output)
    for at, name in MARKS:
        print(f"  {at:>6.2f}  {name}")


if __name__ == "__main__":
    record(sys.argv[1], sys.argv[2])
