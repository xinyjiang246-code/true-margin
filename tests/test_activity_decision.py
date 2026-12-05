"""活动定稿闭环回归：执行单 / 模拟写预览 / 飞书卡片，全部只读、与判定同源。

1. 活动接口返回真实四步 process（听懂→门槛→产能→计划），供前端分步动效；
2. 定稿接口产出执行单与「模拟演示·未真实写入」的写预览，且执行单与最终判定一致
   （判定不加时，执行单的直播时长就回到原时长，不写加时后的数）；
3. 问句还差一个数（ask）时，定稿接口拒绝，不产出半成品执行单；
4. 未配飞书 webhook 时 send=true 只生成预览，不真发。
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
from backend.olist_store import SIMULATED_FILE
from backend.server import DemoServer

QUESTION = "大号收纳盒压了 420 件，多播一小时、折扣再让三个点，值不值？"


class ActivityDecision(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patcher = mock.patch.object(case_state, "STATE_PATH", Path(tmp.name) / "case-state.json")
        patcher.start()
        self.addCleanup(patcher.stop)
        env = mock.patch.dict(os.environ, {"TRUE_MARGIN_STORE": str(SIMULATED_FILE),
                                           "TRUE_MARGIN_FEISHU_WEBHOOK": ""})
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

    def test_activity_returns_four_real_steps(self):
        status, data = self.post("/api/investigation/activity",
                                 {"source": "sample", "question": QUESTION})
        self.assertEqual(status, 200)
        keys = [step["key"] for step in data.get("process", [])]
        self.assertEqual(keys, ["understand", "threshold", "capacity", "plan"])
        for step in data["process"]:
            self.assertTrue(step["detail"])

    def test_decision_sheet_matches_verdict(self):
        _, activity = self.post("/api/investigation/activity",
                                {"source": "sample", "question": QUESTION})
        status, data = self.post("/api/investigation/activity/decision",
                                 {"source": "sample", "question": QUESTION})
        self.assertEqual(status, 200)
        sheet = data["sheet"]
        self.assertTrue(sheet["rows"])
        self.assertTrue(data["write_preview"]["simulated"])
        self.assertIn("未真实写入", data["write_preview"]["disclaimer"])
        self.assertIn("未向任何平台真实写入", data["preview"])
        duration = next(row for row in sheet["rows"] if row["field"] == "live_duration")
        before = activity["params"]["minutes_before"]
        after = activity["params"]["minutes_after"]
        if activity["recommendation"] == "go" and activity["capacity_ok"] and activity["stock_ok"]:
            self.assertEqual(duration["value"], f"{after / 60:g} 小时")
        else:
            self.assertEqual(duration["value"], f"{before / 60:g} 小时")

    def test_decision_rejects_unresolved_question(self):
        status, data = self.post("/api/investigation/activity/decision",
                                 {"source": "sample", "question": "多播一会儿值不值？"})
        self.assertEqual(status, 400)
        self.assertIn("执行单", data["error"]["message"])

    def test_send_without_webhook_only_previews(self):
        status, data = self.post("/api/investigation/activity/decision",
                                 {"source": "sample", "question": QUESTION, "send": True})
        self.assertEqual(status, 200)
        self.assertFalse(data["sent"])
        self.assertFalse(data["configured"])
        self.assertTrue(data["preview"])


if __name__ == "__main__":
    unittest.main()