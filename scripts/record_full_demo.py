"""录一份完整的演示片：从进入页面到补证复查、飞书推送、导入校验。

用法：
    python3 -B -m scripts.record_full_demo http://127.0.0.1:8783 docs/demo-full.webm

服务端用 `--demo-model` 起（脚本替身，不联网、不需要密钥）。
录出来的是一次真实点击流程，不是逐帧渲染；画面上那颗光标由脚本注入，
只出现在录像里，不改变页面本身。
"""

import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

CURSOR = """
const dot = document.createElement('div');
dot.id = '__cursor';
dot.style.cssText = 'position:fixed;left:0;top:0;width:13px;height:13px;margin:-6.5px 0 0 -6.5px;'
  + 'border-radius:50%;background:#fff;border:2px solid #165DFF;'
  + 'box-shadow:0 0 0 5px rgba(22,93,255,.16),0 2px 10px rgba(22,93,255,.5);opacity:.92;z-index:2147483647;pointer-events:none;'
  + 'transition:transform .07s linear,left .02s linear,top .02s linear';
document.body.appendChild(dot);
document.addEventListener('mousemove', e => {
  dot.style.left = e.clientX + 'px'; dot.style.top = e.clientY + 'px';
}, true);
document.addEventListener('mousedown', () => { dot.style.transform = 'scale(.72)'; }, true);
document.addEventListener('mouseup', () => { dot.style.transform = 'scale(1)'; }, true);
"""


def glide(page, selector, steps=26):
    box = page.locator(selector).first.bounding_box()
    if not box:
        raise RuntimeError(f"看不到 {selector}")
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2, steps=steps)
    page.wait_for_timeout(160)


def press(page, selector, settle=700):
    glide(page, selector)
    page.locator(selector).first.click()
    page.wait_for_timeout(settle)


def type_into(page, selector, text, delay=55):
    press(page, selector, settle=250)
    page.locator(selector).first.fill("")
    page.type(selector, text, delay=delay)


def wait_text(page, selector, needle, timeout=60):
    """CSP 不允许 wait_for_function 的字符串求值，这里自己轮询。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if needle in page.locator(selector).first.inner_text():
                return
        except Exception:
            pass
        page.wait_for_timeout(400)
    raise RuntimeError(f"{selector} 等不到「{needle}」")


def wait_enabled(page, selector, timeout=45):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if not page.locator(selector).first.is_disabled():
                return
        except Exception:
            pass
        page.wait_for_timeout(400)
    raise RuntimeError(f"{selector} 一直没变成可点")


def step(name):
    print(f"[{time.strftime('%H:%M:%S')}] {name}", flush=True)


def open_group(page, group):
    attr = page.locator(f'.nav-group[data-group="{group}"]').first.get_attribute("aria-expanded")
    if attr != "true":
        press(page, f'.nav-group[data-group="{group}"]', settle=500)


def go(page, group, href, settle=1100):
    open_group(page, group)
    press(page, f'a[href="{href}"]', settle=settle)


def record(url, output):
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    frames = output.parent / "frames-full"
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
        page.wait_for_timeout(1800)
        page.evaluate(CURSOR)

        # 开场：停在开始核查页，让画面自己站两秒
        if page.locator("#welcome").count():
            try:
                if page.locator("#welcome").evaluate("(d) => d.open"):
                    step("跳过新手指引")
                    press(page, "#welcome-skip", settle=900)
            except Exception:
                pass

        step("A 开始核查页")
        go(page, "aftersale", "#investigate", settle=1600)
        page.mouse.move(960, 620, steps=30)
        page.wait_for_timeout(1600)

        step("B 模糊提问")
        type_into(page, "#question", "最近生意怎么变差了？")
        page.wait_for_timeout(400)
        press(page, "#ask", settle=600)
        wait_text(page, "#clarify", "你想先看哪一项", timeout=40)
        page.wait_for_timeout(2200)

        step("B 澄清分岔：查晚到订单")
        press(page, "#clarify button:nth-of-type(2)", settle=900)
        wait_text(page, "#status", "完成", timeout=90)
        page.wait_for_timeout(3000)

        step("C 结果与证据")
        go(page, "aftersale", "#results", settle=1600)
        page.mouse.wheel(0, 420)
        page.wait_for_timeout(1400)
        page.mouse.wheel(0, 420)
        page.wait_for_timeout(1800)

        step("C 推送到飞书（本机未配群机器人，给预览）")
        page.mouse.wheel(0, -900)
        page.wait_for_timeout(900)
        press(page, "#push-feishu", settle=1500)
        page.mouse.wheel(0, 300)
        page.wait_for_timeout(1800)
        page.screenshot(path=str(output.parent / "shot-full-feishu.png"))

        step("D 全店待办")
        go(page, "aftersale", "#triage", settle=1600)
        page.mouse.wheel(0, 360)
        page.wait_for_timeout(1500)

        step("D 生成群消息草稿")
        press(page, "#triage-draft", settle=1400)
        page.wait_for_timeout(1800)
        page.screenshot(path=str(output.parent / "shot-full-draft.png"))
        press(page, "#draft-close", settle=800)

        step("E 补证：先贴错单号")
        go(page, "aftersale", "#evidence-entry", settle=1400)
        value = page.locator("#order option").first.get_attribute("value")
        page.select_option("#order", value)
        page.wait_for_timeout(500)
        # 演示替身不读原文，勾选同意那一栏本身是隐藏的，不用点
        type_into(page, "#tracking-text",
                  "订单号：SMT-000000\n2026-07-30 16:30:00 picked up by carrier\n"
                  "2026-07-30 15:30:00 承运商已接收")
        press(page, "#tracking-extract", settle=1200)
        page.wait_for_timeout(2400)
        page.screenshot(path=str(output.parent / "shot-full-refuse-1.png"))

        step("F 补证：只有电子面单")
        type_into(page, "#tracking-text",
                  f"订单号：{value}\n2026-07-30 14:00:00 label created")
        press(page, "#tracking-extract", settle=1200)
        page.wait_for_timeout(2400)
        page.screenshot(path=str(output.parent / "shot-full-refuse-2.png"))

        step("G 补证：填入演示轨迹")
        press(page, "#tracking-example", settle=1200)
        page.wait_for_timeout(1200)
        press(page, "#tracking-extract", settle=1400)
        wait_enabled(page, "#tracking-confirm")
        page.wait_for_timeout(2400)
        page.screenshot(path=str(output.parent / "shot-full-extract.png"))
        press(page, "#tracking-confirm", settle=1200)
        page.wait_for_timeout(2600)

        step("H 待办变化")
        go(page, "aftersale", "#results", settle=1600)
        page.mouse.wheel(0, 900)
        page.wait_for_timeout(1600)
        page.mouse.wheel(0, 400)
        page.wait_for_timeout(2400)
        page.screenshot(path=str(output.parent / "shot-full-diff.png"))

        step("I 数据源：先传不支持的 .xls")
        go(page, "setup", "#data", settle=1400)
        page.set_input_files("#file", str(Path("/tmp/demo-orders.xls")))
        page.wait_for_timeout(2000)
        page.screenshot(path=str(output.parent / "shot-full-xls.png"))

        step("I 数据源：导入 CSV")
        page.set_input_files("#file", str(Path("/tmp/demo-orders.csv")))
        wait_text(page, "#status", "导入完成", timeout=60)
        page.wait_for_timeout(2600)
        page.screenshot(path=str(output.parent / "shot-full-import.png"))
        press(page, "#use-sample", settle=1200)
        page.wait_for_timeout(1600)

        step("J 设置与授权")
        go(page, "setup", "#settings", settle=1500)
        page.mouse.wheel(0, 300)
        page.wait_for_timeout(2200)

        step("K 收尾")
        go(page, "setup", "#guide", settle=1500)
        page.mouse.wheel(0, 260)
        page.wait_for_timeout(2000)

        context.close()
        browser.close()

    time.sleep(2)
    produced = max(frames.glob("*.webm"), key=lambda item: item.stat().st_mtime)
    output.write_bytes(produced.read_bytes())
    print(output)


if __name__ == "__main__":
    record(sys.argv[1], sys.argv[2])
