"""换商品/换库存必须真的重算：改了问法，下面的数要跟着变。

起因：问「小号收纳盒」时，params["sku"] 换成了 HM-01，但价格、成本、库存、参照场
这些底数还是默认款（大号）的，三个数字和给大号算的一字不差。店主看到的
就是「问法改了，结论不动」。

覆盖：
1. 问句点名商品 → 名称、库存、门槛按那款算；
2. 同一句话换三款 → 三个结论不全相同（不能是复制粘贴）；
3. 口述库存（压了 0 / 900 件）按店主说的算，并在「听懂」里标明来源；
4. 口述 0 件 → 直接给「没货可卖」，不硬算折扣和加时。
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
from backend.activity_intent import parse
from backend.activity_threshold import scenario
from backend.olist_store import SIMULATED_FILE, load_store
from backend.server import DemoServer

ASK = "压了{n}件，多播一小时、折扣再让三个点，值不值？"


class ActivitySkuSwitch(unittest.TestCase):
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

    def ask(self, question):
        payload = {"source": "sample", "question": question,
                   "minutes_after": 180, "discount_after": 0.18, "packers": 1, "sku": "",
                   "manual": [], "answers": [], "consent": False}
        request = urllib.request.Request(self.base + "/api/investigation/activity",
                                         data=json.dumps(payload).encode(),
                                         headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=10) as response:
            return json.loads(response.read())

    def test_named_sku_uses_its_own_numbers(self):
        small = self.ask("小号收纳盒" + ASK.format(n=420))
        big = self.ask("大号收纳盒" + ASK.format(n=420))
        self.assertEqual(small["sku"], "HM-01")
        self.assertEqual(big["sku"], "HM-02")
        self.assertEqual(small["params"]["name"], "折叠收纳盒·小号")
        self.assertEqual(big["params"]["name"], "折叠收纳盒·大号")
        # 两款价、成本不同，保本门槛不该一样。
        self.assertNotEqual(small["answer"]["cards"][0]["value"], big["answer"]["cards"][0]["value"])
        self.assertNotEqual(small["threshold_per_hour"], big["threshold_per_hour"])

    def test_three_skus_not_all_same(self):
        verdicts = {self.ask(name + ASK.format(n=420))["answer"]["verdict"]
                    for name in ("小号收纳盒", "大号收纳盒", "抽屉分隔板")}
        self.assertGreater(len(verdicts), 1)

    def test_stated_stock_overrides_and_is_labeled(self):
        data = self.ask("大号收纳盒" + ASK.format(n=900))
        self.assertEqual(data["stock"]["on_hand"], 900)
        labels = [item for item in data["understood"] if item["key"] == "库存"]
        self.assertTrue(labels)
        self.assertIn("你说的", labels[0]["value"])

    def test_zero_stock_says_no_goods(self):
        data = self.ask("大号收纳盒" + ASK.format(n=0))
        self.assertEqual(data["answer"]["verdict"], "没货可卖")
        self.assertEqual(data["answer"]["cards"], [])
        self.assertIn("库存是 0", data["answer"]["lead"])

    def test_parse_takes_sku_and_stock(self):
        with mock.patch.dict(os.environ, {"TRUE_MARGIN_STORE": str(SIMULATED_FILE)}):
            store = load_store()
        base = scenario(store, {"sku": "HM-02"})
        intent = parse("小号收纳盒压了 120 件，多播一小时值不值？", base, store)
        self.assertEqual(intent["applied"]["sku"], "HM-01")
        self.assertEqual(intent["applied"]["inventory"], 120)


if __name__ == "__main__":
    unittest.main()
