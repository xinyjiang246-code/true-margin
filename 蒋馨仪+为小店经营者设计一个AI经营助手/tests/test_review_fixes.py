"""2026-12-06 提交前复核修复的回归测试。

覆盖四处口径/承诺修正：
1. 近 8 周周销窗口跟着数据截止日走，不再写死 2026-10-10；
2. 待办「涉及金额」按行金额分摊，多 SKU 订单不再重复计钱；
3. worst 开场白承诺与实现一致（按金额排序，不是按晚到天数）；
4. 数字回溯允许集合只认统计值，日期/时刻单独对照时间线，
   编造的「12%」不能再借日期里的「12」过关。
"""

import json
import unittest
from pathlib import Path

from backend.activity_threshold import evaluate, scenario, store_shape
from backend.clarify import OPENERS, PROPOSAL_LABELS
from backend.contracts import InputError
from backend.store_investigation import _untraceable
from backend.store_triage import triage


def _order(order_id, purchased, items, payment, delivered=None, estimated=None):
    return {"order_id": order_id, "purchased_at": purchased, "items": items,
            "payment_usd": payment, "delivered_at": delivered, "estimated_delivery_at": estimated,
            "carrier_handoff_at": purchased}


class WeeklyWindowTest(unittest.TestCase):
    def test_window_follows_history_end_not_hardcoded_date(self):
        store = {"history_start": "2025-01-01", "history_end": "2025-03-31",
                 "orders": [_order("A1", "2025-03-20", [{"sku_id": "X", "quantity": 8}], 100),
                            _order("A2", "2025-01-05", [{"sku_id": "X", "quantity": 40}], 400)]}
        shape = store_shape(store, "X")
        # 窗口 2025-02-04 至 03-31：只含 A1 的 8 件，周销 1.0；写死 2026-10-10 会算成 0。
        self.assertEqual(shape["weekly_units"], 1.0)

    def test_demo_store_window_unchanged(self):
        import json
        from pathlib import Path
        store = json.loads((Path(__file__).resolve().parents[1] / "data/simulated-store.json").read_text())
        shape = store_shape(store, "HM-02")
        self.assertGreater(shape["weekly_units"], 0)


class UnknownSkuTest(unittest.TestCase):
    def test_explicit_unknown_sku_raises(self):
        store = {"products": [{"sku_id": "X", "name": "x"}], "orders": []}
        with self.assertRaises(InputError):
            scenario(store, {"sku": "NOPE"})

    def test_default_fallback_still_works_for_imported_store(self):
        store = {"products": [{"sku_id": "X", "name": "x", "list_price_usd": 10, "unit_cost_usd": 4}],
                 "orders": []}
        self.assertEqual(scenario(store)["sku"], "X")


class TriageAmountShareTest(unittest.TestCase):
    def test_multi_sku_order_amount_is_split_not_duplicated(self):
        items = [{"sku_id": "A", "quantity": 1, "item_price_usd": "60.00"},
                 {"sku_id": "B", "quantity": 1, "item_price_usd": "20.00"}]
        store = {"history_start": "2026-06-01", "history_end": "2026-06-30", "currency": "USD",
                 "products": [{"sku_id": "A"}, {"sku_id": "B"}],
                 "orders": [_order("O1", "2026-06-10", items, 80,
                                   delivered="2026-06-20", estimated="2026-06-15")]}
        report = triage(store)
        amounts = {row["sku"]: row["amount"] for row in report["products"]}
        self.assertEqual(amounts["A"], 60.0)
        self.assertEqual(amounts["B"], 20.0)
        self.assertEqual(round(sum(amounts.values()), 2), 80.0)

    def test_quantity_fallback_when_no_line_price(self):
        items = [{"sku_id": "A", "quantity": 3}, {"sku_id": "B", "quantity": 1}]
        store = {"history_start": "2026-06-01", "history_end": "2026-06-30", "currency": "USD",
                 "products": [{"sku_id": "A"}, {"sku_id": "B"}],
                 "orders": [_order("O1", "2026-06-10", items, 40,
                                   delivered="2026-06-20", estimated="2026-06-15")]}
        amounts = {row["sku"]: row["amount"] for row in triage(store)["products"]}
        self.assertEqual(amounts["A"], 30.0)
        self.assertEqual(amounts["B"], 10.0)

    def test_single_sku_order_keeps_full_payment(self):
        store = {"history_start": "2026-06-01", "history_end": "2026-06-30", "currency": "USD",
                 "products": [{"sku_id": "A"}],
                 "orders": [_order("O1", "2026-06-10", [{"sku_id": "A", "quantity": 2}], 55,
                                   delivered="2026-06-20", estimated="2026-06-15")]}
        self.assertEqual(triage(store)["products"][0]["amount"], 55.0)


class WorstPromiseTest(unittest.TestCase):
    def test_opener_matches_amount_sorting(self):
        self.assertIn("金额", OPENERS["worst"])
        self.assertNotIn("晚了多少天", OPENERS["worst"])
        self.assertIn("金额", PROPOSAL_LABELS["worst"])


class DurationParseTest(unittest.TestCase):
    def setUp(self):
        import json
        from pathlib import Path

        from backend import activity_threshold as at
        self.store = json.loads((Path(__file__).resolve().parents[1] / "data/simulated-store.json").read_text())
        self.base = at.scenario(self.store)

    def test_colloquial_total_hours_read_as_total(self):
        from backend.activity_intent import parse
        intent = parse("把场子拉长到三个钟头，折扣再让两个点", self.base, self.store)
        self.assertEqual(intent["applied"]["minutes_after"], 180)
        self.assertIn("minutes_after", intent["touched"])

    def test_discount_only_default_marked_implicit(self):
        from backend.activity_intent import parse
        intent = parse("折扣再让两个点", self.base, self.store)
        self.assertEqual(intent["applied"]["minutes_after"], self.base["minutes_before"])
        self.assertIn("minutes_after", intent["implicit"])
        self.assertNotIn("minutes_after", intent["touched"])

    def test_implicit_default_does_not_override_model_reading(self):
        # 服务端合并口径：规则隐式兜底不参与覆盖，模型显式读出的时长保留。
        from backend.activity_intent import parse
        rule = parse("折扣再让两个点", self.base, self.store)
        by_model = {"applied": {"minutes_after": 180, "discount_after": 0.17}, "touched": ["minutes_after"]}
        rule_applied = {k: v for k, v in rule["applied"].items() if k not in rule["implicit"]}
        merged = {**by_model["applied"], **rule_applied}
        self.assertEqual(merged["minutes_after"], 180)


class ModelChoiceTest(unittest.TestCase):
    def test_deepseek_endpoint_offers_two_official_models(self):
        from backend.model_settings import choices
        self.assertEqual(choices("deepseek-chat", "https://api.deepseek.com/chat/completions"),
                         ["deepseek-chat", "deepseek-reasoner"])

    def test_configured_model_always_in_list(self):
        from backend.model_settings import choices
        self.assertEqual(choices("my-model", "https://api.deepseek.com/chat/completions")[0], "my-model")

    def test_explicit_list_via_env(self):
        import os

        from backend import model_settings as ms
        old = os.environ.get("TRUE_MARGIN_MODELS")
        os.environ["TRUE_MARGIN_MODELS"] = "m-a, m-b"
        try:
            self.assertEqual(ms.choices("m-a", "https://other.example/v1"), ["m-a", "m-b"])
        finally:
            if old is None:
                os.environ.pop("TRUE_MARGIN_MODELS", None)
            else:
                os.environ["TRUE_MARGIN_MODELS"] = old

    def test_resolve_swaps_validates_and_defaults(self):
        from backend import model_settings as ms
        config = ("https://api.deepseek.com/chat/completions", "deepseek-chat", "k")
        swapped, name = ms.resolve(config, "deepseek-reasoner")
        self.assertEqual(swapped, (config[0], "deepseek-reasoner", config[2]))
        self.assertEqual(name, "deepseek-reasoner")
        with self.assertRaises(InputError):
            ms.resolve(config, "gpt-4o")
        self.assertEqual(ms.resolve(None, "deepseek-chat"), (None, None))
        self.assertEqual(ms.resolve(config, "")[1], "deepseek-chat")


class ModelVerifyTest(unittest.TestCase):
    """推理型模型不直接读口语，只复核抽取模型的草稿：草稿读对就留、读错才改。"""

    STORE = {"products": [{"sku_id": "HM-02", "name": "大号收纳盒"}]}
    BASE = {"sku": "HM-02", "minutes_before": 120, "minutes_after": 180,
            "discount_before": 0.15, "discount_after": 0.18, "packers": 1}

    def _run(self, draft, checked):
        from backend.activity_intent import parse_with_model

        def planner(_messages):
            return draft

        def verifier(_messages):
            if isinstance(checked, Exception):
                raise checked
            return checked

        return parse_with_model(planner, "折扣再让两个点", self.BASE, self.STORE, verifier)

    def test_verifier_keeps_correct_draft(self):
        draft = {"minutes_after": 180, "discount_after": 0.17, "packers": None,
                 "sku": "HM-02", "asked": ["discount"], "note": "折扣再让两个点"}
        out = self._run(draft, dict(draft))
        self.assertEqual(out["applied"]["discount_after"], 0.17)
        self.assertEqual(out["mode"], "model")

    def test_verifier_corrects_wrong_draft(self):
        draft = {"minutes_after": 180, "discount_after": 0.20, "packers": None,
                 "sku": "HM-02", "asked": ["discount"], "note": "折扣再让两个点"}
        out = self._run(draft, {"minutes_after": 180, "discount_after": 0.17, "packers": None,
                                "sku": "HM-02", "asked": ["discount"], "note": "折扣再让两个点"})
        self.assertEqual(out["applied"]["discount_after"], 0.17)

    def test_verifier_failure_falls_back_to_draft(self):
        draft = {"minutes_after": 180, "discount_after": 0.17, "packers": None,
                 "sku": "HM-02", "asked": ["discount"], "note": "折扣再让两个点"}
        out = self._run(draft, RuntimeError("reasoner 超时"))
        self.assertEqual(out["applied"]["discount_after"], 0.17)
        self.assertEqual(out["mode"], "model")

    def test_verifier_garbage_is_ignored(self):
        draft = {"minutes_after": 180, "discount_after": 0.17, "packers": None,
                 "sku": "HM-02", "asked": ["discount"], "note": "折扣再让两个点"}
        out = self._run(draft, {"discount_after": 9.9, "sku": "NOT-A-SKU"})
        # 复核给出的折扣超范围、商品不在目录里，两个字段都退回草稿，不会带进计算。
        self.assertEqual(out["applied"], {"minutes_after": 180, "discount_after": 0.17, "sku": "HM-02"})


class HoldingCostScopeTest(unittest.TestCase):
    """清货价值单独展示，默认不进保本门槛：门槛只回答这场活动自己的现金账。"""

    def _base(self):
        import json
        from pathlib import Path
        from backend import plugins
        from backend.activity_threshold import scenario
        root = Path(__file__).resolve().parents[1]
        store = json.loads((root / "data/simulated-store.json").read_text(encoding="utf-8"))
        bundle = plugins.load()
        overrides = plugins.activity_overrides(plugins.profile(bundle, plugins.active_id()))
        return scenario(store, dict(sku="HM-02", **overrides))

    def test_release_value_is_shown_but_not_in_threshold(self):
        from backend.activity_threshold import evaluate
        base = self._base()
        off = evaluate(dict(base, holding_cost_per_unit_month=0.0, holding_months=3.0))
        on = evaluate(dict(base, holding_cost_per_unit_month=0.35, holding_months=1.0))
        # 默认口径下，持有成本不进分母：门槛一模一样。
        self.assertEqual(on["break_even_total"], off["break_even_total"])
        self.assertEqual(on["blockers"], off["blockers"])
        self.assertFalse(on["holding_in_threshold"])
        # 但清货价值要单独给出来，件数 × 每件提前省下的钱。
        self.assertGreater(on["release_value"], 0)
        self.assertEqual(on["release_value"],
                         round(on["release_units"] * on["holding_value_per_unit"], 2))
        self.assertEqual(off["release_value"], 0)

    def test_switch_moves_threshold_only_when_opened(self):
        from backend.activity_threshold import evaluate
        base = self._base()
        params = dict(base, holding_cost_per_unit_month=0.35, holding_months=3.0)
        closed = evaluate(params)
        opened = evaluate(dict(params, holding_in_threshold=True))
        self.assertLess(opened["break_even_total"], closed["break_even_total"])
        self.assertLess(opened["threshold_per_hour"], closed["threshold_per_hour"])


class NumberBacktrackTest(unittest.TestCase):
    PAYLOADS = [{"orders": 21, "comparable": 20, "late": 2, "late_rate": 0.10,
                 "monthly": [{"month": "2018-06", "orders": 10},
                             {"month": "2018-07", "orders": 7},
                             {"month": "2018-08", "orders": 4}]},
                {"store_late_rate": 0.027, "window": ["2018-06-01", "2018-08-31"]},
                [{"ref": "E1", "order_id": "abc123def", "order_date": "2018-07-12",
                  "delivered_at": "2018-07-30 15:30:00", "days_late": 28,
                  "order_value": 24.0}]]

    def test_fabricated_percent_cannot_borrow_from_date(self):
        # 「12」只出现在日期 2018-07-12 里，统计值里没有 12：必须被拒。
        self.assertEqual(_untraceable("晚到率高达 12%。", self.PAYLOADS), ["12%"])

    def test_real_stats_still_pass(self):
        self.assertEqual(_untraceable("21 笔订单，20 笔可比较，晚到率 10%，同期全店 2.7%。", self.PAYLOADS), [])

    def test_dates_from_timeline_pass(self):
        text = "E1 下单于 2018-07-12，2018-07-30 15:30 送达，晚 28 天。"
        self.assertEqual(_untraceable(text, self.PAYLOADS), [])

    def test_fabricated_date_is_rejected(self):
        self.assertEqual(_untraceable("送达于 2018-07-25。", self.PAYLOADS), ["2018-07-25"])

    def test_chinese_month_with_space_passes(self):
        self.assertEqual(_untraceable("分月是 06 月 10 笔、07 月 7 笔、08 月 4 笔。", self.PAYLOADS), [])

    def test_chinese_month_not_in_evidence_rejected(self):
        self.assertEqual(_untraceable("9 月还有 4 笔。", self.PAYLOADS), ["9 月"])

    def test_month_day_without_year_passes(self):
        self.assertEqual(_untraceable("演示记录，07-30 15:30，与历史交接相差 13 分钟。",
                                      [{"minutes_from_historical_handoff": 13}] + self.PAYLOADS), [])

    def test_sku_code_digits_are_not_stats(self):
        self.assertEqual(_untraceable("HM-02 共有 21 笔订单，晚到 2 笔。", self.PAYLOADS), [])

    def test_spaced_chinese_full_date_passes(self):
        payloads = self.PAYLOADS + [{"delivered_at": "2027-01-01"}]
        self.assertEqual(_untraceable("E19 于 2027 年 1 月 1 日送达。", payloads), [])

    def test_amount_string_counts_as_stat(self):
        self.assertEqual(_untraceable("这单实付 24.00 美元。", self.PAYLOADS), [])


class ReviewCounterexampleTest(unittest.TestCase):
    """评审当场能复现的三组反例，锁住「同一页的数字不能推翻自己的结论」。

    1. 播 4 小时、折扣 18%、3 人打包：保本 143 单 > 按历史折算 126 单，不能给可以延；
    2. 只有未来计划变长：历史时速始终 31.5，计划场折算单独记；
    3. 从 2 小时缩到 1 小时：走缩场分支，不能读成「这就是原方案」。
    """

    @classmethod
    def setUpClass(cls):
        root = Path(__file__).resolve().parents[1]
        cls.store = json.loads((root / "data" / "simulated-store.json").read_text(encoding="utf-8"))

    def ev(self, controls):
        return evaluate(scenario(self.store, dict(controls, sku="HM-02")))

    def test_four_hours_deeper_discount_is_not_called_extendable(self):
        result = self.ev({"minutes_after": 240, "discount_after": 0.18, "packers": 3})
        self.assertEqual(result["recommendation"], "no_go")
        self.assertIn("经济门槛", result["blockers"])
        # 卖满历史也到不了保本：门槛 143，计划 126。
        self.assertGreater(result["break_even_total"], result["planned_orders"])

    def test_history_rate_is_not_rewritten_by_a_future_plan(self):
        short = self.ev({"minutes_after": 180, "discount_after": 0.18, "packers": 1})
        long = self.ev({"minutes_after": 240, "discount_after": 0.18, "packers": 1})
        self.assertEqual(short["reference_per_hour"], 31.5)
        self.assertEqual(long["reference_per_hour"], 31.5)
        self.assertAlmostEqual(short["planned_orders"], 94.5, places=1)
        self.assertAlmostEqual(long["planned_orders"], 126.0, places=1)

    def test_shrink_is_not_read_as_unchanged(self):
        result = self.ev({"minutes_after": 60, "discount_after": 0.15, "packers": 1})
        self.assertEqual(result["mode"], "shrink")
        self.assertEqual(result["recommendation"], "shrink")
        self.assertIn("只核产能", result["reasons"][0])
        # 1 小时窗口只接得住 12 单，按历史折算要 31.5 单，缩场也不能说没问题。
        self.assertFalse(result["capacity_ok"])

    def test_break_even_total_is_reference_plus_marginal_only(self):
        # 追加门槛只覆盖追加时段；把计划场折算值再加一遍会双重计数。
        for controls in ({"minutes_after": 240, "discount_after": 0.18, "packers": 3},
                         {"minutes_after": 180, "discount_after": 0.18, "packers": 1},
                         {"minutes_after": 240, "discount_after": 0.15, "packers": 3}):
            result = self.ev(controls)
            self.assertEqual(result["break_even_total"],
                             int(result["reference_orders"]) + result["break_even_extra"])

    def test_a_session_that_pays_back_can_still_be_extended(self):
        # 保本 ≤ 按历史折算 ≤ 窗口：三条同时成立才配说可以延。
        result = self.ev({"minutes_after": 240, "discount_after": 0.15, "packers": 3})
        self.assertEqual(result["recommendation"], "go")
        self.assertTrue(result["feasible"])
        self.assertLessEqual(result["break_even_total"], result["planned_orders"])
        self.assertLessEqual(result["planned_orders"], result["capacity"])

    def test_taking_back_a_discount_goes_down_not_up(self):
        from backend.activity_intent import parse

        params = scenario(self.store, {"sku": "HM-02"})
        # 计划是 3 小时 / 18%；收回两三个点就该落在 15%～16%，不能加成 20%～21%。
        to_percent = parse("把折扣收回到 12%", params, self.store)
        self.assertAlmostEqual(to_percent["applied"]["discount_after"], 0.12, places=4)
        fewer = parse("少让两个点", params, self.store)
        self.assertAlmostEqual(fewer["applied"]["discount_after"], 0.16, places=4)
        # 只说收回、不给数：回到上一场的 15%，而且时长仍按现在这版 3 小时算。
        back = parse("只收回优惠", params, self.store)
        self.assertAlmostEqual(back["applied"]["discount_after"], 0.15, places=4)
        self.assertNotIn("minutes_after", back["applied"])


class TakeBackWordingTest(unittest.TestCase):
    """收回折扣不只是算对数，说出来的参照系也得是「计划的 18%」。

    只按上一场 15% 讲，会把「少让两个点」说成「从 15% 让到 16%」，读起来方向反了。
    """

    @classmethod
    def setUpClass(cls):
        root = Path(__file__).resolve().parents[1]
        cls.store = json.loads((root / "data" / "simulated-store.json").read_text(encoding="utf-8"))
        cls.base = scenario(cls.store, {"sku": "HM-02"})

    def answer(self, question):
        from backend import activity_intent as intent
        from backend.server import evaluate_activity

        parsed = intent.parse(question, self.base, self.store)
        params = {**self.base, **parsed["applied"]}
        return intent.answer(evaluate_activity(params), params, parsed)

    def test_plan_discount_is_carried_into_the_intent(self):
        from backend.activity_intent import parse

        parsed = parse("少让两个点", self.base, self.store)
        self.assertAlmostEqual(parsed["plan_discount"], 0.18, places=4)
        self.assertTrue(parsed["discount_back"])

    def test_less_discount_is_told_against_the_plan(self):
        answer = self.answer("少让两个点")
        # 相对计划 18% 是收回两个点……相对上一场 15% 仍是多让 1 个点，两句都得在。
        self.assertIn("18%", answer["lead"])
        self.assertIn("收回", answer["lead"])
        self.assertIn("上一场", answer["lead"])
        self.assertIn("18%", answer["cards"][0]["note"])

    def test_take_back_below_last_session_is_not_called_a_tie(self):
        answer = self.answer("把折扣收回到 12%")
        self.assertEqual(answer["cards"][0]["value"], "12%")
        self.assertNotIn("持平", answer["cards"][0]["note"])
        # 比上一场紧，每单净贡献应该更高，不能写成「没有少赚」了事。
        self.assertIn("多", answer["cards"][2]["note"])

    def test_capacity_answer_also_says_how_far_break_even_is(self):
        answer = self.answer("打包能接多少单")
        self.assertIn("差", answer["lead"])
        # 手不够是发不出去，保本是卖不够：两个缺口要分开说。
        self.assertIn("保本", answer["lead"])


if __name__ == "__main__":
    unittest.main()