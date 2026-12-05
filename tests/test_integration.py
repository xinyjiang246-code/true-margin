"""跨模块集成：三个视图必须认同一份订单、同一份结案记录。

单测钉住的是各模块自己的行为；这三条钉的是模块之间：
结案后三处计数一致、导入与换回后三视图同源、低价商品的亏损分支不把接口打挂。
"""

import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

from backend import case_state
from backend.imported_store import TEMPLATE
from backend.olist_store import load_store
from backend.server import DemoServer
from backend.store_investigation import investigate_store

STORE = Path(__file__).resolve().parents[1] / "data" / "simulated-store.json"


class IntegrationBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.before_store = os.environ.get("TRUE_MARGIN_STORE")
        cls.before_state = case_state.STATE_PATH
        os.environ["TRUE_MARGIN_STORE"] = str(STORE)
        case_state.STATE_PATH = Path(cls.tmp.name) / "case-state.json"
        cls.server = DemoServer(0, "", Path(cls.tmp.name) / "workspace.sqlite3",
                                investigation_only=True, demo_model=True)
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)
        case_state.STATE_PATH = cls.before_state
        if cls.before_store is None:
            os.environ.pop("TRUE_MARGIN_STORE", None)
        else:
            os.environ["TRUE_MARGIN_STORE"] = cls.before_store
        cls.tmp.cleanup()

    def call(self, method, path, body=None):
        data = None if body is None else json.dumps(body).encode("utf-8")
        request = urllib.request.Request(self.base + path, data=data, method=method,
                                         headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read().decode("utf-8"))

    def triage(self, source):
        status, body = self.call("GET", f"/api/investigation/triage?source={source}")
        self.assertEqual(status, 200)
        return body

    def activity(self, source="sample", **extra):
        status, body = self.call("POST", "/api/investigation/activity",
                                 dict({"source": source, "question": ""}, **extra))
        self.assertEqual(status, 200, body)
        return body


class ConsistencyTest(IntegrationBase):
    def test_closing_one_case_moves_every_view_by_one(self):
        late_before = self.triage("sample")["summary"]["late"]
        activity_before = self.activity()["late_total"]
        _, card_before = self.call("POST", "/api/investigation/feishu", {"source": "sample"})
        self.assertEqual(activity_before, late_before)
        self.assertIn(f"{late_before} 笔", card_before["preview"])

        store = load_store()
        late = investigate_store(store, {})["late_orders"]
        row = next(item for item in late
                   if item.get("carrier_handoff_at") and item.get("days_late") is not None
                   and item["days_late"] <= 7)
        # 结案要先有凭证：这一单缺首扫，按业务规则先登记一条轨迹，再结案。
        receipt = {"order_id": row["order_id"], "kind": "carrier_trace",
                   "observed_at": (datetime.fromisoformat(row["carrier_handoff_at"])
                                   + timedelta(hours=1)).isoformat(),
                   "source": "集成测试：承运商首扫截图", "origin": "operator_provided"}
        status, _ = self.call("POST", "/api/investigation", {
            "source": "sample", "sku": "", "start": store["history_start"],
            "end": store["history_end"], "question": "", "receipts": [receipt],
            "closed_orders": [row["order_id"]]})
        self.assertEqual(status, 200)

        late_after = self.triage("sample")["summary"]["late"]
        activity_after = self.activity()["late_total"]
        _, card_after = self.call("POST", "/api/investigation/feishu", {"source": "sample"})
        self.assertEqual(late_after, late_before - 1)
        self.assertEqual(activity_after, late_after)
        self.assertIn(f"{late_after} 笔", card_after["preview"])
        self.assertNotIn(f"{late_before} 笔", card_after["preview"])


class SourceSwitchTest(IntegrationBase):
    def test_imported_and_sample_keep_their_own_numbers(self):
        status, imported = self.call("POST", "/api/investigation/import", {"csv": TEMPLATE})
        self.assertEqual(status, 200)
        self.assertEqual(imported["orders"], 3)

        imported_triage = self.triage("imported")
        self.assertEqual(imported_triage["summary"]["orders"], 3)
        imported_activity = self.activity("imported")
        self.assertEqual(imported_activity["orders_total"], 3)
        self.assertEqual(imported_activity["late_total"], imported_triage["summary"]["late"])

        sample_triage = self.triage("sample")
        sample_activity = self.activity("sample")
        store = load_store()
        self.assertEqual(sample_triage["summary"]["orders"], len(store["orders"]))
        self.assertEqual(sample_activity["orders_total"], len(store["orders"]))
        self.assertEqual(sample_activity["late_total"], sample_triage["summary"]["late"])

        status, meta = self.call("GET", "/api/investigation")
        self.assertEqual(status, 200)
        self.assertEqual(meta["imported"]["orders"], 3)

    def test_imported_activity_rejects_a_sample_sku(self):
        self.call("POST", "/api/investigation/import", {"csv": TEMPLATE})
        status, body = self.call("POST", "/api/investigation/activity",
                                 {"source": "imported", "question": "", "sku": "HM-04"})
        self.assertEqual(status, 400)
        self.assertIn("商品", body["error"]["message"])


class CrashChainTest(IntegrationBase):
    def test_every_sku_answers_instead_of_500(self):
        store = load_store()
        verdicts = {}
        for row in store["products"]:
            status, body = self.call("POST", "/api/investigation/activity",
                                     {"source": "sample", "question": "这场值不值得做？",
                                      "sku": row["sku_id"]})
            self.assertEqual(status, 200, f"{row['sku_id']} 返回 {status}：{body}")
            self.assertTrue(body["answer"]["cards"], f"{row['sku_id']} 没有卡片")
            verdicts[row["sku_id"]] = body["answer"]["verdict"]
        self.assertTrue(any("亏" in verdict for verdict in verdicts.values()),
                        f"没有触发亏损分支：{verdicts}")

    def test_unknown_sku_is_a_400_with_a_message(self):
        status, body = self.call("POST", "/api/investigation/activity",
                                 {"source": "sample", "question": "", "sku": "NOT-A-SKU"})
        self.assertEqual(status, 400)
        self.assertIn("商品", body["error"]["message"])


if __name__ == "__main__":
    unittest.main()
