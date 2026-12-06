"""首页 5 句现场问法的规则侧回归：保证报告里的规则结果不是一次性的。

只跑本地规则与确定性计算，不联网；模型组由 scripts/evaluate_live_gain.py --live 产出。
"""

import json
import unittest
from pathlib import Path

from scripts.evaluate_live_gain import CASES, base_params, load_demo, params_from, verdict_of
from backend.activity_intent import answer, parse
from backend.activity_threshold import evaluate
from backend.olist_store import load_store

STORE = Path(__file__).resolve().parents[1] / "data" / "simulated-store.json"


class LiveGainRuleTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.store = load_demo()
        cls.base = base_params(cls.store)

    def case(self, case_id):
        return next(item for item in CASES if item["id"] == case_id)

    def test_window_question_is_asked_not_guessed(self):
        intent = parse(self.case("L1")["text"], self.base, self.store)
        self.assertEqual((intent.get("ask") or {}).get("field"), "window")
        self.assertFalse(intent.get("applied"))

    def test_shorter_session_is_not_read_by_rules(self):
        # 规则没有「缩短」概念；这条本来就该由模型补，报告里也照实写。
        intent = parse(self.case("L2")["text"], self.base, self.store)
        self.assertNotIn("minutes_after", intent.get("applied") or {})

    def test_take_back_discount_is_not_read_by_rules(self):
        intent = parse(self.case("L3")["text"], self.base, self.store)
        self.assertFalse(intent.get("applied"))

    def test_sku_and_packer_read_together(self):
        intent = parse(self.case("L4")["text"], self.base, self.store)
        self.assertEqual(intent["applied"].get("sku"), "HM-01")
        self.assertEqual(intent["applied"].get("packers"), 3)

    def test_stock_and_hours_read_together(self):
        intent = parse(self.case("L5")["text"], self.base, self.store)
        self.assertEqual(intent["applied"].get("inventory"), 30)
        self.assertEqual(intent["applied"].get("minutes_after"), 120)

    def test_taking_back_discount_reads_like_a_cut_not_a_raise(self):
        # 文案不能说「折扣从 15% 让到 15%」：收回让利要写成收回。
        intent = parse("时间别动，就把多让的三个点收回来", self.base, self.store)
        applied = dict(intent.get("applied") or {})
        applied["discount_after"] = self.base["discount_before"]
        params = params_from(self.base, applied)
        result = evaluate(params)
        lead = answer(result, params, {"focus": "discount", "applied": {}, "mentioned": []},
                      None, "USD")["lead"]
        self.assertIn("收回", lead)
        self.assertNotIn("让到 15%", lead)
        cards = answer(result, params, {"focus": "discount", "applied": {}, "mentioned": []},
                       None, "USD")["cards"]
        self.assertFalse([c for c in cards if "0.00" in str(c.get("value"))], cards)

    def test_window_answer_changes_capacity(self):
        intent = parse(self.case("L1")["text"] + "；取件前只有半小时打包，按这个算", self.base, self.store)
        params = params_from(self.base, intent["applied"])
        self.assertEqual(params.get("fulfil_minutes"), 30)
        self.assertIsNotNone(verdict_of(self.store, params).get("capacity"))


if __name__ == "__main__":
    unittest.main()
