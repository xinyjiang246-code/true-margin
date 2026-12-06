"""活动页崩溃链：任何一款商品都要给结论，不能 500，也不能把页面打白。

跨页一致性（结案三处同数、导入换回同源）在 test_cross_view_consistency.py；
这里只钉「亏损分支」和「目录外 SKU」这两条会把接口打挂的路。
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
from backend.olist_store import SIMULATED_FILE, load_store
from backend.server import DemoServer


class ActivityCrashChain(unittest.TestCase):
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

    def post(self, payload):
        request = urllib.request.Request(self.base + "/api/investigation/activity",
                                         data=json.dumps(payload).encode(),
                                         headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as error:
            body = json.loads(error.read())
            error.close()
            return error.code, body

    def test_every_sku_answers_with_cards(self):
        verdicts = {}
        for row in load_store()["products"]:
            status, body = self.post({"source": "sample", "question": "这场值不值得做？",
                                      "sku": row["sku_id"]})
            self.assertEqual(status, 200, f"{row['sku_id']} 返回 {status}：{body}")
            self.assertTrue(body["answer"]["cards"], f"{row['sku_id']} 没有卡片")
            verdicts[row["sku_id"]] = body["answer"]["verdict"]
        # 低价款走的是「卖一单亏一单」分支：它最容易在缺 threshold_per_hour 时炸掉。
        self.assertTrue(any("亏" in verdict for verdict in verdicts.values()), verdicts)

    def test_unknown_sku_is_a_400_with_a_message(self):
        status, body = self.post({"source": "sample", "question": "", "sku": "NOT-A-SKU"})
        self.assertEqual(status, 400)
        self.assertIn("商品", body["error"]["message"])


if __name__ == "__main__":
    unittest.main()
