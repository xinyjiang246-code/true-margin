"""真模型（联网）整条演练带：ASK → SCOPE → LATE → RECEIPT → METHOD → PROOF → SHIFT → SEND → DATA → END。

用法：
    python3 -B -m scripts.record_beats_real http://127.0.0.1:8784 docs/real-take.webm

与 record_beats_take 的差别：
- 服务端不带 --demo-model，澄清与补证走 api.deepseek.com（真联网，画面里「联网 N 次」是真的）。
- live 模式下要自己勾两处同意框：查单笔的 #consent、补充凭证的 #tracking-consent。
- live 模式下没有「填入演示轨迹」按钮（该按钮只在演示模式出现），轨迹原文要打进去。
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

QUESTION = "这单晚了十几天，我该找谁要凭证"
TRACE = "订单号：SIM000078\n2026-07-02 17:45:01 承运商首次扫描（演示记录）"

MARKS = []


def glide(page, selector, steps=26):
    box = page.locator(selector).first.bounding_box()
    if not box:
        raise RuntimeError(f"看不到 {selector}")
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2, steps=steps)
    page.wait_for_timeout(170)


def press(page, selector, settle=700):
    glide(page, selector)
    page.locator(selector).first.click()
    page.wait_for_timeout(settle)


def type_into(page, selector, text, delay=45):
    press(page, selector, settle=220)
    page.locator(selector).first.fill("")
    page.type(selector, text, delay=delay)


def wait_text(page, selector, needle, timeout=90):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if needle in page.locator(selector).first.inner_text():
                return
        except Exception:
            pass
        page.wait_for_timeout(250)
    raise RuntimeError(f"{selector} 等不到「{needle}」")


def wait_enabled(page, selector, timeout=60):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if not page.locator(selector).first.is_disabled():
                return
        except Exception:
            pass
        page.wait_for_timeout(250)
    raise RuntimeError(f"{selector} 一直没变成可点")


def open_group(page, group):
    attr = page.locator(f'.nav-group[data-group="{group}"]').first.get_attribute("aria-expanded")
    if attr != "true":
        press(page, f'.nav-group[data-group="{group}"]', settle=420)


def go(page, group, href, settle=900):
    open_group(page, group)
    press(page, f'a[href="{href}"]', settle=settle)


def check(page, selector):
    """自定义样式的同意框：点它包着的那层 label。"""
    page.locator(selector).evaluate("el => el.closest('label').click()")
    page.wait_for_timeout(260)


def mark(t0, name):
    MARKS.append((round(time.time() - t0, 2), name))
    print(f"[{time.strftime('%H:%M:%S')}] {name} +{MARKS[-1][0]:.2f}s", flush=True)


def record(url, output):
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    frames = output.parent / "frames-real"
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

        go(page, "aftersale", "#investigate", settle=1300)
        page.mouse.move(760, 520, steps=18)
        page.wait_for_timeout(500)
        print("mode:", page.locator("#mode-label").inner_text(), flush=True)
        t0 = time.time()
        mark(t0, "TAKE")

        # 01 ASK：勾同意 → 打字 → 发送 → 澄清卡
        check(page, "#consent")
        type_into(page, "#question", QUESTION)
        page.wait_for_timeout(400)
        press(page, "#ask", settle=400)
        wait_text(page, "#clarify", "确认范围并查询", timeout=40)
        page.mouse.move(1150, 760, steps=16)
        page.wait_for_timeout(1500)
        mark(t0, "02-SCOPE-IN")

        # 02 SCOPE：确认范围并查询
        page.locator("#clarify button", has_text="确认范围并查询").first.click()
        wait_text(page, "#status", "完成", timeout=90)
        page.mouse.move(1240, 700, steps=16)
        page.wait_for_timeout(1700)
        mark(t0, "03-LATE-IN")

        # 03 LATE：逐单
        page.mouse.wheel(0, 520)
        page.wait_for_timeout(700)
        page.mouse.wheel(0, 380)
        page.wait_for_timeout(1900)
        mark(t0, "04-RECEIPT-IN")

        # 04 RECEIPT：全店待办
        go(page, "aftersale", "#triage", settle=1200)
        page.mouse.move(1120, 520, steps=16)
        page.wait_for_timeout(700)
        page.mouse.wheel(0, 330)
        page.wait_for_timeout(1800)
        mark(t0, "05-METHOD-IN")

        # 05 METHOD：运行记录 → 设置·模型接口
        go(page, "setup", "#trace", settle=1100)
        page.mouse.wheel(0, 260)
        page.wait_for_timeout(1500)
        go(page, "setup", "#settings", settle=1100)
        page.mouse.wheel(0, 300)
        page.wait_for_timeout(1700)
        mark(t0, "06-PROOF-IN")

        # 06 PROOF：错单号 → 面单 → 正确轨迹 → 确认
        go(page, "aftersale", "#evidence-entry", settle=1000)
        value = page.locator("#order option").first.get_attribute("value")
        page.select_option("#order", value)
        page.wait_for_timeout(400)
        check(page, "#tracking-consent")
        type_into(page, "#tracking-text", "订单号：SMT-000000\n2026-07-30 16:30:00 picked up by carrier")
        press(page, "#tracking-extract", settle=500)
        wait_text(page, "#tracking-status", "不一致", timeout=40)
        page.wait_for_timeout(1500)
        type_into(page, "#tracking-text", f"订单号：{value}\n2026-07-30 14:00:00 label created")
        press(page, "#tracking-extract", settle=500)
        wait_text(page, "#tracking-status", "面单", timeout=40)
        page.wait_for_timeout(1500)
        type_into(page, "#tracking-text", TRACE)
        press(page, "#tracking-extract", settle=500)
        wait_text(page, "#tracking-status", "待店主确认", timeout=40)
        wait_enabled(page, "#tracking-confirm")
        page.mouse.move(1180, 690, steps=16)
        page.wait_for_timeout(1300)
        press(page, "#tracking-confirm", settle=900)
        page.wait_for_timeout(1300)
        mark(t0, "07-SHIFT-IN")

        # 07 SHIFT：待办变化
        go(page, "aftersale", "#results", settle=1100)
        page.mouse.wheel(0, 940)
        page.wait_for_timeout(600)
        page.mouse.wheel(0, 360)
        page.wait_for_timeout(2000)
        mark(t0, "08-SEND-IN")

        # 08 SEND：推飞书
        page.mouse.wheel(0, -1200)
        page.wait_for_timeout(600)
        press(page, "#push-feishu", settle=900)
        page.mouse.wheel(0, 260)
        page.wait_for_timeout(1700)
        mark(t0, "09-DATA-IN")

        # 09 DATA：.xls 被拒 → CSV 导入 → 换回样本
        go(page, "setup", "#data", settle=1000)
        page.set_input_files("#file", str(Path("/tmp/demo-orders.xls")))
        page.wait_for_timeout(1600)
        page.screenshot(path=str(output.parent / "shot-real-xls.png"))
        page.set_input_files("#file", str(Path("/tmp/demo-orders.csv")))
        wait_text(page, "#status", "导入完成", timeout=60)
        page.wait_for_timeout(2000)
        press(page, "#use-sample", settle=900)
        page.wait_for_timeout(1400)
        mark(t0, "10-END-IN")

        # 10 END：使用指引
        go(page, "setup", "#guide", settle=1000)
        page.mouse.wheel(0, 260)
        page.wait_for_timeout(1900)
        mark(t0, "END")

        page.wait_for_timeout(300)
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
