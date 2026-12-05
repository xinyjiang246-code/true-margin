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
        self.assertEqual(sorted(intent["touched"]), ["discount_after", "minutes_after"])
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
        self.assertIn(f"{result['threshold_per_hour']:.0f} 单", payload["lead"])
        self.assertEqual([card["key"] for card in payload["cards"]], ["threshold", "reference", "capacity"])

    def test_discount_answer_shows_the_money_given_away(self):
        payload, params, result = self.render("优惠再让三个点，还能赚吗？")
        self.assertEqual([card["key"] for card in payload["cards"]], ["margin", "threshold", "loss"])
        self.assertIn(f"{result['baseline_loss']:.0f}", payload["cards"][2]["value"])

    def test_capacity_answer_counts_the_gap(self):
        payload, _, result = self.render("多叫一个人打包，够不够？")
        gap = max(0, result["total_demand"] - result["capacity"])
        spare = result["capacity"] - result["total_demand"]
        card = payload["cards"][1]
        self.assertEqual(card["key"], "gap")
        if gap:
            self.assertIn(f"差 {gap:.0f} 单", card["value"])
        else:
            self.assertIn(f"余 {spare:.0f} 单", card["value"])
            self.assertNotIn("差 0", card["value"])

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
        self.assertIn("负", payload["lead"] + payload["cards"][2]["note"])

    def test_no_extra_hours_is_reported_not_crashed(self):
        start = base()
        start["minutes_after"] = start["minutes_before"]
        payload = answer(evaluate(start), start, {"focus": "all", "applied": {}, "touched": []}, None, "USD")
        self.assertEqual(payload["verdict"], "不涉及")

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
