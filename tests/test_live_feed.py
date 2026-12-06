"""排期接口表单：用户在页面上填地址与鉴权，服务端拉取、校验、接入。

用一个本机小 HTTP 服务当「平台接口」，把成功、嵌套结构、鉴权头、非 JSON 全走一遍。
"""

import json
import threading
import unittest
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from backend import live_feed, live_port, live_schedule

STORE = Path(__file__).resolve().parents[1] / "data" / "simulated-store.json"
PAYLOAD = {"items": [
    {"starts_at": "2026-12-06", "live_title": "平台周末场", "duration_minutes": 120, "discount_rate": 0.15},
    {"starts_at": "2026-12-12", "live_title": "平台年末自播", "duration_minutes": 180, "discount_rate": 0.18},
]}


class Handler(BaseHTTPRequestHandler):
    seen = {}

    def do_GET(self):
        Handler.seen = dict(self.headers)
        if self.path == "/broken":
            body = b"not-json"
        elif self.path == "/nested":
            body = json.dumps({"data": PAYLOAD}).encode()
        else:
            body = json.dumps(PAYLOAD).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class LiveFeedTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.tmp = TemporaryDirectory()
        for module in (live_feed, live_port, live_schedule):
            patch = mock.patch.object(module, "FILE", Path(self.tmp.name) / f"{module.__name__.rsplit('.', 1)[-1]}.json")
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(self.tmp.cleanup)

    def test_test_reports_rows_without_attaching(self):
        live_feed.save("sample", f"{self.base}/feed")
        result = live_feed.fetch("sample", pull=False)
        self.assertEqual(result["count"], 2)
        self.assertEqual(result["preview"][0]["date"], "2026-12-06")
        self.assertEqual(live_port.status("sample")["mode"], "local")

    def test_pull_attaches_and_schedule_switches(self):
        live_feed.save("sample", f"{self.base}/feed")
        result = live_feed.fetch("sample", pull=True)
        self.assertTrue(result["attached"])
        built = live_schedule.build(json.loads(STORE.read_text()), "sample", today=date(2026, 12, 6))
        self.assertTrue(built["external"])
        self.assertEqual([row["date"] for row in built["rows"]], ["2026-12-06", "2026-12-12"])
        self.assertEqual(built["port"]["provider"], "127.0.0.1")

    def test_nested_data_items(self):
        live_feed.save("sample", f"{self.base}/nested")
        self.assertEqual(live_feed.fetch("sample", pull=False)["count"], 2)

    def test_authorization_header_is_sent(self):
        live_feed.save("sample", f"{self.base}/feed", header="X-Shop-Token", token="secret-1")
        live_feed.fetch("sample", pull=False)
        self.assertEqual(Handler.seen.get("X-Shop-Token"), "secret-1")

    def test_bearer_prefix_added_once(self):
        saved = live_feed.save("sample", f"{self.base}/feed", header="Authorization", token="abc123")
        self.assertTrue(saved["token_tail"])
        config = live_feed.config("sample")
        self.assertEqual(config["token"], "Bearer abc123")

    def test_non_json_rejected_with_reason(self):
        live_feed.save("sample", f"{self.base}/broken")
        with self.assertRaises(Exception) as raised:
            live_feed.fetch("sample", pull=False)
        self.assertIn("JSON", str(raised.exception))

    def test_bad_url_rejected(self):
        with self.assertRaises(Exception):
            live_feed.save("sample", "ftp://example.com/feed")

    def test_clear_restores_generated(self):
        live_feed.save("sample", f"{self.base}/feed")
        live_feed.fetch("sample", pull=True)
        live_feed.clear("sample")
        built = live_schedule.build(json.loads(STORE.read_text()), "sample", today=date(2026, 12, 6))
        self.assertFalse(built["external"])
        self.assertEqual(len(built["rows"]), 8)


if __name__ == "__main__":
    unittest.main()
