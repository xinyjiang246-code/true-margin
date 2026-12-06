"""Live walkthrough: the same flow as review_walkthrough, but against a real model.

Start the server without demo flags first:
  python3 -B -m backend.server --investigation-only --port 8800
Then:
  python3 -B -m scripts.live_walkthrough http://127.0.0.1:8800

Writes output/live/: live.webm, numbered screenshots, findings.json, console-errors.json.
It reads the store read-only; the one closure it performs writes data/case-state.json,
which is removed at the end so the demo store returns to its initial state.
"""

import json
import os
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

from playwright.sync_api import sync_playwright

OUT = Path(__file__).resolve().parents[1] / "output" / "live"


def wait_text(page, sel, sub, timeout=90000):
    deadline = time.time() + timeout / 1000
    while time.time() < deadline:
        txt = page.evaluate("(s) => (document.querySelector(s) || {}).textContent || ''", sel)
        if sub in txt:
            return txt
        page.wait_for_timeout(300)
    raise RuntimeError(f"等待 {sel} 含「{sub}」超时")


ROOT = Path(__file__).resolve().parents[1]


def open_group(page, name):
    """侧导航按组折叠：点链接前先把所在组展开，否则链接不可见。"""
    page.evaluate("(g) => { const b = document.querySelector(`.nav-group[data-group=\"${g}\"]`);"
                  " if (b && b.getAttribute('aria-expanded') !== 'true') b.click(); }", name)
    page.wait_for_timeout(200)


def first_scan_line(order_id):
    """Pick a first-scan timestamp that sits inside the order's real window."""
    store = json.loads((ROOT / "data" / "simulated-store.json").read_text(encoding="utf-8"))
    found = next((row for row in store["orders"] if row["order_id"] == order_id), None)
    if not found:
        return "2026-07-02 14:30 快件已由承运商揽收"
    start = datetime.fromisoformat(found["approved_at"]) + timedelta(hours=4)
    return start.strftime("%Y-%m-%d %H:%M") + " 快件已由承运商揽收"


def main(url):
    OUT.mkdir(parents=True, exist_ok=True)
    frames = OUT / "frames"
    frames.mkdir(exist_ok=True)
    for stale in frames.glob("*.webm"):
        stale.unlink()
    errors, findings = [], {}
    shot = lambda page, name: page.screenshot(path=str(OUT / f"{name}.png"), full_page=False)

    with sync_playwright() as play:
        browser = play.chromium.launch(channel="chrome", headless=True)
        context = browser.new_context(viewport={"width": 1280, "height": 900},
                                      record_video_dir=str(frames),
                                      record_video_size={"width": 1280, "height": 900})
        page = context.new_page()
        page.on("pageerror", lambda exc: errors.append({"type": "pageerror", "text": str(exc)}))
        page.on("console", lambda msg: errors.append({"type": "console", "level": msg.type, "text": msg.text})
                if msg.type in ("error",) else None)
        page.goto(url.rstrip("/") + "/investigation", wait_until="domcontentloaded")
        wait_text(page, "#status", "完成")
        page.evaluate("() => { const d = document.querySelector('#welcome'); if (d && d.open) d.close(); }")
        page.evaluate("() => { for (const id of ['#consent', '#activity-consent', '#tracking-consent']) {"
                      " const box = document.querySelector(id); if (box && !box.checked) box.click(); } }")
        page.wait_for_timeout(1200)
        findings["model_mode"] = page.inner_text("#mode-label")
        shot(page, "01-home")

        open_group(page, "aftersale")
        page.click('.side-nav a[data-panel="investigate"]')
        page.wait_for_timeout(300)
        page.evaluate("() => { for (const id of ['#consent', '#activity-consent', '#tracking-consent']) {"
                      " const box = document.querySelector(id); if (box && !box.checked) box.click(); } }")
        page.wait_for_timeout(200)
        findings["consent"] = page.evaluate("() => ({main: !!document.querySelector('#consent')?.checked,"
                                            " act: !!document.querySelector('#activity-consent')?.checked,"
                                            " track: !!document.querySelector('#tracking-consent')?.checked})")

        open_group(page, "presale")
        page.click('.side-nav a[data-panel="activity"]')
        page.wait_for_timeout(300)
        page.fill("#activity-question", "大号压货了，明晚想多卖点，把场子拉长到三个钟头，折扣再让两个点，人也不够")
        page.click("#activity-ask")
        page.wait_for_function("() => { const v = document.querySelector('#activity-verdict');"
                               " return v && v.textContent.trim() && v.textContent.trim() !== '正在算'; }",
                               timeout=60000)
        page.wait_for_timeout(400)
        findings["activity_verdict"] = page.inner_text("#activity-verdict")
        findings["activity_reason"] = page.inner_text("#activity-reason")
        findings["activity_plan"] = page.inner_text("#activity-plan")[:400] if not page.locator("#activity-plan").is_hidden() else ''
        shot(page, "02-activity-model")

        open_group(page, "aftersale")
        page.click('.side-nav a[data-panel="investigate"]')
        page.wait_for_timeout(300)
        options = page.locator("#sku option").evaluate_all("els => els.map(e => e.value)")
        page.select_option("#sku", value="HM-02" if "HM-02" in options else (options[1] if len(options) > 1 else ""))
        page.locator('#asks button[data-q="这些单该找谁核对什么？"]').click()
        page.get_by_role("button", name="确认范围并查询", exact=True).wait_for(timeout=60000)
        findings["clarify"] = page.inner_text("#clarify")[:300]
        shot(page, "03-clarify-model")
        page.get_by_role("button", name="确认范围并查询", exact=True).click()
        wait_text(page, "#status", "模型核查完成")
        page.wait_for_timeout(900)
        findings["diagnosis"] = page.inner_text("#answer")[:400]
        shot(page, "04-results-model")

        open_group(page, "setup")
        page.click('.side-nav a[data-panel="trace"]')
        page.wait_for_timeout(600)
        findings["trace_rows"] = page.locator("#trace tr").count() - 1
        findings["trace_model_mark"] = not page.locator("#mark-trace").is_hidden()
        findings["trace_text"] = page.inner_text("#trace")[:600]
        shot(page, "05-trace-model")

        open_group(page, "aftersale")
        page.click('.side-nav a[data-panel="supplement"]')
        page.wait_for_selector("#order option", state="attached")
        orders = page.locator("#order option").evaluate_all("els => els.map(e => e.value).filter(v => v)")
        findings["tracking_order_options"] = len(orders)
        if orders and not page.input_value("#order"):
            page.select_option("#order", value=orders[0])
        findings["tracking_order"] = page.input_value("#order")
        chosen = page.input_value("#order")
        departed = first_scan_line(chosen)
        arrived = (datetime.fromisoformat(departed[:16]) + timedelta(days=2)).strftime("%Y-%m-%d %H:%M")
        page.fill("#tracking-text",
                  f"订单号：{chosen}\n{departed}\n{arrived} 到达转运中心")
        page.click("#tracking-extract")
        page.wait_for_function("() => { const s = document.querySelector('#tracking-status').textContent.trim();"
                               " return s.length > 0 && !s.startsWith('正在核对'); }", timeout=90000)
        findings["tracking_example"] = page.inner_text("#tracking-status")
        findings["tracking_text"] = page.input_value("#tracking-text")[:160]
        shot(page, "06-tracking-model")

        page.click("#tracking-refuse")
        page.wait_for_timeout(300)
        page.click("#tracking-extract")
        page.wait_for_function("() => { const s = document.querySelector('#tracking-status').textContent.trim();"
                               " return s.length > 0 && !s.startsWith('正在'); }", timeout=60000)
        findings["refusal"] = page.inner_text("#tracking-status")
        shot(page, "07-refusal")
        context.close()
        browser.close()

    time.sleep(2)
    produced = max(frames.glob("*.webm"), key=lambda item: item.stat().st_mtime)
    (OUT / "live.webm").write_bytes(produced.read_bytes())
    (OUT / "console-errors.json").write_text(json.dumps(errors, ensure_ascii=False, indent=2), encoding="utf-8")
    (OUT / "findings.json").write_text(json.dumps(findings, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(findings, ensure_ascii=False, indent=2))
    print("console errors:", len(errors))
    for item in errors[:8]:
        print(" -", item["type"], item["text"][:160])


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8800")
