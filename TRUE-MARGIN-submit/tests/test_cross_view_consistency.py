"""跨页一致性回归：两段共用同一笔订单数据。

评审 P1-7/8/9 与 P0-6 的集成测试。全部走真实 HTTP（本机起服务）：
1. 结案 1 单后，待办（徽标的数据源）、活动页「已有 N 笔要跟」、飞书预览三处同数；
2. 导入订单表后，活动页 / 待办 / 推送都算导入店；换回演示样本后都算演示店；
3. 导入店的结案记在内存、不污染演示店磁盘状态；重新导入视为换数据，状态清零；
4. 活动页商品不再写死：空 SKU 由当前目录取，目录外 SKU 明确报错。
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
from backend.olist_store import SIMULATED_FILE, load_store
from backend.server import DemoServer

QUESTION = "多播一小时，值不值？"


class CrossViewConsistency(unittest.TestCase):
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

    def get(self, path):
        with urllib.request.urlopen(self.base + path, timeout=10) as response:
            return json.loads(response.read())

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

    def close_one_sample_order(self):
        store = load_store()
        late = next(row for row in store["orders"]
                    if row.get("carrier_handoff_at") and row.get("delivered_at")
                    and row.get("estimated_delivery_at")
                    and row["delivered_at"][:10] > row["estimated_delivery_at"][:10])
        receipt = {"order_id": late["order_id"], "kind": "carrier_trace",
                   "observed_at": late["carrier_handoff_at"].replace(" ", "T"),
                   "source": "粘贴的承运商轨迹", "origin": "demo"}
        status, _ = self.post("/api/investigation", {
            "source": "sample", "sku": "", "start": store["history_start"], "end": store["history_end"],
            "question": "晚到订单下一步该找谁核对什么？", "use_ai": False,
            "receipts": [receipt], "closed_orders": [late["order_id"]]})
        self.assertEqual(status, 200)
        return late["order_id"]

    def test_close_one_order_keeps_three_counts_equal(self):
        before = self.get("/api/investigation/triage?source=sample")["summary"]
        self.assertEqual(before["late"], 46)
        self.close_one_sample_order()
        triage = self.get("/api/investigation/triage?source=sample")["summary"]
        status, activity = self.post("/api/investigation/activity", {"source": "sample", "question": QUESTION})
        self.assertEqual(status, 200)
        status, feishu = self.post("/api/investigation/feishu", {"source": "sample", "use_ai": False})
        self.assertEqual(status, 200)
        self.assertEqual(triage["late"], 45)
        self.assertEqual(activity["late_total"], 45)
        self.assertEqual(activity["orders_total"], triage["orders"])
        self.assertIn("共 45 笔晚到订单", feishu["preview"])
        # 刷新后（重新读磁盘状态）三处仍然同数
        self.assertEqual(self.get("/api/investigation/triage?source=sample")["summary"]["late"], 45)

    def test_import_then_sample_requests_stay_on_sample(self):
        status, _ = self.post("/api/investigation/import", {"csv": TEMPLATE})
        self.assertEqual(status, 200)
        imported = self.get("/api/investigation/triage?source=imported")["summary"]
        self.assertEqual((imported["orders"], imported["late"]), (3, 1))
        status, activity = self.post("/api/investigation/activity", {"source": "imported", "question": QUESTION})
        self.assertEqual(status, 200)
        self.assertEqual((activity["orders_total"], activity["late_total"]), (3, 1))
        # 只导入了订单：缺售价、成本、库存、上场记录 → 停在「待补资料」，不再拿演示默认值出结论。
        self.assertEqual(activity["status"], "incomplete")
        self.assertTrue(activity["blocked"])
        self.assertIn("售价", activity["missing"])
        self.assertNotIn("after_sales", activity)
        status, feishu = self.post("/api/investigation/feishu", {"source": "imported", "use_ai": False})
        self.assertEqual(status, 200)
        self.assertIn("晚到 1 笔", feishu["preview"])
        self.assertIn("共 3 笔订单", feishu["preview"])
        self.assertIn("本店导入", feishu["preview"])
        # 换回演示样本：不带 source 与带 source=sample 都必须算演示店，不受导入残留影响
        for path in ("/api/investigation/triage", "/api/investigation/triage?source=sample"):
            summary = self.get(path)["summary"]
            self.assertEqual((summary["orders"], summary["late"]), (1185, 46))
        status, activity = self.post("/api/investigation/activity", {"source": "sample", "question": QUESTION})
        self.assertEqual(status, 200)
        self.assertEqual((activity["orders_total"], activity["late_total"]), (1185, 46))

    def test_imported_close_is_kept_and_isolated(self):
        self.post("/api/investigation/import", {"csv": TEMPLATE})
        receipt = {"order_id": "A1001", "kind": "carrier_trace", "observed_at": "2026-09-03T09:30:00",
                   "source": "粘贴的承运商轨迹", "origin": "demo"}
        status, _ = self.post("/api/investigation", {
            "source": "imported", "sku": "", "start": "2026-09-02", "end": "2026-09-14",
            "question": "晚到订单下一步该找谁核对什么？", "use_ai": False,
            "receipts": [receipt], "closed_orders": ["A1001"]})
        self.assertEqual(status, 200)
        self.assertEqual(self.get("/api/investigation/triage?source=imported")["summary"]["late"], 0)
        status, activity = self.post("/api/investigation/activity", {"source": "imported", "question": QUESTION})
        self.assertEqual(status, 200)
        self.assertEqual(activity["late_total"], 0)
        status, feishu = self.post("/api/investigation/feishu", {"source": "imported", "use_ai": False})
        self.assertEqual(status, 200)
        self.assertIn("今天没有必须先追的单", feishu["preview"])
        # 演示店不受影响；磁盘状态里不许出现导入店的单号
        self.assertEqual(self.get("/api/investigation/triage?source=sample")["summary"]["late"], 46)
        disk = json.loads(case_state.STATE_PATH.read_text()) if case_state.STATE_PATH.exists() else {"closed": []}
        self.assertNotIn("A1001", disk["closed"])
        # 重新导入＝换了一份数据，导入店结案清零
        self.post("/api/investigation/import", {"csv": TEMPLATE})
        self.assertEqual(self.get("/api/investigation/triage?source=imported")["summary"]["late"], 1)

    def test_activity_sku_follows_current_catalog(self):
        self.post("/api/investigation/import", {"csv": TEMPLATE})
        status, body = self.post("/api/investigation/activity",
                                 {"source": "imported", "sku": "HM-02", "question": QUESTION})
        self.assertEqual(status, 400)
        self.assertIn("不在当前数据里", body["error"]["message"])
        status, body = self.post("/api/investigation/activity",
                                 {"source": "imported", "sku": "", "question": QUESTION})
        self.assertEqual(status, 200)
        self.assertIn(body["params"]["sku"], ("SKU-01", "SKU-02"))
        self.assertTrue(body["assumptions"])  # 导入店缺经营字段，页面必须声明用了示例参数


if __name__ == "__main__":
    unittest.main()