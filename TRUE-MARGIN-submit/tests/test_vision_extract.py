"""凭证图片识别回归：视觉模型只抄原文，配置缺失要说清楚，不许假装读出来了。

1. 没配视觉模型时明确报错，提示可以继续粘贴；
2. 模型返回带代码块围栏的 JSON 也能解析，原文按「单号 / 承运商 / 时间 事件」回填；
3. 看不清的字段留空，不编造单号；
4. 空文件、超大文件、非 JSON 回复都拒绝，不用半截结果。
"""

import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from backend import vision_extract
from backend.contracts import InputError

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64


class VisionExtractTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.patch = mock.patch.object(vision_extract, "FILE", Path(self.tmp.name) / "env")
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        for key in vision_extract.KEYS:
            os.environ.pop(key, None)
        self.tmp.cleanup()

    def test_missing_config_is_explicit(self):
        with mock.patch.object(vision_extract, "config", return_value=None):
            with self.assertRaises(InputError) as caught:
                vision_extract.extract(PNG, "trace.png")
        self.assertIn("粘贴", str(caught.exception))

    def test_parses_fenced_json(self):
        reply = {"order_id": "SIM000078", "carrier": "USPS",
                 "events": [{"time": "2026-07-26 09:12", "text": "承运商已揽收"}]}
        fenced = "```json\n" + json.dumps(reply, ensure_ascii=False) + "\n```"
        parsed = vision_extract._parse(fenced)
        self.assertEqual(parsed["order_id"], "SIM000078")
        with mock.patch.object(vision_extract, "config", return_value=("https://x.test/v1", "m", "k")), \
                mock.patch.object(vision_extract, "_ask", return_value=parsed):
            found = vision_extract.extract(PNG, "trace.png")
        self.assertEqual(found["order_id"], "SIM000078")
        self.assertEqual(found["carrier"], "USPS")
        self.assertIn("订单号：SIM000078", found["raw_text"])
        self.assertIn("2026-07-26 09:12 承运商已揽收", found["raw_text"])

    def test_non_json_reply_rejected(self):
        with self.assertRaises(InputError):
            vision_extract._parse("我看不清这张图")

    def test_blank_fields_not_invented(self):
        reply = {"order_id": "", "carrier": "", "events": [{"time": "", "text": "等待揽收"}]}
        with mock.patch.object(vision_extract, "config", return_value=("https://x.test/v1", "m", "k")), \
                mock.patch.object(vision_extract, "_ask", return_value=reply):
            found = vision_extract.extract(PNG, "trace.png")
        self.assertEqual(found["order_id"], "")
        self.assertEqual(found["raw_text"], "等待揽收")

    def test_ask_sends_image_and_reads_reply(self):
        captured = {}

        class FakeResponse:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def read(self, _limit):
                body = {"choices": [{"message": {"content": json.dumps(
                    {"order_id": "SIM000078", "events": [{"time": "2026-07-26 09:12", "text": "已揽收"}]})}}]}
                return json.dumps(body).encode()

        def fake_urlopen(request, timeout=0):
            captured["payload"] = json.loads(request.data)
            captured["auth"] = request.headers.get("Authorization")
            return FakeResponse()

        with mock.patch.object(vision_extract, "urlopen", fake_urlopen):
            found = vision_extract._ask(PNG, ("https://x.test/v1", "vision-1", "k" * 12))
        content = captured["payload"]["messages"][0]["content"]
        self.assertTrue(content[1]["image_url"]["url"].startswith("data:image/png;base64,"))
        self.assertEqual(captured["auth"], "Bearer " + "k" * 12)
        self.assertEqual(found["order_id"], "SIM000078")

    def test_empty_payload_rejected(self):
        with self.assertRaises(InputError):
            vision_extract.extract(b"", "trace.png")

    def test_oversize_rejected(self):
        with mock.patch.object(vision_extract, "config", return_value=("https://x.test/v1", "m", "k")):
            with self.assertRaises(InputError) as caught:
                vision_extract.extract(b"0" * (vision_extract.MAX_BYTES + 1), "big.png")
        self.assertIn("太大", str(caught.exception))

    def test_empty_image_result_rejected(self):
        with mock.patch.object(vision_extract, "config", return_value=("https://x.test/v1", "m", "k")), \
                mock.patch.object(vision_extract, "_ask", return_value={"order_id": "", "events": []}):
            with self.assertRaises(InputError):
                vision_extract.extract(PNG, "blank.png")

    def test_save_requires_model_name(self):
        with self.assertRaises(InputError):
            vision_extract.save("", "", "")

    def test_save_rejects_http(self):
        with self.assertRaises(InputError):
            vision_extract.save("http://x.test/v1", "m", "k")

    def test_save_then_state(self):
        vision_extract.save("https://x.test/v1", "m", "k" * 12)
        state = vision_extract.state()
        self.assertTrue(state["configured"])
        self.assertEqual(state["model"], "m")
        self.assertEqual(oct(vision_extract.FILE.stat().st_mode)[-3:], "600")


if __name__ == "__main__":
    unittest.main()
