import json
import unittest
from pathlib import Path

from backend.action_plan import build, shipping_deadline
from backend.activity_intent import answer, apply as apply_intent, parse
from backend.activity_threshold import evaluate, scenario

STORE = json.loads((Path(__file__).resolve().parents[1] / "data" / "simulated-store.json")
                   .read_text(encoding="utf-8"))


def plan_for(controls, question="加时值不值"):
    base = scenario(STORE, dict(controls, sku="HM-02"))
    intent = parse(question, base, STORE)
    params = apply_intent(base, intent)
    result = evaluate(params)
    result["answer"] = answer(result, params, intent, None, "USD")
    return build(result, params, STORE, STORE["history_end"]), result


def item(plan, label):
    return next((row for row in plan["items"] if row["label"] == label), None)


class ActionPlanTest(unittest.TestCase):
    def test_capacity_shortfall_names_the_packers_to_add(self):
        plan, result = plan_for({"minutes_after": 180, "discount_after": 0.15, "packers": 1})
        self.assertTrue(result["feasible"])
        self.assertFalse(result["capacity_ok"])
        self.assertIn("先补 4 个打包位", plan["headline"])
        self.assertIn("先补 4 个位", item(plan, "场次")["note"])
        # 今晚这版 1 个人够；要加时还差 4 个位，两条口径同时说清
        packers_item = item(plan, "打包")
        self.assertEqual(packers_item["value"], "1 个人够")
        self.assertIn("还差 4 个位", packers_item["note"])

    def test_feasible_session_is_told_to_extend(self):
        plan, result = plan_for({"minutes_after": 180, "discount_after": 0.15, "packers": 3})
        self.assertEqual(result["recommendation"], "go")
        self.assertEqual(item(plan, "场次")["value"], "加到 3 小时")
        self.assertEqual(plan["headline"], "今晚可以加到 3 小时")

    def test_negative_contribution_sends_discount_back(self):
        plan, result = plan_for({"minutes_after": 180, "discount_after": 0.55, "packers": 1})
        self.assertLess(result["unit_contribution_after"], 0)
        self.assertEqual(item(plan, "折扣")["value"], "回到 15%")

    def test_keeping_the_session_scales_capacity_to_the_real_length(self):
        plan, result = plan_for({"minutes_after": 180, "discount_after": 0.18, "packers": 1})
        self.assertEqual(result["recommendation"], "no_go")
        # 不加时，产能和售后按原场 2 小时算，不能拿 3 小时那版吓人
        self.assertIn("24 单", item(plan, "打包")["note"])

    def test_shipping_deadline_uses_store_history(self):
        deadline = shipping_deadline(STORE, STORE["history_end"])
        self.assertLess(deadline["transit_days"], deadline["promise_days"])
        self.assertGreater(deadline["ship_by"], STORE["history_end"][:10])

    def test_deadline_is_omitted_when_history_is_incomplete(self):
        store = {"orders": [{"purchased_at": "2026-01-01 10:00"}], "history_end": "2026-01-02"}
        self.assertIsNone(shipping_deadline(store, store["history_end"]))

    def test_no_change_sessions_have_no_plan(self):
        base = scenario(STORE, {"sku": "HM-02", "minutes_after": 120, "discount_after": 0.15})
        intent = parse("就这么播", base, STORE)
        params = apply_intent(base, intent)
        result = evaluate(params)
        self.assertEqual(result["recommendation"], "no_change")
        self.assertIsNone(build(result, params, STORE, STORE["history_end"]))


if __name__ == "__main__":
    unittest.main()
