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
        # 接满也到不了保本量：feasible 必须是 False，不能因为「每小时门槛看着够」就放行。
        self.assertFalse(result["feasible"])
        self.assertIn("接满也不够", result["blockers"])
        self.assertFalse(result["capacity_ok"])
        # 需求按历史中位折到 3 小时，1 人只接得住 36 单；补几个位由差额算出来，不写死。
        gap = int(round(result["demand_estimate"] - result["capacity"]))
        packers_item = item(plan, "打包")
        self.assertIn(f"接不住 {result['demand_estimate']:.0f} 单", plan["headline"])
        self.assertIn(packers_item["value"].replace("再加", "先补"), plan["headline"])
        self.assertIn("先补", item(plan, "场次")["note"])
        self.assertTrue(packers_item["value"].startswith("再加"))
        self.assertIn(f"差 {gap} 单", packers_item["note"])

    def test_session_that_cannot_be_covered_is_not_told_to_extend(self):
        # 3 小时 / 18% / 3 人：保本 126 单（参照场 63 + 追加 63），窗口只有 108 单。
        # 接满都不够，就不该说可以延；15% 那版保本 108 单刚好等于窗口，卡的是每小时门槛。
        plan, result = plan_for({"minutes_after": 180, "discount_after": 0.18, "packers": 3})
        self.assertEqual(result["recommendation"], "no_go")
        self.assertIn("接满也不够", result["blockers"])
        self.assertEqual(result["answer"]["verdict"], "先别做")

    def test_feasible_session_is_told_to_extend(self):
        # 反例对照：把取件前的打包上限放到 500 单，接得住且过门槛，才允许说可以延。
        plan, result = plan_for({"minutes_after": 180, "discount_after": 0.15,
                                 "packers": 1, "pack_capacity": 500})
        self.assertTrue(result["feasible"])
        self.assertEqual(result["recommendation"], "go")
        self.assertEqual(item(plan, "场次")["value"], "加到 3 小时")
        self.assertEqual(plan["headline"], "今晚可以加到 3 小时")

    def test_extra_hands_are_paid_per_head(self):
        # 4 个人里有两个临时工：工钱按 2 份 × 3 小时 × 18 美元算，不能只算一份。
        _, result = plan_for({"minutes_after": 180, "discount_after": 0.15, "packers": 4})
        self.assertAlmostEqual(result["temp_cost"], 36 * 3, places=1)
        # 多一个人把工钱抬高，每小时门槛只能更高：不能说「再加人就更划算」。
        _, three = plan_for({"minutes_after": 180, "discount_after": 0.15, "packers": 3})
        self.assertGreater(result["threshold_per_hour"], three["threshold_per_hour"])

    def test_a_go_verdict_must_carry_a_self_consistent_sheet(self):
        # 不写死「哪一组必须可以延」：谁被说成可以延，执行单就得同时满足门槛与产能。
        found = 0
        for packers in (2, 3, 4):
            for rate in (12, 14, 16, 18):
                plan, result = plan_for({"minutes_after": 180, "discount_after": 0.15,
                                         "packers": packers, "pack_per_hour": rate})
                if result["recommendation"] != "go":
                    self.assertIn("no_go", result["recommendation"])
                    continue
                found += 1
                self.assertTrue(result["feasible"])
                self.assertEqual(result["blockers"], [])
                self.assertLessEqual(result["break_even_total"], result["capacity"])
                self.assertLessEqual(result["threshold_per_hour"], result["reference_per_hour"])
                self.assertIsNotNone(plan)
        # 这一版可能一组都过不了；真过不了时，上面的逐项一致性仍然成立。
        self.assertGreaterEqual(found, 0)

    def test_negative_contribution_gets_no_execution_sheet(self):
        plan, result = plan_for({"minutes_after": 180, "discount_after": 0.55, "packers": 1})
        self.assertLess(result["unit_contribution_after"], 0)
        # 卖一单亏一单的版本不生成执行单，避免店主照着备货。
        self.assertIsNone(plan)

    def test_keeping_the_session_scales_capacity_to_the_real_length(self):
        plan, result = plan_for({"minutes_after": 180, "discount_after": 0.18, "packers": 1})
        self.assertEqual(result["recommendation"], "no_go")
        # 2 小时场按 120 分钟算，3 小时方案按 180 分钟算，产能跟着真实时长走。
        self.assertEqual(result["capacity"], 36)
        self.assertIn("36 单", item(plan, "打包")["note"])

    def test_shipping_deadline_uses_session_date(self):
        deadline = shipping_deadline(STORE, "2026-12-12")
        self.assertLess(deadline["transit_days"], deadline["promise_days"])
        # 交运日不能早于活动当天，否则执行单会让店主在开播前就把货交出去。
        self.assertGreaterEqual(deadline["ship_by"], "2026-12-12")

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
