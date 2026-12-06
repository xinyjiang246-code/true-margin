"""备选方案：不是换几个词，而是每个旋钮都重新算一遍。"""

import unittest

from backend.activity_alternatives import build
from backend.activity_threshold import evaluate, scenario
from backend.olist_store import load_store


class ActivityAlternatives(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.store = load_store()

    def test_default_offers_a_way_to_cover_the_gap(self):
        params = scenario(self.store, {})
        current = evaluate(params)
        rows = build(params, current)
        self.assertTrue(rows)
        first = rows[0]
        gap_now = max(0, int(round(current["demand_estimate"] - current["capacity"])))
        # 推荐的一版要真的把差额压小；真有补平的一版，就必须差额归零、卡点清空。
        self.assertLess(first["gap_orders"], gap_now)
        covered = [row for row in rows if row["gap_orders"] == 0]
        for row in covered:
            self.assertEqual(row["blockers"], [])
        # 页面上的「能接」必须和独立重算一致，不能是另写一份文案。
        again = evaluate(dict(params, **first["params"]))
        self.assertEqual(again["capacity"], first["capacity"])
        self.assertEqual(again["unit_contribution_after"], first["unit_contribution"])

    def test_more_people_is_not_always_better(self):
        params = scenario(self.store, {})
        current = evaluate(params)
        rows = build(params, current, limit=8)
        three = next(row for row in rows if row["packers"] == 3)
        # 三个人能把货打完，但临时工成本把每小时门槛抬到参照场够不到。
        self.assertIn("经济门槛", three["blockers"])
        self.assertEqual(three["verdict"], "经济门槛过不去")
        # 差 3 单的加 1 人方案要排在「看起来能接但经济不成立」的前面。
        two = next(row for row in rows if row["packers"] == 2 and row["minutes_after"] == 180)
        self.assertLess(rows.index(two), rows.index(three))

    def test_stated_capacity_scales_with_people(self):
        params = scenario(self.store, {"pack_capacity": 40, "backlog_orders": 20})
        current = evaluate(params)
        rows = build(params, current)
        two = next(row for row in rows if row["packers"] == 2)
        # 1 人打 40 单、已压 20 单 → 加 1 人按人头折 80 单，扣积压后能接 60 单。
        self.assertEqual(two["capacity"], 60)
        self.assertEqual(two["params"]["pack_capacity"], 80)
        self.assertEqual(two["gap_orders"], int(round(current["demand_estimate"] - 60)))


if __name__ == "__main__":
    unittest.main()
