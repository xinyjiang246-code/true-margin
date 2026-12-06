"""活动门槛的自检：折扣、处理能力、库存分别卡在哪里。"""
import unittest

import json
from pathlib import Path

from backend.activity_threshold import (DEFAULTS, evaluate, reference_band, scenario,
                                        store_shape, unit_contribution)


class ThresholdTest(unittest.TestCase):
    def test_staying_discount_has_no_baseline_loss(self):
        result = evaluate({"discount_after": 0.15})
        self.assertEqual(result["baseline_loss"], 0)
        self.assertAlmostEqual(result["unit_contribution_before"], result["unit_contribution_after"], places=2)
        expected = result["added_fixed"] / result["unit_contribution_after"]
        self.assertAlmostEqual(result["threshold_orders"], round(expected, 1), places=0)

    def test_deeper_discount_raises_threshold(self):
        flat = evaluate({"discount_after": 0.15})
        deep = evaluate({"discount_after": 0.18})
        self.assertLess(deep["unit_contribution_after"], deep["unit_contribution_before"])
        self.assertGreater(deep["baseline_loss"], 0)
        self.assertGreater(deep["threshold_orders"], flat["threshold_orders"])

    def test_packing_capacity_blocks_even_when_unit_economics_pass(self):
        result = evaluate({"discount_after": 0.15, "packers": 1, "pack_per_hour": 12})
        # 经济门槛按历史时速看是够的，但窗口整场也接不到保本量：结论必须是别加码。
        self.assertNotIn("经济门槛", result["blockers"])
        self.assertIn("打包能力", result["blockers"])
        self.assertIn("接满也不够", result["blockers"])
        self.assertFalse(result["feasible"])
        self.assertEqual(result["recommendation"], "no_go")

    def test_more_packers_clears_the_blocker(self):
        result = evaluate({"discount_after": 0.15, "packers": 3, "pack_per_hour": 14})
        self.assertNotIn("打包能力", result["blockers"])
        self.assertEqual(result["recommendation"], "go")

    def test_inventory_shortfall_is_reported(self):
        result = evaluate({"discount_after": 0.15, "inventory": 40})
        self.assertFalse(result["stock_ok"])
        self.assertIn("库存", result["blockers"])

    def test_negative_contribution_stops_the_calculation(self):
        result = evaluate({"discount_after": 0.75})
        self.assertFalse(result["feasible"])
        self.assertIn("卖一件亏一件", result["reasons"][0])

    def test_reference_hour_is_called_optimistic(self):
        result = evaluate({})
        self.assertTrue(any("偏乐观" in line for line in result["reasons"]))

    def test_after_sales_scales_with_orders(self):
        # 售后按「参照场时速 × 这版时长」折算的需求算，不把保本门槛当成交量：
        # 31.5 × 3 小时 ≈ 94.5 单，× 4% ≈ 3.8 单。
        small = evaluate({"late_rate": 0.04, "minutes_per_late_case": 12})["after_sales"]
        self.assertAlmostEqual(small["late_orders"], 3.8, places=1)
        self.assertEqual(small["minutes_each"], 12)
        self.assertGreater(small["extra_minutes"], 0)

    def test_no_late_orders_no_after_sales_time(self):
        self.assertEqual(evaluate({})["after_sales"]["extra_minutes"], 0)

    def test_stock_says_how_many_sessions(self):
        result = evaluate({"units_per_order": 1.58, "sku_unit_share": 0.346, "inventory": 420})
        stock = result["stock"]
        self.assertGreater(stock["units_sold"], 30)
        self.assertAlmostEqual(stock["remaining"], 420 - stock["units_sold"], places=0)
        self.assertGreaterEqual(stock["sessions_needed"], 8)
        self.assertLess(stock["cleared_ratio"], 0.2)

    def test_store_shape_reads_real_order_mix(self):
        # 晚到判定与待办/推送同口径：只看预计与实际送达日期，不依赖 late_days 字段
        # （导入店的订单没有 late_days）。
        store = {
            "orders": [
                {"purchased_at": "2026-11-01 10:00:00",
                 "estimated_delivery_at": "2026-11-05", "delivered_at": "2026-11-06",
                 "items": [{"sku_id": "HM-02", "quantity": 2}]},
                {"purchased_at": "2026-11-02 10:00:00",
                 "estimated_delivery_at": "2026-11-08", "delivered_at": "2026-11-07",
                 "items": [{"sku_id": "HM-02", "quantity": 1}, {"sku_id": "HM-03", "quantity": 1}]},
                {"purchased_at": "2026-10-20 10:00:00",
                 "estimated_delivery_at": "2026-10-26", "delivered_at": "2026-10-25",
                 "items": [{"sku_id": "HM-03", "quantity": 4}]},
            ]
        }
        shape = store_shape(store, "HM-02")
        self.assertAlmostEqual(shape["units_per_order"], 2.67, places=2)
        self.assertAlmostEqual(shape["sku_unit_share"], 0.375, places=2)
        self.assertAlmostEqual(shape["late_rate"], 0.33, places=2)

    def test_default_sku_is_profitable_at_entry_discount(self):
        contribution, net = unit_contribution(DEFAULTS["price"], DEFAULTS["cost"],
                                              DEFAULTS["discount_before"], DEFAULTS)
        self.assertGreater(contribution, 0)
        self.assertAlmostEqual(net, round(DEFAULTS["price"] * 0.85, 2))


class ReferenceBandTest(unittest.TestCase):
    """参照场不是一句"32 单"，要说清几场、中位多少、八成落在哪。"""

    @classmethod
    def setUpClass(cls):
        cls.store = json.loads((Path(__file__).resolve().parents[1] / "data" / "simulated-store.json")
                               .read_text("utf-8"))

    def test_band_comes_from_finished_sessions(self):
        band = reference_band(self.store)
        self.assertGreaterEqual(band["count"], 3)
        self.assertLess(band["p10"], band["p50"])
        self.assertLess(band["p50"], band["p90"])
        self.assertAlmostEqual(band["p50"], 31.5, places=1)

    def test_one_session_is_not_enough_for_a_band(self):
        thin = dict(self.store, live_sessions=self.store["live_sessions"][:1])
        self.assertIsNone(reference_band(thin))
        result = evaluate(scenario(thin, {"sku": "HM-02"}))
        self.assertIsNone(result["reference_band"])
        self.assertIn("只有一场", result["reasons"][0])

    def test_demand_scales_with_session_length(self):
        # 参照场永远是上一场的实测 63 单 / 2 小时 = 31.5 单/小时；
        # 计划场预计能卖 = 31.5 × 这版时长，单独记在 planned_orders，不改写历史。
        two = scenario(self.store, {"sku": "HM-02", "minutes_after": 120})
        three = scenario(self.store, {"sku": "HM-02", "minutes_after": 180})
        self.assertEqual(two["reference_orders"], 63)
        self.assertEqual(three["reference_orders"], 63)
        r2, r3 = evaluate(two), evaluate(three)
        self.assertEqual(r2["reference_per_hour"], 31.5)
        self.assertEqual(r3["reference_per_hour"], 31.5)
        self.assertAlmostEqual(r2["planned_orders"], 63, places=1)
        self.assertAlmostEqual(r3["planned_orders"], 94.5, places=1)


if __name__ == "__main__":
    unittest.main()
