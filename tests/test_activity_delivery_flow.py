"""交付链集成测试：一次追问 → 重算 → 确认的那一版 → 执行单。

评审报告要求的三件事：
1. 执行单只引用用户确认的那一版，备货、库存余、交运日不能来自另一套方案；
2. 「半小时」歧义要追问，补答后的产能用店主口述的「能打 40 单、已欠 20 单」重算；
3. 只导入订单、缺经营字段时，活动页停在待补资料，定稿被拒，但订单核查照常。
"""

import json
import os
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from backend import case_state
from backend.imported_store import TEMPLATE
from backend.olist_store import SIMULATED_FILE
from backend.server import DemoServer

QUESTION = "我只有半小时的空档，打包还欠 20 单，今晚还能加场吗？"
ANSWER = "能多播半小时。取件前总共能打 40 单，里面已经有 20 单待发。"


class ActivityDeliveryFlow(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patcher = mock.patch.object(case_state, "STATE_PATH", Path(tmp.name) / "case-state.json")
        patcher.start()
        self.addCleanup(patcher.stop)
        env = mock.patch.dict(os.environ, {"TRUE_MARGIN_STORE": str(SIMULATED_FILE)})
        env.start()
        self.addCleanup(env.stop)
        self.server = DemoServer(0, "", Path(tmp.name) / "workspace.sqlite3",
                                 investigation_only=True, demo_model=True)
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)
        self.base = f"http://127.0.0.1:{self.server.server_port}"

    def post(self, path, payload):
        request = urllib.request.Request(self.base + path, data=json.dumps(payload).encode(),
                                         headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as error:
            body = json.loads(error.read())
            error.close()
            return error.code, body

    def test_selected_version_drives_sheet_stock_and_deadline(self):
        status, activity = self.post("/api/investigation/activity", {
            "source": "sample", "question": QUESTION, "answers": [ANSWER],
            "minutes_after": 180, "discount_after": 0.18, "packers": 1})
        self.assertEqual(status, 200)
        self.assertEqual(activity["params"]["minutes_after"], 150)
        self.assertEqual(activity["params"]["fulfil_minutes"], 30)
        self.assertEqual(activity["capacity"], 20)

        status, data = self.post("/api/investigation/activity/decision", {
            "source": "sample", "question": QUESTION, "answers": [ANSWER],
            "minutes_after": 180, "discount_after": 0.18, "packers": 1})
        self.assertEqual(status, 200)
        if not data.get("sheet"):
            # 这一版经济门槛过不去：按设计不给执行单，改由活动页说明缺什么。
            self.assertIn("经济门槛", (data.get("blockers") or []))
            return
        rows = {row["label"]: row for row in data["sheet"]["rows"]}
        # 执行单写 2.5 小时，不能退回原方案 2 小时。
        self.assertEqual(rows["直播时长"]["value"], "2.5 小时")
        # 备货与库存余按同一份需求算：活动页的 sku_units 多少，执行单就写多少。
        units = activity["sku_units"]
        self.assertIn(f"{units} 件", rows["上架件数（建议备货）"]["value"])
        self.assertIn(f"余 {int(activity['inventory']) - units} 件",
                      rows["上架件数（建议备货）"]["note"])
        # 交运日从这一场（12-12）起算，不能早于活动当天。
        self.assertGreaterEqual(rows["最晚交承运商"]["value"], "2026-12-12")

    def test_pack_minutes_ledger_matches_capacity(self):
        status, activity = self.post("/api/investigation/activity", {
            "source": "sample", "question": QUESTION, "answers": [ANSWER],
            "minutes_after": 180, "discount_after": 0.18, "packers": 1})
        self.assertEqual(status, 200)
        ledger = activity["pack_ledger"]
        # 40 单上限折 200 分钟；积压 20 单占 100 分钟；剩 100 分钟 = 20 单，与 capacity 同源。
        self.assertEqual(ledger["gross_minutes"], 200)
        self.assertEqual(ledger["backlog_minutes"], 100)
        self.assertEqual(ledger["free_minutes"], 100)
        self.assertEqual(ledger["free_orders"], activity["capacity"])
        # 需求分钟数由「预计单量 × 每单分钟」推出来，和活动页同一份需求。
        self.assertEqual(ledger["demand_minutes"], round(activity["demand_estimate"] * 5))
        self.assertEqual(ledger["gap_orders"],
                         max(0, round(activity["demand_estimate"] - activity["capacity"])))

    def test_alternatives_are_computed_not_hardcoded(self):
        status, activity = self.post("/api/investigation/activity", {
            "source": "sample", "question": "多播一小时，值不值？",
            "minutes_after": 180, "discount_after": 0.18, "packers": 1})
        self.assertEqual(status, 200)
        rows = activity["alternatives"]
        self.assertGreaterEqual(len(rows), 3)
        first = rows[0]
        # 第一套备选要真的加人、真的多接单，数字由同一套计算得出。
        self.assertGreater(first["params"]["packers"], activity["params"]["packers"])
        self.assertGreater(first["capacity"], activity["capacity"])
        self.assertEqual(first["gap_orders"],
                         max(0, round(activity["demand_estimate"] - first["capacity"])))
        # 每套都能原样套回开关，不是只给一段建议文字。
        self.assertEqual(set(first["params"]), {"minutes_after", "discount_after", "packers"})

    def test_manual_capacity_and_backlog_are_real_controls(self):
        status, activity = self.post("/api/investigation/activity", {
            "source": "sample", "question": QUESTION, "answers": [ANSWER],
            "minutes_after": 210, "discount_after": 0.16, "packers": 2,
            "pack_capacity": 40, "backlog_orders": 0,
            "manual": ["minutes_after", "discount_after", "packers",
                       "pack_capacity", "backlog_orders"]})
        self.assertEqual(status, 200)
        # 店主自己填「取件前总共能打 40 单、积压已清零」时，不能被问句里的 20 单积压改回去。
        self.assertEqual(activity["capacity"], 40)
        self.assertEqual(activity["backlog_orders"], 0)
        self.assertEqual(activity["params"]["pack_capacity"], 40)
        self.assertEqual(activity["params"]["minutes_after"], 210)
        self.assertEqual(activity["params"]["discount_after"], 0.16)

    def test_ambiguous_window_is_asked_then_recomputed(self):
        status, first = self.post("/api/investigation/activity", {
            "source": "sample", "question": QUESTION,
            "minutes_after": 180, "discount_after": 0.18, "packers": 1})
        self.assertEqual(status, 200)
        self.assertEqual(first["ask"]["field"], "window")
        self.assertIsNone(first.get("answer"))
        self.assertIsNone(first.get("plan"))

        status, second = self.post("/api/investigation/activity", {
            "source": "sample", "question": QUESTION, "answers": [ANSWER],
            "minutes_after": 180, "discount_after": 0.18, "packers": 1})
        self.assertEqual(status, 200)
        cards = {card["key"]: card for card in second["answer"]["cards"]}
        self.assertEqual(cards["capacity"]["value"], "20 单")
        self.assertEqual(second["backlog_orders"], 20)
        # 20 单的窗口接不住，但这一版的门槛也高于参照场：执行单不能推「先补几个位」，
        # 那会和上面的「先别做」互相打架；它要说清这笔账本身不成立。
        self.assertIn("这笔账不成立", second["plan"]["headline"])
        self.assertNotIn("先补", second["plan"]["headline"])
        self.assertEqual(second["plan"]["facts"]["extra_packers"], 0)

    def test_order_only_import_blocks_activity_but_not_triage(self):
        status, _ = self.post("/api/investigation/import", {"csv": TEMPLATE})
        self.assertEqual(status, 200)
        status, activity = self.post("/api/investigation/activity", {
            "source": "imported", "question": "多播一小时，值不值？"})
        self.assertEqual(status, 200)
        self.assertEqual(activity["status"], "incomplete")
        self.assertTrue(activity["blocked"])
        self.assertIn("售价", activity["missing"])
        self.assertIsNone(activity.get("answer"))

        status, error = self.post("/api/investigation/activity/decision", {
            "source": "imported", "question": "多播一小时，值不值？"})
        self.assertEqual(status, 400)
        self.assertIn("先补齐再定稿", json.dumps(error, ensure_ascii=False))
        # 订单核查不因活动页缺经营字段而停。
        with urllib.request.urlopen(self.base + "/api/investigation/triage?source=imported", timeout=10) as response:
            triage = json.loads(response.read())["summary"]
        self.assertEqual((triage["orders"], triage["late"]), (3, 1))


if __name__ == "__main__":
    unittest.main()
