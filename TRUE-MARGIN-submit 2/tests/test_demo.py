"""Tests for the request adapter shared by offline builds and the local server."""

import unittest

from backend.contracts import InputError
from backend.demo import load_scenarios, run_request


class DemoRequestTests(unittest.TestCase):
    def setUp(self):
        self.scenarios = load_scenarios()
        self.request = {
            "scenario": "B", "product_cost": "7123.45",
            "interference": "none_reported", "simulate_failure": False,
        }

    def test_nonpreset_edit_recomputes_all_affected_outputs_without_mutating_fixture(self):
        edited = run_request(self.scenarios, self.request)
        original = run_request(self.scenarios, {**self.request, "product_cost": None})
        group = edited["groups"][0]
        self.assertEqual(group["metrics"]["actual_operating_contribution"]["value"], "4676.55")
        self.assertEqual(group["metrics"]["estimated_incremental_contribution"]["value"], "176.55")
        self.assertEqual(group["metrics"]["platform_roas"]["value"], "5.400000")
        self.assertEqual(group["suggestion"]["code"], "plan_limited_test")
        self.assertIn("3,000", group["action_plan"]["baseline"][0])
        self.assertNotEqual(edited["reproducibility"]["snapshot_ref"], original["reproducibility"]["snapshot_ref"])
        self.assertEqual(original["groups"][0]["metrics"]["estimated_incremental_contribution"]["value"], "-3700")

    def test_reprice_guardrails(self):
        for change in ({"scenario": "A"}, {"product_cost": "-1"}, {"product_cost": "1e3"},
                       {"product_cost": "1.234"}, {"product_cost": 7000}, {"simulate_failure": 1}):
            with self.subTest(change=change), self.assertRaises(InputError):
                run_request(self.scenarios, {**self.request, **change})

    def test_same_cost_with_interference_keeps_historical_estimate_unknown(self):
        report = run_request(self.scenarios, {**self.request, "interference": "material"})
        metric = report["groups"][0]["metrics"]["estimated_incremental_contribution"]
        self.assertIsNone(metric["value"])
        self.assertEqual(metric["reason"], "material_interference")

    def test_full_ledger_edit_recomputes_and_leaves_fixture_untouched(self):
        request = {
            "scenario": "A", "product_cost": None, "interference": "none_reported",
            "simulate_failure": False,
            "edits": {"2026-11-09": {"net_orders": 130, "net_sales": "19500",
                                      "product_cost": "9750", "spend": "3500",
                                      "attributed_revenue": "18900"}},
        }
        report = run_request(self.scenarios, request)
        group = report["groups"][0]
        self.assertEqual(group["metrics"]["platform_attributed_revenue"]["value"], "18900")
        self.assertEqual(group["metrics"]["platform_roas"]["value"], "5.400000")
        # 经营贡献 = 19500 - 9750 - 1800 - 1200 - 3500 = 3250
        self.assertEqual(group["metrics"]["actual_operating_contribution"]["value"], "3250")
        # 增量 = (19500-15000) - ((9750+1800+1200)-(7500+1800+1200)) - (3500-0) = 4500-2250-3500 = -1250
        self.assertEqual(group["metrics"]["estimated_incremental_contribution"]["value"], "-1250")
        summaries = {row["week"]: row for row in report["cell_summaries"]}
        self.assertEqual(summaries["2026-11-09"]["net_orders"], 130)
        self.assertEqual(summaries["2026-11-09"]["ad_spend"], "3500")
        untouched = run_request(self.scenarios, {**request, "edits": None})
        self.assertEqual(untouched["groups"][0]["metrics"]["actual_operating_contribution"]["value"], "1500")
        self.assertEqual(self.scenarios["A"]["snapshot"]["cells"][-1]["net_orders"], 100)

    def test_edit_guardrails_reject_invalid_keys_fields_and_values(self):
        base = {"scenario": "A", "product_cost": None, "interference": "none_reported", "simulate_failure": False}
        bad_edits = (
            {"2026-10-26": {"net_sales": "1"}},
            {"2026-11-09": {}},
            {"2026-11-09": {"net_orders": -1}},
            {"2026-11-09": {"net_orders": 1.5}},
            {"2026-11-09": {"net_sales": "-5"}},
            {"2026-11-09": {"net_sales": "1e3"}},
            {"2026-11-09": {"currency": "EUR"}},
            {"2026-11-02": {"spend": "100"}},
            ["2026-11-09"],
        )
        for edits in bad_edits:
            with self.subTest(edits=edits), self.assertRaises(InputError):
                run_request(self.scenarios, {**base, "edits": edits})
        with self.assertRaises(InputError):
            run_request(self.scenarios, {**base, "unknown_key": 1})
