"""评审走查录屏：演示模式下跑通售前→售后→补证→结案→推送全流程，留截图与控制台错误。

用法：先启动 `python3 -B -m backend.server --investigation-only --demo-model --port 8800`，
再 `python3 -B -m scripts.review_walkthrough http://127.0.0.1:8800`。
产物在 output/review/：walkthrough.webm、编号截图、console-errors.json、findings.json。
只读走查＋一次补证＋一次结案（结案状态写 data/case-state.json，走查后可删除复原）。
页面 CSP 禁 unsafe-eval，故等待一律用函数式 evaluate 轮询，不用 wait_for_function。
"""

import json
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

OUT = Path(__file__).resolve().parents[1] / "output" / "review"


def wait_text(page, sel, sub, timeout=25000):
    deadline = time.time() + timeout / 1000
    while time.time() < deadline:
        txt = page.evaluate("(sel) => (document.querySelector(sel) || {}).textContent || ''", sel)
        if sub in txt:
            return txt
        page.wait_for_timeout(250)
    raise RuntimeError(f"等待 {sel} 含「{sub}」超时")


def wait_not_text(page, sel, sub, timeout=25000):
    deadline = time.time() + timeout / 1000
    while time.time() < deadline:
        txt = page.evaluate("(sel) => (document.querySelector(sel) || {}).textContent || ''", sel)
        if sub not in txt:
            return txt
        page.wait_for_timeout(250)
    raise RuntimeError(f"等待 {sel} 不含「{sub}」超时")


def wait_enabled(page, sel, timeout=25000):
    deadline = time.time() + timeout / 1000
    while time.time() < deadline:
        if page.evaluate("(sel) => { const el = document.querySelector(sel); return !!el && !el.disabled; }", sel):
            return
        page.wait_for_timeout(250)
    raise RuntimeError(f"等待 {sel} 可用超时")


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
                if msg.type in ("error", "warning") else None)
        page.goto(url.rstrip("/") + "/investigation", wait_until="domcontentloaded")
        wait_text(page, "#status", "完成")
        if page.locator("#welcome").evaluate("(d) => d.open"):
            shot(page, "01-welcome")
            page.click("#welcome-start")
        wait_not_text(page, "#activity-verdict", "正在算")
        page.wait_for_timeout(600)
        findings["activity_default"] = page.inner_text("#activity-verdict") + " / " + page.inner_text("#activity-reason")
        findings["activity_default_understood"] = page.inner_text("#activity-understood").replace("\n", " ")
        shot(page, "02-activity-nogo")

        page.click('#activity-asks button[data-q="主推哪一款？"]')
        page.wait_for_timeout(1200)
        findings["activity_sku"] = page.inner_text("#activity-verdict") + " / " + page.inner_text("#activity-reason")
        findings["activity_sku_board"] = page.inner_text("#activity-ranking").replace("\n", " / ")
        shot(page, "02b-activity-which-sku")

        page.click('#activity-asks button[data-q="多播一会儿值不值？"]')
        page.wait_for_timeout(900)
        findings["activity_ask"] = page.inner_text("#activity-verdict") + " / " + page.inner_text("#activity-reason")
        findings["activity_ask_options"] = page.inner_text("#activity-clarify").replace("\n", " / ")
        shot(page, "02c-activity-ask-back")

        page.click("#activity-clarify button:first-child")
        page.wait_for_timeout(1200)
        findings["activity_after_answer"] = page.inner_text("#activity-verdict") + " / " + page.inner_text("#activity-reason")
        findings["activity_after_answer_question"] = page.input_value("#activity-question")

        page.click('#activity-controls .seg[data-key="packers"] button[data-value="3"]')
        page.wait_for_timeout(1200)
        findings["activity_temp_worker"] = page.inner_text("#activity-verdict") + " / " + page.inner_text("#activity-reason")
        findings["activity_manual_note"] = page.inner_text("#activity-read")
        shot(page, "03-activity-temp")

        page.get_by_role("link", name="运行记录", exact=True).click()
        page.wait_for_timeout(700)
        findings["nav_trace_click_lands_on"] = page.inner_text("#headline")
        findings["nav_trace_view_hidden"] = page.locator('[data-view="trace"]').evaluate("(el) => el.hidden")
        shot(page, "04-nav-trace-bug")

        page.click('.side-nav a[data-panel="triage"]')
        page.wait_for_selector("#triage tr td")
        page.wait_for_timeout(500)
        shot(page, "05-triage")
        page.locator("#triage .linklike").first.click()
        wait_text(page, "#status", "完成")
        page.locator('#asks button[data-q="这些单该找谁核对什么？"]').click()
        page.get_by_role("button", name="确认范围并查询", exact=True).wait_for(timeout=20000)
        page.wait_for_timeout(500)
        shot(page, "06-clarify")
        page.get_by_role("button", name="确认范围并查询", exact=True).click()
        wait_text(page, "#status", "演示核查完成")
        page.wait_for_timeout(800)
        shot(page, "07-results")

        page.click('.side-nav a[data-panel="supplement"]')
        page.wait_for_selector("#order option", state="attached")
        page.click("#tracking-example")
        page.wait_for_timeout(500)
        findings["tracking_example_button_says"] = page.inner_text("#tracking-status")
        shot(page, "08-tracking-example-bug")

        order_id = page.input_value("#order")
        scope = page.evaluate("() => ({sku: document.querySelector('#sku').value, "
                              "start: document.querySelector('#start').value, end: document.querySelector('#end').value})")
        rep = page.request.post(url.rstrip("/") + "/api/investigation",
                                data=json.dumps({**scope, "use_ai": False}),
                                headers={"Content-Type": "application/json"}).json()
        order = next(row for row in rep["late_orders"] if row["order_id"] == order_id)
        handoff = order["carrier_handoff_at"]
        observed = handoff[:10] + "T08:00:00"
        if observed <= handoff.replace(" ", "T"):
            observed = order["delivered_at"][:10] + "T08:00:00"
        text = f"订单号：{order_id}\n{observed.replace('T', ' ')} 承运商首次扫描（演示记录）"
        page.fill("#tracking-text", text)
        page.click("#tracking-extract")
        wait_enabled(page, "#tracking-confirm")
        page.wait_for_timeout(500)
        shot(page, "09-tracking-quote")
        page.click("#tracking-confirm")
        wait_text(page, "#status", "已登记")
        page.wait_for_timeout(800)
        shot(page, "10-diff-after-supplement")

        close_btn = page.get_by_role("button", name="已核对原件，结案")
        if close_btn.count():
            close_btn.first.click()
            wait_text(page, "#status", "已结案")
            page.wait_for_timeout(600)
        shot(page, "11-closed-case")
        findings["triage_badge_after_close"] = (page.inner_text("#badge-triage")
                                                if page.locator("#badge-triage").is_visible() else "(hidden)")

        page.get_by_role("link", name="这场做不做", exact=True).click()
        wait_not_text(page, "#activity-verdict", "正在算")
        page.wait_for_timeout(600)
        findings["activity_follow_after_close"] = page.inner_text("#activity-follow")
        triage_now = page.request.get(url.rstrip("/") + "/api/investigation/triage").json()["summary"]["late"]
        activity_now = page.request.post(url.rstrip("/") + "/api/investigation/activity",
                                         data=json.dumps({"question": "这批库存清得掉吗", "manual": []}),
                                         headers={"Content-Type": "application/json"}).json()["late_total"]
        findings["late_total_activity_vs_triage"] = [activity_now, triage_now]
        shot(page, "12-activity-stale-count")

        page.get_by_role("link", name="数据源", exact=True).click()
        page.wait_for_timeout(400)
        findings["source_legend"] = page.inner_text("#legend")
        findings["source_name"] = page.inner_text("#source-name")
        shot(page, "13-source-legend")

        csv_path = Path("/tmp/review-orders.csv")
        csv_path.write_text("order_id,sku_id,purchased_at,approved_at,carrier_handoff_at,estimated_delivery_at,delivered_at\n"
                            "A1,SKU-9,2026-11-01 10:00:00,2026-11-01 10:05:00,2026-11-02 09:00:00,2026-11-05 20:00:00,2026-11-09 12:00:00\n"
                            "A2,SKU-9,2026-11-03 10:00:00,2026-11-03 10:05:00,2026-11-04 09:00:00,2026-11-07 20:00:00,2026-11-07 12:00:00\n",
                            encoding="utf-8")
        page.set_input_files("#file", str(csv_path))
        wait_text(page, "#status", "导入完成")
        page.wait_for_timeout(600)
        findings["imported_triage_orders"] = page.request.get(url.rstrip("/") + "/api/investigation/triage").json()["summary"]["orders"]
        page.click("#use-sample")
        wait_text(page, "#status", "筛查完成")
        page.wait_for_timeout(1200)
        findings["sku_select_after_use_sample"] = page.evaluate(
            "() => ({value: document.querySelector('#sku').value, index: document.querySelector('#sku').selectedIndex})")
        findings["triage_after_use_sample"] = page.request.get(url.rstrip("/") + "/api/investigation/triage").json()["summary"]["orders"]
        page.get_by_role("link", name="全店待办", exact=True).click()
        page.wait_for_timeout(800)
        findings["triage_ui_after_switch"] = page.inner_text("#triage-summary")
        shot(page, "14-blank-sku-after-switch-back")

        page.get_by_role("link", name="结果与证据", exact=True).click()
        page.wait_for_timeout(400)
        page.click("#push-feishu")
        wait_text(page, "#feishu-status", "没有真正发送")
        page.wait_for_timeout(500)
        findings["feishu_preview_head"] = page.inner_text("#feishu-status")[:120]
        shot(page, "15-feishu-preview")

        # 崩溃链：活动接口 500 时页面要说人话，控制台不能抛 ReferenceError。
        page.route("**/api/investigation/activity",
                   lambda route: route.fulfill(status=500, content_type="application/json",
                                               body='{"error": {"message": "模拟接口故障"}}'))
        page.get_by_role("link", name="这场做不做", exact=True).click()
        page.wait_for_timeout(600)
        page.click("#activity-ask")
        wait_text(page, "#activity-verdict", "没算出来")
        findings["activity_error_verdict"] = page.inner_text("#activity-verdict")
        findings["activity_error_reason"] = page.inner_text("#activity-reason")
        shot(page, "17-activity-error-handled")
        page.unroute("**/api/investigation/activity")
        page.click("#activity-ask")
        wait_text(page, "#activity-verdict", "先别做")
        context.close()

        mobile = browser.new_context(viewport={"width": 430, "height": 900})
        mpage = mobile.new_page()
        mpage.goto(url.rstrip("/") + "/investigation", wait_until="domcontentloaded")
        wait_text(mpage, "#status", "完成")
        if mpage.locator("#welcome").evaluate("(d) => d.open"):
            mpage.click("#welcome-skip")
        wait_not_text(mpage, "#activity-verdict", "正在算")
        mpage.wait_for_timeout(500)
        findings["mobile_horizontal_overflow"] = mpage.evaluate(
            "() => document.documentElement.scrollWidth > document.documentElement.clientWidth")
        mpage.screenshot(path=str(OUT / "16-mobile-activity.png"), full_page=True)
        mobile.close()
        browser.close()

    time.sleep(2)
    produced = max(frames.glob("*.webm"), key=lambda item: item.stat().st_mtime)
    video = OUT / "walkthrough.webm"
    video.write_bytes(produced.read_bytes())
    (OUT / "console-errors.json").write_text(json.dumps(errors, ensure_ascii=False, indent=2), encoding="utf-8")
    (OUT / "findings.json").write_text(json.dumps(findings, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(findings, ensure_ascii=False, indent=2))
    print("console errors:", len(errors))
    for item in errors[:12]:
        print(" -", item["type"], item["text"][:160])
    print(video)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8800")