"""插件、证据强度、审计与模型配置的回归测试。

四件事各钉一遍：
1. 插件只读 JSON：带可执行键的、可执行后缀的、字段超纲的都会被拒，且不影响其它插件；
2. 口径真的进计算：换成保守口径，活动页产能从 36 掉到 27；
3. 证据强度只给证据打分：齐/源/窗/一致四项，演示来源最高只到「可结案」，不冒充可申诉；
4. 写操作留痕：补证、结案、撤销各一条；模型配置写文件但不回显密钥。
"""

import json
import os
import stat
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from backend import audit, case_state, evidence_score, model_settings, plugins
from backend.olist_store import SIMULATED_FILE
from backend.server import DemoServer

SCOPE = {"sku": "", "start": "2026-06-18", "end": "2026-12-05"}


def read(path):
    with urllib.request.urlopen(path, timeout=10) as response:
        return json.loads(response.read())


def post(path, body):
    request = urllib.request.Request(path, data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())


class PluginLoading(unittest.TestCase):
    def test_builtin_plugins_load_cleanly(self):
        bundle = plugins.load()
        kinds = {item["kind"] for item in bundle["items"]}
        self.assertEqual(bundle["rejected"], [])
        self.assertEqual(kinds, {"profile", "rule", "source", "action"})
        self.assertEqual(plugins.profile(bundle)["id"], "default")

    def test_rejects_code_and_unknown_fields(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "bad.json").write_text(json.dumps(
                {"id": "bad", "kind": "rule", "title": "坏", "data": {"exec": "rm -rf /"}}), encoding="utf-8")
            (root / "evil.py").write_text("print('hi')", encoding="utf-8")
            (root / "extra.json").write_text(json.dumps(
                {"id": "extra", "kind": "rule", "title": "多字段", "data": {}, "script": "x"}), encoding="utf-8")
            (root / "good.json").write_text(json.dumps(
                {"id": "good", "kind": "rule", "title": "好的", "data": {"weights": {"complete": 40}}}),
                encoding="utf-8")
            bundle = plugins.load(root)
        self.assertEqual([item["id"] for item in bundle["items"]], ["good"])
        reasons = " ".join(item["reason"] for item in bundle["rejected"])
        self.assertIn("exec", reasons)
        self.assertIn("可执行文件", reasons)
        self.assertIn("不认识的字段", reasons)

    def test_profile_knobs_are_whitelisted(self):
        shop = {"data": {"activity": {"pack_per_hour": 9, "temp_hourly": 22, "price": 1}}}
        self.assertEqual(plugins.activity_overrides(shop), {"pack_per_hour": 9.0, "temp_hourly": 22.0})


class EvidenceScoring(unittest.TestCase):
    def config(self, shop=None):
        return plugins.evidence_config(plugins.load(), shop)

    def order(self):
        return {"approved_at": "2026-07-01 09:00:00", "purchased_at": "2026-06-30 20:00:00",
                "delivered_at": "2026-07-12 18:00:00"}

    def items(self, received=True):
        return [{"kind": "first_scan", "status": "received_unverified" if received else "missing"}]

    def receipt(self, origin="operator_provided", source="承运商后台截图", at="2026-07-02T08:00:00"):
        return {"order_id": "A1", "kind": "first_scan", "observed_at": at, "source": source, "origin": origin}

    def test_full_evidence_can_be_claimed(self):
        result = evidence_score.score(self.order(), self.items(), [self.receipt()], self.config())
        self.assertEqual(result["score"], 100)
        self.assertEqual(result["band"], "claim")

    def test_missing_receipt_is_insufficient(self):
        result = evidence_score.score(self.order(), self.items(received=False), [], self.config())
        self.assertEqual(result["score"], 0)
        self.assertEqual(result["band"], "insufficient")
        self.assertIn("齐", result["gap"])

    def test_demo_origin_never_claims(self):
        result = evidence_score.score(self.order(), self.items(), [self.receipt(origin="demo")], self.config())
        self.assertEqual(result["score"], 80)
        self.assertEqual(result["band"], "close")
        self.assertIn("源", result["gap"])

    def test_time_outside_window_fails(self):
        late = self.receipt(at="2026-08-01T08:00:00")
        result = evidence_score.score(self.order(), self.items(), [late], self.config())
        self.assertEqual(result["band"], "insufficient")
        self.assertFalse(result["reasons"][2]["ok"])

    def test_strict_profile_raises_the_bar(self):
        shop = {"data": {"evidence": {"close_at": 85, "claim_at": 95}}}
        result = evidence_score.score(self.order(), self.items(), [self.receipt(origin="demo")], self.config(shop))
        self.assertEqual(result["band"], "insufficient")


class ServerWiring(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        for target, value in ((case_state, "STATE_PATH"), (audit, "PATH"), (plugins, "PROFILE_FILE"),
                              (model_settings, "FILE")):
            patcher = mock.patch.object(target, value, self.tmp / f"{value.lower()}.json")
            patcher.start()
            self.addCleanup(patcher.stop)
        env = mock.patch.dict(os.environ, {"TRUE_MARGIN_STORE": str(SIMULATED_FILE)})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("TRUE_MARGIN_PROFILE", None)
        self.server = DemoServer(0, "", self.tmp / "ws.sqlite3", investigation_only=True, demo_model=True)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.base = f"http://127.0.0.1:{self.server.server_port}"

    def test_profile_switch_changes_capacity(self):
        status, body = post(self.base + "/api/investigation/activity",
                            {"question": "多播一小时能回本吗", "use_ai": False})
        self.assertEqual(status, 200)
        self.assertEqual(body["profile"]["id"], "default")
        self.assertEqual(body["capacity"], 36.0)
        status, body = post(self.base + "/api/config/profile", {"id": "strict", "actor": "测试"})
        self.assertEqual(status, 200)
        status, body = post(self.base + "/api/investigation/activity",
                            {"question": "多播一小时能回本吗", "use_ai": False})
        self.assertEqual(body["profile"]["id"], "strict")
        self.assertEqual(body["capacity"], 27.0)
        status, _ = post(self.base + "/api/config/profile", {"id": "nope"})
        self.assertEqual(status, 400)

    def test_supplement_close_and_reopen_are_audited(self):
        _, report = post(self.base + "/api/investigation", {**SCOPE, "use_ai": False})
        ready = [case for case in report["cases"] if case["total"] - case["received"] == 1]
        order_id = ready[0]["order_id"]
        order = next(row for row in report["late_orders"] if row["order_id"] == order_id)
        when = order["carrier_handoff_at"][:10] + "T08:00:00"
        if when <= order["carrier_handoff_at"].replace(" ", "T"):
            when = order["delivered_at"][:10] + "T08:00:00"
        text = f"订单号：{order_id}\n{when.replace('T', ' ')} 承运商首次扫描（演示记录）"
        _, quote = post(self.base + "/api/investigation/tracking", {**SCOPE, "order_id": order_id, "text": text})
        status, report = post(self.base + "/api/investigation", {
            **SCOPE, "use_ai": False, "actor": "测试",
            "tracking_confirmation": {"order_id": order_id, "text": text,
                                      "quote": quote.get("quote"), "confirmed": True}})
        self.assertEqual(status, 200)
        case = next(row for row in report["cases"] if row["order_id"] == order_id)
        self.assertEqual(case["stage"], "review")
        self.assertEqual(case["evidence"]["band"], "close")
        self.assertTrue(case["can_close"])
        status, _ = post(self.base + "/api/investigation",
                         {**SCOPE, "use_ai": False, "closed_orders": [order_id], "actor": "测试"})
        self.assertEqual(status, 200)
        status, body = post(self.base + "/api/investigation/reopen",
                            {**SCOPE, "order_id": order_id, "actor": "测试"})
        self.assertEqual(status, 200)
        self.assertEqual(body["reopened"], order_id)
        labels = [row["action"] for row in read(self.base + "/api/audit")["items"]]
        self.assertEqual(labels[:3], ["reopen", "close", "supplement"])
        self.assertTrue(all(row["actor"] == "测试" for row in read(self.base + "/api/audit")["items"]))

    def test_config_never_echoes_the_key(self):
        status, body = read(self.base + "/api/config"), None
        self.assertEqual(status["model"]["mode"], "demo")
        self.assertNotIn("sk-", json.dumps(status, ensure_ascii=False))
        status, body = post(self.base + "/api/config/model",
                            {"endpoint": "http://example.com/chat", "model": "x", "key": "sk-1234567890"})
        self.assertEqual(status, 400)
        status, body = post(self.base + "/api/config/model",
                            {"endpoint": "https://api.example.com/chat", "model": "demo-model",
                             "key": "sk-1234567890", "actor": "测试"})
        self.assertEqual(status, 200)
        self.assertEqual(body["model"]["key_tail"], "…7890")
        saved = (self.tmp / "file.json").read_text(encoding="utf-8")
        self.assertIn("TRUE_MARGIN_MODEL_KEY=sk-1234567890", saved)
        self.assertEqual(stat.S_IMODE((self.tmp / "file.json").stat().st_mode), 0o600)
        again = read(self.base + "/api/config")
        self.assertNotIn("sk-1234567890", json.dumps(again, ensure_ascii=False))
        self.assertTrue(again["model"]["configured"])

    def test_plugin_summary_lists_five_without_rejects(self):
        body = read(self.base + "/api/plugins")
        self.assertEqual(len(body["items"]), 5)
        self.assertEqual(body["rejected"], [])


if __name__ == "__main__":
    unittest.main()
