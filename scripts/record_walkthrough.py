"""从新手指引开始，把整站真跑一遍（真联网 deepseek-chat），只录屏。

用法：
    python3 -B -m scripts.record_walkthrough http://127.0.0.1:8784 docs/walkthrough-real.webm

与 record_beats_real 的差别：不急着赶章节，按人的节奏走，把每一页都点到；
走不通或看着别扭的地方记到 docs/walkthrough-issues.md 的清单里（同时打印到终端）。
"""

import json
import sys
import time
import traceback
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
ISSUES = []


def issue(name, detail):
    ISSUES.append({"at": MARKS[-1][0] if MARKS else 0, "name": name, "detail": detail})
    print(f"  [ISSUE] {name}: {detail}", flush=True)


def mark(t0, name):
    MARKS.append((round(time.time() - t0, 2), name))
    print(f"[{time.strftime('%H:%M:%S')}] {name} +{MARKS[-1][0]:.2f}s", flush=True)


def glide(page, selector, steps=24):
    box = page.locator(selector).first.bounding_box()
    if not box:
        raise RuntimeError(f"看不到 {selector}")
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2, steps=steps)
    page.wait_for_timeout(160)


def press(page, selector, settle=650):
    glide(page, selector)
    page.locator(selector).first.click()
    page.wait_for_timeout(settle)


def type_into(page, selector, text, delay=55):
    press(page, selector, settle=200)
    page.locator(selector).first.fill("")
    page.type(selector, text, delay=delay)


def wait_text(page, selector, needle, timeout=90):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if needle in page.locator(selector).first.inner_text():
                return True
        except Exception:
            pass
        page.wait_for_timeout(250)
    return False


def wait_enabled(page, selector, timeout=60):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if not page.locator(selector).first.is_disabled():
                return True
        except Exception:
            pass
        page.wait_for_timeout(250)
    return False


def open_group(page, group):
    attr = page.locator(f'.nav-group[data-group="{group}"]').first.get_attribute("aria-expanded")
    if attr != "true":
        press(page, f'.nav-group[data-group="{group}"]', settle=420)


def go(page, group, href, settle=950):
    open_group(page, group)
    press(page, f'a[href="{href}"]', settle=settle)


def check(page, selector):
    """同意框：已经是勾上的就直接过，别把用户的勾点掉（两个框是同一份授权）。"""
    if page.locator(selector).is_checked():
        return True
    for _ in range(2):
        page.locator(selector).evaluate("el => el.closest('label').click()")
        page.wait_for_timeout(240)
        if page.locator(selector).is_checked():
            return True
    page.locator(selector).evaluate("el => el.click()")
    page.wait_for_timeout(240)
    return page.locator(selector).is_checked()


def record(url, output):
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    frames = output.parent / "frames-walk"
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
        page.wait_for_timeout(1600)
        page.evaluate(CURSOR)
        t0 = time.time()

        # 00 新手指引：三步，一页一页看
        mark(t0, "WELCOME")
        if page.locator("#welcome").evaluate("d => d.open"):
            page.mouse.move(960, 900, steps=10)
            page.wait_for_timeout(1800)
            press(page, "#welcome-next", settle=1750)   # 第二步
            press(page, "#welcome-prev", settle=1500)   # 退回第一步（新加的按钮）
            press(page, "#welcome-next", settle=1500)   # 第二步
            press(page, "#welcome-next", settle=1600)   # 第三步
            press(page, "#welcome-next", settle=1100)   # 看这一场
        else:
            issue("新手指引没弹出", "首次打开页面时 #welcome 没有 showModal")

        # 01 售前 · 这场做不做（真模型解析口语）
        mark(t0, "ACT-IN")
        go(page, "presale", "#activity", settle=1300)
        page.mouse.move(1120, 560, steps=14)
        page.wait_for_timeout(900)
        try:
            label = page.locator("#activity-consent-label")
            if label.count() and label.first.is_visible():
                page.locator("#activity-consent").evaluate("el => el.closest('label').click()")
                page.wait_for_timeout(240)
            press(page, "#activity-ask", settle=500)
            wait_enabled(page, "#activity-ask", timeout=45)   # 等这次真模型调用结束
            # 结论是「先别做 / 可以做 / 改一版再做」这类短句，等出现其中之一就算跑通
            verdict = ""
            for _ in range(50):
                verdict = page.locator("#activity-verdict").inner_text().strip()
                if verdict and any(k in verdict for k in ("先别做", "可以做", "改一版", "别做") ):
                    break
                page.wait_for_timeout(200)
            if not verdict or not any(k in verdict for k in ("先别做", "可以做", "改一版", "别做")):
                issue("「算一下」没出结论", f"#activity-verdict：{verdict[:40]}")
            page.wait_for_timeout(1500)
            page.mouse.wheel(0, 320)
            page.wait_for_timeout(1200)
            page.mouse.wheel(0, -320)
            page.wait_for_timeout(600)
        except Exception as exc:
            issue("这场做不做跑不通", f"{type(exc).__name__}: {exc}")
            traceback.print_exc()

        # 02 发货与售后：全店待办
        mark(t0, "TRIAGE-IN")
        go(page, "aftersale", "#triage", settle=1400)
        page.mouse.move(1180, 520, steps=14)
        page.wait_for_timeout(800)
        page.mouse.wheel(0, 300)
        page.wait_for_timeout(1500)

        # 03 查单笔：同意 → 打字 → 发送 → 澄清
        mark(t0, "ASK-IN")
        go(page, "aftersale", "#investigate", settle=1000)
        page.mouse.move(760, 520, steps=14)
        if not check(page, "#consent"):
            issue("同意框点不上", "#consent 点 label 后仍未勾选，发送按钮保持 disabled")
        type_into(page, "#question", QUESTION)
        page.wait_for_timeout(500)
        if not wait_enabled(page, "#ask", timeout=15):
            issue("发送按钮一直灰", "已勾同意并输入问题，#ask 仍 disabled")
            check(page, "#consent")
            wait_enabled(page, "#ask", timeout=10)
        press(page, "#ask", settle=400)
        ok = wait_text(page, "#clarify", "确认范围并查询", timeout=45)
        if not ok:
            issue("澄清卡没出来", f"45 秒内 #clarify 文案：{page.locator('#clarify').inner_text()[:60]}")
        page.mouse.move(1150, 770, steps=14)
        page.wait_for_timeout(1600)

        # 04 确认范围 → 结果
        mark(t0, "SCOPE-IN")
        try:
            page.locator("#clarify button", has_text="确认范围并查询").first.click()
        except Exception as exc:
            issue("确认范围按钮点不到", f"{type(exc).__name__}: {exc}")
            raise
        ok = wait_text(page, "#status", "完成", timeout=90)
        if not ok:
            issue("筛查没完成", f"#status：{page.locator('#status').inner_text()[:60]}")
        page.mouse.move(1240, 700, steps=14)
        page.wait_for_timeout(1800)

        # 05 结果与证据：逐单 + 指标
        mark(t0, "RESULTS-IN")
        go(page, "aftersale", "#results", settle=1100)
        page.mouse.wheel(0, 420)
        page.wait_for_timeout(900)
        page.mouse.wheel(0, 300)
        page.wait_for_timeout(1400)

        # 06 补充凭证：错单号 → 面单 → 正确 → 人确认
        mark(t0, "PROOF-IN")
        go(page, "aftersale", "#evidence-entry", settle=1000)
        value = page.locator("#order option").first.get_attribute("value")
        page.select_option("#order", value)
        page.wait_for_timeout(400)
        check(page, "#tracking-consent")
        if page.locator("#tracking-example").count() == 0 or not page.locator("#tracking-example").first.is_visible():
            issue("live 模式没有「填入演示轨迹」", "该按钮只在演示替身模式出现，真联网时要手打轨迹原文")

        type_into(page, "#tracking-text", "订单号：SMT-000000\n2026-07-30 16:30:00 picked up by carrier")
        press(page, "#tracking-extract", settle=500)
        if not wait_text(page, "#tracking-status", "不一致", timeout=45):
            issue("错单号没被拒", f"#tracking-status：{page.locator('#tracking-status').inner_text()[:60]}")
        page.wait_for_timeout(1500)

        type_into(page, "#tracking-text", f"订单号：{value}\n2026-07-30 14:00:00 label created")
        press(page, "#tracking-extract", settle=500)
        if not wait_text(page, "#tracking-status", "面单", timeout=45):
            issue("只有面单没被拒", f"#tracking-status：{page.locator('#tracking-status').inner_text()[:60]}")
        page.wait_for_timeout(1500)

        type_into(page, "#tracking-text", TRACE)
        press(page, "#tracking-extract", settle=500)
        if not wait_text(page, "#tracking-status", "待店主确认", timeout=45):
            issue("正确轨迹没提取出来", f"#tracking-status：{page.locator('#tracking-status').inner_text()[:60]}")
        wait_enabled(page, "#tracking-confirm")
        page.mouse.move(1180, 690, steps=14)
        page.wait_for_timeout(1300)

        # 07 人点确认 → 待办变化
        mark(t0, "SHIFT-IN")
        press(page, "#tracking-confirm", settle=900)
        page.wait_for_timeout(1500)
        go(page, "aftersale", "#results", settle=1100)
        page.mouse.wheel(0, 700)
        page.wait_for_timeout(1600)

        # 08 推飞书（本机没配群地址，只会摊开待发内容）
        mark(t0, "SEND-IN")
        page.mouse.wheel(0, -900)
        page.wait_for_timeout(600)
        press(page, "#push-feishu", settle=900)
        page.mouse.wheel(0, 240)
        page.wait_for_timeout(1800)
        if "没有真正发送" in page.locator("#feishu-status").inner_text():
            issue("飞书只生成了草稿", "这台机器没配群机器人 webhook，界面写「没有真正发送」，片子里要交代")

        # 09 运行记录
        mark(t0, "TRACE-IN")
        go(page, "setup", "#trace", settle=1100)
        page.mouse.wheel(0, 260)
        page.wait_for_timeout(1500)

        # 10 设置与授权：模型接口那一行
        mark(t0, "SETTINGS-IN")
        go(page, "setup", "#settings", settle=1100)
        page.mouse.wheel(0, 320)
        page.wait_for_timeout(1700)

        # 11 数据源：坏文件被拒 → 导入 CSV → 换回样本
        mark(t0, "DATA-IN")
        go(page, "setup", "#data", settle=1100)
        page.set_input_files("#file", "/tmp/demo-orders.xls")
        page.wait_for_timeout(1700)
        page.set_input_files("#file", "/tmp/demo-orders.csv")
        if not wait_text(page, "#status", "导入完成", timeout=60):
            issue("CSV 导入没完成", f"#status：{page.locator('#status').inner_text()[:60]}")
        page.wait_for_timeout(1800)
        press(page, "#use-sample", settle=900)
        page.wait_for_timeout(1500)

        # 12 使用指引
        mark(t0, "GUIDE-IN")
        go(page, "setup", "#guide", settle=1100)
        page.mouse.wheel(0, 260)
        page.wait_for_timeout(1800)
        press(page, "#show-welcome", settle=1100)
        page.wait_for_timeout(1200)
        press(page, "#welcome-skip", settle=700)
        mark(t0, "END")
        page.wait_for_timeout(600)

        context.close()
        browser.close()

    time.sleep(2)
    produced = max(frames.glob("*.webm"), key=lambda item: item.stat().st_mtime)
    output.write_bytes(produced.read_bytes())
    print(output)
    for at, name in MARKS:
        print(f"  {at:>6.2f}  {name}")
    Path("/tmp/walkthrough-result.json").write_text(json.dumps({"marks": MARKS, "issues": ISSUES}, ensure_ascii=False, indent=1))
    print("issues", len(ISSUES))


if __name__ == "__main__":
    record(sys.argv[1], sys.argv[2])
