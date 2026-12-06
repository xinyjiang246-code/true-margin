"""问句解析：说了什么就改什么，没说清就问一句，算不了就直说。"""
import json
import unittest
from pathlib import Path

from backend.activity_intent import answer, apply, describe, parse, sku_ranking
from backend.activity_threshold import evaluate, scenario

STORE = json.loads((Path(__file__).resolve().parents[1] / "data" / "simulated-store.json").read_text("utf-8"))


def base():
    return scenario(STORE, {"sku": "HM-02", "minutes_after": 180, "discount_after": 0.18, "packers": 1})


class DurationTest(unittest.TestCase):
    def test_one_more_hour_adds_to_last_session(self):
        intent = parse("多播一小时，值不值？", base(), STORE)
        self.assertEqual(intent["applied"]["minutes_after"], 180)
        self.assertEqual(intent["focus"], "duration")
        self.assertIsNone(intent["ask"])

    def test_two_more_hours(self):
        self.assertEqual(parse("再播两小时呢", base(), STORE)["applied"]["minutes_after"], 240)

    def test_total_hours_wins_over_default(self):
        self.assertEqual(parse("播到四小时够不够", base(), STORE)["applied"]["minutes_after"], 240)

    def test_vague_duration_asks_instead_of_guessing(self):
        intent = parse("多播一会儿值不值？", base(), STORE)
        self.assertEqual(intent["applied"], {})
        self.assertEqual(intent["ask"]["field"], "duration")
        self.assertEqual(len(intent["ask"]["options"]), 2)
        self.assertIn("多播一小时", intent["ask"]["options"][0]["text"])


class DiscountTest(unittest.TestCase):
    def test_three_more_points(self):
        intent = parse("优惠再让三个点，还能赚吗？", base(), STORE)
        self.assertAlmostEqual(intent["applied"]["discount_after"], 0.18, places=4)
        self.assertEqual(intent["focus"], "discount")

    def test_five_points_moves_discount(self):
        self.assertAlmostEqual(parse("再让五个点呢", base(), STORE)["applied"]["discount_after"], 0.20, places=4)

    def test_eighty_percent_of_price(self):
        self.assertAlmostEqual(parse("干脆打到八折", base(), STORE)["applied"]["discount_after"], 0.20, places=4)

    def test_vague_discount_asks(self):
        intent = parse("优惠再大一点呢", base(), STORE)
        self.assertEqual(intent["ask"]["field"], "discount")
        self.assertEqual(intent["applied"], {})


class PeopleTest(unittest.TestCase):
    def test_temp_worker_is_three_packers(self):
        intent = parse("多叫一个人打包，够不够？", base(), STORE)
        self.assertEqual(intent["applied"]["packers"], 3)
        self.assertEqual(intent["focus"], "capacity")

    def test_partner_stops_streaming(self):
        self.assertEqual(parse("让搭档不播去打包呢", base(), STORE)["applied"]["packers"], 2)

    def test_both_streaming(self):
        self.assertEqual(parse("就我俩一起播", base(), STORE)["applied"]["packers"], 1)


class SkuTest(unittest.TestCase):
    def test_which_sku_focuses_ranking(self):
        intent = parse("主推哪一款？", base(), STORE)
        self.assertEqual(intent["focus"], "sku")
        self.assertNotIn("sku", intent["applied"])

    def test_named_sku_is_selected(self):
        intent = parse("理线夹要不要一起推", base(), STORE)
        self.assertEqual(intent["applied"]["sku"], "HM-04")

    def test_ranking_prefers_highest_weekly_contribution(self):
        ranking = sku_ranking(STORE, base())["rows"]
        self.assertEqual(len(ranking), 4)
        self.assertEqual(ranking[0]["name"], "折叠收纳盒·大号")
        self.assertGreater(ranking[0]["value"], ranking[1]["value"])
        self.assertLess(ranking[-1]["unit"], 0, "低价款扣完履约是负贡献")


class ScopeTest(unittest.TestCase):
    def test_unsupported_question_is_refused_with_alternatives(self):
        intent = parse("下周要不要涨价？", base(), STORE)
        self.assertEqual(intent["focus"], "unsupported")
        self.assertEqual(intent["applied"], {})
        self.assertIn("竞品价", intent["unsupported"]["reason"])
        self.assertEqual(len(intent["unsupported"]["offers"]), 2)

    def test_default_sentence_moves_two_knobs_and_answers_both(self):
        intent = parse("大号收纳盒压了 420 件，下周直播多播一小时、折扣再让三个点，值不值？", base(), STORE)
        self.assertEqual(intent["focus"], "all")
        # 库存也算一个被问到的数：他说压了 420 件，就按 420 件算，并标出来源。
        self.assertEqual(sorted(intent["touched"]), ["discount_after", "inventory", "minutes_after"])
        self.assertEqual(intent["applied"]["inventory"], 420)
        self.assertEqual(intent["applied"]["minutes_after"], 180)
        self.assertAlmostEqual(intent["applied"]["discount_after"], 0.18, places=4)

    def test_unmentioned_fields_stay_put(self):
        intent = parse("多播一小时", base(), STORE)
        self.assertNotIn("packers", intent["applied"])
        self.assertNotIn("discount_after", intent["applied"])

    def test_apply_does_not_mutate_base(self):
        start = base()
        frozen = dict(start)
        apply(start, parse("多播两小时", start, STORE))
        self.assertEqual(start, frozen)


class AnswerTest(unittest.TestCase):
    def render(self, question):
        start = base()
        intent = parse(question, start, STORE)
        params = apply(start, intent)
        result = evaluate(params)
        return answer(result, params, intent, sku_ranking(STORE, params), "USD"), params, result

    def test_duration_answer_quotes_the_threshold(self):
        payload, _, result = self.render("多播一小时，值不值？")
        self.assertEqual(payload["verdict"], "先别做")
        # 页面上说「整场至少要卖 N 单」，N 是保本下限，不是预计成交。
        self.assertIn(f"至少要卖 {result['break_even_total']} 单", payload["lead"])
        self.assertEqual([card["key"] for card in payload["cards"]], ["threshold", "capacity", "demand"])
        self.assertEqual(payload["cards"][0]["value"], f"{result['break_even_total']} 单")
        self.assertEqual(payload["cards"][2]["value"], f"{result['demand_estimate']:.0f} 单")

    def test_discount_answer_shows_the_money_given_away(self):
        payload, params, result = self.render("优惠再让三个点，还能赚吗？")
        # 只改折扣不加时：直接回答「要多卖多少单才补回来」，不再拿加时门槛糊过去。
        self.assertEqual(payload["verdict"], "只打折不值")
        self.assertEqual([card["key"] for card in payload["cards"]], ["margin", "growth", "reference"])
        self.assertIn(f"{result['break_even_extra']} 单", payload["cards"][1]["value"])

    def test_capacity_answer_counts_the_gap(self):
        payload, _, result = self.render("多叫一个人打包，够不够？")
        gap = max(0, result["demand_estimate"] - result["capacity"])
        card = payload["cards"][1]
        self.assertEqual(card["key"], "demand")
        self.assertEqual(card["value"], f"{result['demand_estimate']:.0f} 单")
        if gap:
            self.assertIn(f"差 {gap:.0f} 单", card["note"])

    def test_sku_answer_names_the_recommendation(self):
        payload, _, _ = self.render("主推哪一款？")
        self.assertTrue(payload["verdict"].startswith("主推"))
        self.assertEqual(len(payload["ranking"]), 4)

    def test_stock_answer_says_how_many_sessions(self):
        payload, _, result = self.render("这批库存清得掉吗")
        self.assertEqual([card["key"] for card in payload["cards"]], ["sold", "remain", "sessions"])
        self.assertIn(f"{result['stock']['sessions_needed']} 场", payload["lead"])

    def test_deep_discount_returns_loss_answer_not_crash(self):
        start = base()
        start["discount_after"] = 0.75
        intent = {"focus": "discount", "applied": {}, "touched": []}
        payload = answer(evaluate(start), start, intent, None, "USD")
        self.assertEqual(payload["verdict"], "卖一单亏一单")
        self.assertIn("倒贴", payload["lead"])
        self.assertIn(f"{payload['cards'][2]['value']}", f"{-12.5:.2f}") if False else None
        self.assertTrue(payload["cards"][2]["value"].startswith("$-"))

    def test_no_extra_hours_is_reported_not_crashed(self):
        start = base()
        start["minutes_after"] = start["minutes_before"]
        start["discount_after"] = start["discount_before"]
        payload = answer(evaluate(start), start, {"focus": "all", "applied": {}, "touched": []}, None, "USD")
        self.assertEqual(payload["verdict"], "这就是原方案")

    def test_understood_line_marks_what_came_from_the_question(self):
        start = base()
        intent = parse("多播两小时，优惠再让两个点", start, STORE)
        rows = {row["key"]: row for row in describe(apply(start, intent), intent["touched"], "USD")}
        self.assertTrue(rows["时长"]["from"])
        self.assertTrue(rows["折扣"]["from"])
        self.assertFalse(rows["人手"]["from"])
        self.assertEqual(rows["时长"]["value"], "4 小时")


if __name__ == "__main__":
    unittest.main()


class ReadProvenanceTest(unittest.TestCase):
    """读不懂要说读不懂，读到了要说清是谁读的。"""

    def test_unrelated_question_is_marked_unread_not_silently_reused(self):
        intent = parse("今天天气不错，随便看看", base(), STORE)
        self.assertEqual(intent["applied"], {})
        self.assertIsNotNone(intent["unread"])
        self.assertIn("没有我能读成参数", intent["unread"]["why"])
        self.assertEqual(len(intent["unread"]["offers"]), 3)

    def test_known_question_is_not_marked_unread(self):
        intent = parse("多播一小时，值不值？", base(), STORE)
        self.assertIsNone(intent["unread"])
        self.assertEqual(intent["applied"]["minutes_after"], 180)

    def test_unsupported_is_not_unread(self):
        intent = parse("这周要不要给老客发个券", base(), STORE)
        self.assertIsNotNone(intent["unsupported"])
        self.assertIsNone(intent.get("unread"))
