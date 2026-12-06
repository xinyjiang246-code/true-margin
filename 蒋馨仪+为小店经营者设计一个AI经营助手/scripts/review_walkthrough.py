"""评审走查录屏：演示模式下跑通售前→售后→补证→结案→推送全流程，留截图与控制台错误。

用法：先启动 `python3 -B -m backend.server --investigation-only --demo-model --port 8800`，
再 `python3 -B -m scripts.review_walkthrough http://127.0.0.1:8800`。
产物在 output/review/：walkthrough.webm、编号截图、console-errors.json、findings.json。
只读走查＋一次补证＋一次结案。建议用 `TRUE_MARGIN_STATE=/tmp/review-state.json` 启动服务，
把结案写到临时文件，不碰店主本机的 data/case-state.json。
页面 CSP 禁 unsafe-eval，故等待一律用函数式 evaluate 轮询，不用 wait_for_function。
"""

import json
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

OUT = Path(__file__).resolve().parents[1] / "output" / "review"


def read_source_line(page):
    """参数来源那一行：元素在就读，不在就记「缺失」，不让走查因为一次改版整段失败。"""
    node = page.query_selector("#activity-read")
    if not node:
        return "（页面没有「参数来源」这一行）"
    try:
        return node.inner_text().replace("\n", " ")
    except Exception:
        return "（参数来源这一行没渲染）"


def wait_text(page, sel, sub, timeout=25000):
    deadline = time.time() + timeout / 1000
    while time.time() < deadline:
        txt = page.evaluate("(sel) => (document.querySelector(sel) || {}).textContent || ''", sel)
        if sub in txt:
            return txt
        page.wait_for_timeout(250)
    actual = page.evaluate("(sel) => (document.querySelector(sel) || {}).textContent || '(无此元素)'", sel)
    raise RuntimeError(f"等待 {sel} 含「{sub}」超时；当前是「{actual}」")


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


def open_panel(page, group, panel):
    """侧栏分组是折叠的：先展开分组，再点面板。别用可见文字定位，徽标会改名。"""
    if not page.locator(f"#group-{group}").is_visible():
        page.click(f'.nav-group[data-group="{group}"]')
    page.click(f'.side-nav a[data-panel="{panel}"]')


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
            # 三步引导：点「下一步」到底，最后一步按钮变成「看这一场」。
            for _ in range(5):
                if not page.evaluate("() => !!document.querySelector('#welcome')?.open"):
                    break
                page.click("#welcome-next")
                page.wait_for_timeout(220)
        wait_not_text(page, "#activity-verdict", "正在算")
        page.wait_for_timeout(600)
        findings["activity_default"] = page.inner_text("#activity-verdict") + " / " + page.inner_text("#activity-reason")
        # 「这次按哪些参数算的」现在写在结论下面那行，原来的参数块已并入这一行。
        findings["activity_default_read"] = read_source_line(page)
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
        findings["activity_manual_note"] = read_source_line(page)
        shot(page, "03-activity-temp")

        open_panel(page, "setup", "trace")
        page.wait_for_timeout(700)
        findings["nav_trace_click_lands_on"] = page.inner_text("#headline")
        findings["nav_trace_view_hidden"] = page.locator('[data-view="trace"]').evaluate("(el) => el.hidden")
        shot(page, "04-nav-trace-bug")

        open_panel(page, "aftersale", "triage")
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

        open_panel(page, "aftersale", "supplement")
        page.wait_for_selector("#order option", state="attached")
        page.click("#tracking-example")
        page.wait_for_timeout(500)
        findings["tracking_example_button_says"] = page.inner_text("#tracking-status")
        shot(page, "08-tracking-example-bug")

        scope = page.evaluate("() => ({sku: document.querySelector('#sku').value, "
                              "start: document.querySelector('#start').value, end: document.querySelector('#end').value})")
        rep = page.request.post(url.rstrip("/") + "/api/investigation",
                                data=json.dumps({**scope, "use_ai": False}),
                                headers={"Content-Type": "application/json"}).json()
        # 只补一份凭证就能结案的单：晚 7 天内、有交接时间的那几张，缺的正好是首扫。
        # 下拉里只放当前要处理的几单，所以在下拉集合里挑，不去碰全店几千行。
        offered = set(page.eval_on_selector_all("#order option", "els => els.map(el => el.value)"))
        # 缺一份凭证就能进「等你核验原件」的单，补完才看得到结案按钮。
        ready = [case for case in rep.get("cases", [])
                 if case["order_id"] in offered and case["total"] - case["received"] == 1]
        order = next(row for row in rep["late_orders"] if row["order_id"] == ready[0]["order_id"])
        order_id = order["order_id"]
        page.select_option("#order", order_id)
        page.wait_for_timeout(200)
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

        # 结案：补完凭证就地出现的「凭证齐了，核对原件后结案」，点真按钮而不是直接打接口。
        page.wait_for_selector("#close-here button", timeout=15000)
        shot(page, "10a-close-available")
        page.click("#close-here button")
        wait_text(page, "#status", "已结案")
        page.wait_for_timeout(600)
        shot(page, "10b-closed-inline")
        findings["close_path"] = f"补证页就地按钮结案，单号 {order_id}"

        open_panel(page, "aftersale", "results")
        page.wait_for_selector("#cases .case", state="attached", timeout=20000)
        page.wait_for_timeout(1000)
        visible = lambda: page.eval_on_selector_all(
            "#cases .case", "els => els.filter(el => el.offsetParent !== null).length")
        findings["cases_visible_collapsed"] = visible()
        findings["cases_total"] = page.locator("#cases .case").count()
        page.click("#cases .cases-toggle")
        page.wait_for_timeout(500)
        findings["cases_visible_expanded"] = visible()
        page.click("#cases .cases-toggle")
        page.wait_for_timeout(300)
        shot(page, "11-closed-case")
        wait_text(page, "#badge-triage", "45")
        findings["triage_badge_after_close"] = page.inner_text("#badge-triage")

        # 撤销 → 回到 46 → 再结案 → 回到 45：写操作两个方向都能走，审计里各留一条。
        undo = page.locator("#cases button", has_text="撤销结案").first
        findings["undo_visible"] = bool(undo.count()) and undo.is_visible()
        if findings["undo_visible"]:
            undo.click()
            wait_text(page, "#badge-triage", "46")
            findings["badge_after_undo"] = page.inner_text("#badge-triage")
            page.locator("#cases button", has_text="结案").first.click()
            page.wait_for_timeout(1500)
            wait_text(page, "#badge-triage", "45")
            findings["badge_after_reclose"] = page.inner_text("#badge-triage")

        open_panel(page, "presale", "activity")
        wait_not_text(page, "#activity-verdict", "正在算")
        page.wait_for_timeout(600)
        findings["activity_follow_after_close"] = page.inner_text("#activity-follow")
        triage_now = page.request.get(
            url.rstrip("/") + "/api/investigation/triage?source=sample").json()["summary"]["late"]
        activity_now = page.request.post(url.rstrip("/") + "/api/investigation/activity",
                                         data=json.dumps({"question": "这批库存清得掉吗", "manual": []}),
                                         headers={"Content-Type": "application/json"}).json()["late_total"]
        findings["late_total_activity_vs_triage"] = [activity_now, triage_now]
        shot(page, "12-activity-stale-count")

        open_panel(page, "setup", "data")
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
        findings["imported_triage_orders"] = page.request.get(
            url.rstrip("/") + "/api/investigation/triage?source=imported").json()["summary"]["orders"]
        page.click("#use-sample")
        wait_text(page, "#status", "已换回演示样本")
        page.wait_for_timeout(1200)
        findings["sku_select_after_use_sample"] = page.evaluate(
            "() => ({value: document.querySelector('#sku').value, index: document.querySelector('#sku').selectedIndex})")
        findings["triage_after_use_sample"] = page.request.get(
            url.rstrip("/") + "/api/investigation/triage?source=sample").json()["summary"]["orders"]
        open_panel(page, "aftersale", "triage")
        # 等真正换成演示店的数字再读，不然读到的是上一家店留下的文案。
        findings["triage_ui_after_switch"] = wait_text(page, "#triage-summary", "1185 笔订单")
        shot(page, "14-blank-sku-after-switch-back")

        open_panel(page, "aftersale", "results")
        page.wait_for_timeout(400)
        page.click("#push-feishu")
        wait_text(page, "#feishu-status", "没有真正发送")
        page.wait_for_timeout(500)
        findings["feishu_preview_head"] = page.inner_text("#feishu-status")[:120]
        shot(page, "15-feishu-preview")

        # 崩溃链：活动接口 500 时页面要说人话，控制台不能抛 ReferenceError。
        expected = len(errors)
        page.route("**/api/investigation/activity",
                   lambda route: route.fulfill(status=500, content_type="application/json",
                                               body='{"error": {"message": "模拟接口故障"}}'))
        open_panel(page, "presale", "activity")
        page.wait_for_timeout(600)
        page.click("#activity-ask")
        wait_text(page, "#activity-verdict", "没算出来")
        findings["activity_error_verdict"] = page.inner_text("#activity-verdict")
        findings["activity_error_reason"] = page.inner_text("#activity-reason")
        shot(page, "17-activity-error-handled")

        # 设置与授权：模型接口、店铺口径、插件清单、最近写操作都在这一页。
        open_panel(page, "setup", "settings")
        page.wait_for_timeout(900)
        findings["settings_model_mode"] = page.inner_text("#model-state")
        findings["settings_profile"] = page.evaluate("() => document.querySelector('#profile').value")
        findings["settings_plugin_count"] = page.locator("#plugin-list li").count()
        findings["settings_audit_count"] = page.locator("#audit-list li").count()
        shot(page, "18-settings")
        page.select_option("#profile", "strict")
        page.wait_for_timeout(1200)
        findings["settings_profile_after_switch"] = page.evaluate("() => document.querySelector('#profile').value")
        shot(page, "18b-settings-strict")
        strict = page.request.post(url.rstrip("/") + "/api/investigation/activity",
                                   data={"sku": "", "start": "2026-06-18", "end": "2026-12-05",
                                         "question": "多播一小时，值不值？", "controls": {}}).json()
        findings["settings_capacity_after_switch"] = f'{strict["profile"]["id"]} 口径产能 {strict["capacity"]:.0f} 单'
        open_panel(page, "presale", "activity")
        page.wait_for_timeout(1500)
        shot(page, "18c-activity-strict")
        open_panel(page, "setup", "settings")
        page.wait_for_timeout(400)
        page.select_option("#profile", "default")
        page.wait_for_timeout(800)
        open_panel(page, "presale", "activity")
        page.wait_for_timeout(600)
        page.unroute("**/api/investigation/activity")
        del errors[expected:]  # 这一段 500 是故意注入的，不算页面自身报错
        # 用一句确定的、能读成参数的话收尾；别指望输入框里还停着上一轮的补答。
        page.fill("#activity-question", "多播一小时，值不值？")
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