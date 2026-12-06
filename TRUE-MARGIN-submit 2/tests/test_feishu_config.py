"""飞书这一侧：配置落在本机、两种域名都认、真发一张卡片出去。"""

import json
import os
import stat
import threading
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from backend import case_state, feishu_settings
from backend.feishu_daily import WEBHOOK_ENV
from backend.olist_store import SIMULATED_FILE
from backend.server import DemoServer


class _Hook(BaseHTTPRequestHandler):
    posts = []

    def do_POST(self):
        size = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(size)
        _Hook.posts.append(json.loads(body.decode("utf-8")))
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"code":0,"msg":"ok"}')

    def log_message(self, *_args):
        pass


class FeishuConfig(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        patcher = mock.patch.object(feishu_settings, "FILE", self.dir / "feishu.env")
        patcher.start()
        self.addCleanup(patcher.stop)
        clean = mock.patch.dict(os.environ, {}, clear=False)
        clean.start()
        os.environ.pop(WEBHOOK_ENV, None)
        self.addCleanup(clean.stop)

    def test_save_accepts_both_editions_and_is_private(self):
        state = feishu_settings.save("https://open.feishu.cn/open-apis/bot/v2/hook/abc123")
        self.assertTrue(state["configured"])
        self.assertEqual(state["host"], "open.feishu.cn")
        self.assertEqual(stat.S_IMODE(feishu_settings.FILE.stat().st_mode), 0o600)
        self.assertEqual(os.environ[WEBHOOK_ENV], "https://open.feishu.cn/open-apis/bot/v2/hook/abc123")

        state = feishu_settings.save("https://open.larksuite.com/open-apis/bot/v2/hook/xyz789")
        self.assertEqual(state["host"], "open.larksuite.com")

    def test_rejects_addresses_that_are_not_group_bots(self):
        for url in ("http://open.feishu.cn/open-apis/bot/v2/hook/x",
                    "https://example.com/open-apis/bot/v2/hook/x",
                    "https://open.feishu.cn/open-apis/bot/v2/other/x"):
            with self.assertRaises(Exception, msg=url):
                feishu_settings.save(url)

    def test_save_and_test_routes_are_open_in_demo_package(self):
        server = DemoServer(0, "", self.dir / "workspace.sqlite3",
                            investigation_only=True, demo_model=True)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(server.server_close)
        self.addCleanup(worker.join)
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_port}"
        body = json.dumps({"webhook": "https://open.larksuite.com/open-apis/bot/v2/hook/demo"}).encode()
        request = urllib.request.Request(base + "/api/investigation/feishu-config",
                                         data=body, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=10) as response:
            self.assertEqual(response.status, 200)
            self.assertTrue(json.loads(response.read())["configured"])
        # 保存成功后，测试接口至少不应再是 404；这里指向不可达地址，要求明确报错而不是当没这个接口。
        request = urllib.request.Request(base + "/api/investigation/feishu-test",
                                         data=b"{}", headers={"Content-Type": "application/json"})
        with self.assertRaises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(request, timeout=10)
        self.assertEqual(caught.exception.code, 400)
        caught.exception.close()

    def test_decision_really_posts_a_card_to_the_webhook(self):
        _Hook.posts = []
        hook = HTTPServer(("127.0.0.1", 0), _Hook)
        thread = threading.Thread(target=hook.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(hook.shutdown)
        self.addCleanup(hook.server_close)
        os.environ[WEBHOOK_ENV] = f"http://127.0.0.1:{hook.server_port}/open-apis/bot/v2/hook/test"

        patcher = mock.patch.object(case_state, "STATE_PATH", self.dir / "case-state.json")
        patcher.start()
        self.addCleanup(patcher.stop)
        env = mock.patch.dict(os.environ, {"TRUE_MARGIN_STORE": str(SIMULATED_FILE)})
        env.start()
        self.addCleanup(env.stop)
        server = DemoServer(0, "", self.dir / "workspace.sqlite3",
                            investigation_only=True, demo_model=True)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(server.server_close)
        self.addCleanup(worker.join)
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_port}"

        payload = {"source": "sample", "question": "多播一小时，值不值？", "send": True,
                   "minutes_after": 180, "discount_after": 0.18, "packers": 1}
        request = urllib.request.Request(base + "/api/investigation/activity/decision",
                                         data=json.dumps(payload).encode(),
                                         headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=15) as response:
            data = json.loads(response.read())

        self.assertTrue(data["sent"])
        self.assertTrue(data["configured"])
        self.assertEqual(len(_Hook.posts), 1)
        card = _Hook.posts[0]["card"]
        self.assertEqual(card["header"]["title"]["content"][:4], "活动决策")
        self.assertIn("执行单", json.dumps(card, ensure_ascii=False))


if __name__ == "__main__":
    unittest.main()
