import json
import subprocess
import sys
import tempfile
import unittest
from decimal import ROUND_UP, localcontext
from pathlib import Path

from backend.contracts import InputError
from backend.engine import analyze

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests/fixtures/synthetic_snapshot.json"
ATTRIBUTED = "platform_attributed_revenue"
ROAS = "platform_roas"
CONTRIBUTION = "actual_operating_contribution"
INCREMENTAL = "estimated_incremental_contribution"


class AnalysisTests(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(FIXTURE.read_text(encoding="utf-8"))
        self.cells = self.data["snapshot"]["cells"]

    def preview(self, granularity="store"):
        self.data["request"]["granularity"] = granularity
        if granularity != "store":
            self.data["request"]["skus"] = ["A", "B"]
        return analyze(self.data, synthetic_preview=True)

    def test_store_sku_and_week_match_manual_reconciliation(self):
        for granularity, expected in (
            ("store", [("140", "2.800000", "20")]),
            ("sku", [("140", "2.800000", "5"), ("0", None, "15")]),
            ("sku_week", [("120", "4.000000", "15"), ("20", "1.000000", "-10"),
                          ("0", None, "0"), ("0", None, "15")]),
        ):
            with self.subTest(granularity=granularity):
                result = self.preview(granularity)
                actual = [
                    tuple(group["metrics"][metric]["value"] for metric in (ATTRIBUTED, ROAS, CONTRIBUTION))
                    for group in result["groups"]
                ]
                self.assertEqual(actual, expected)

    def test_missing_ledger_and_explicit_zeros_are_distinct(self):
        self.cells[0]["ledger"].pop("fees")
        result = self.preview("sku_week")
        groups = result["groups"]
        self.assertEqual(groups[0]["metrics"][CONTRIBUTION]["reason"], "ledger_amount_missing")
        self.assertTrue(any(item["status"] == "incomplete" and item["missing_fields"] == ["fees"]
                            for item in result["evidence"]))
        self.assertEqual(groups[0]["metrics"][ROAS]["value"], "4.000000")
        self.assertEqual(groups[2]["metrics"][CONTRIBUTION]["value"], "0")
        self.assertEqual(groups[2]["metrics"][ROAS]["reason"], "zero_denominator")

    def test_missing_campaign_coverage_is_unknown_not_zero(self):
        self.cells[2].pop("campaigns")
        group = self.preview()["groups"][0]
        self.assertEqual(group["coverage"]["campaign_cells_present"], 3)
        self.assertIsNone(group["metrics"][ATTRIBUTED]["value"])
        self.assertEqual(group["metrics"][CONTRIBUTION]["reason"], "ad_spend_missing")

    def test_missing_week_is_counted_in_expected_coverage(self):
        self.cells.pop()
        group = self.preview()["groups"][0]
        self.assertEqual(group["coverage"]["expected_cells"], 4)
        self.assertEqual(group["coverage"]["ledger_cells_present"], 3)
        self.assertIsNone(group["metrics"][CONTRIBUTION]["value"])

    def test_attribution_mismatch_only_blocks_attribution_metrics(self):
        self.cells[0]["campaigns"][1]["attribution_basis"] = "different-window"
        group = self.preview()["groups"][0]
        self.assertEqual(group["metrics"][ROAS]["reason"], "incompatible_attribution")
        self.assertEqual(group["metrics"][CONTRIBUTION]["value"], "20")

    def test_nonadditive_attribution_cannot_be_summed(self):
        self.data["snapshot"]["additive_attribution"] = False
        result = self.preview("sku_week")
        self.assertEqual(result["groups"][0]["metrics"][ATTRIBUTED]["reason"], "incompatible_attribution")
        self.assertEqual(result["groups"][1]["metrics"][ATTRIBUTED]["value"], "20")

    def test_duplicate_business_keys_fail_fast(self):
        self.cells.append(self.cells[0])
        with self.assertRaisesRegex(InputError, "duplicate SKU"):
            self.preview()
        self.cells.pop()
        campaigns = self.cells[0]["campaigns"]
        campaigns.append(campaigns[0])
        with self.assertRaisesRegex(InputError, "duplicate campaign_id"):
            self.preview()

    def test_unknown_full_scope_does_not_use_observed_skus_as_store(self):
        self.data["snapshot"]["store_skus"] = None
        group = self.preview()["groups"][0]
        self.assertIsNone(group["coverage"]["expected_cells"])
        self.assertEqual(group["metrics"][ROAS]["reason"], "store_scope_unknown")

    def test_default_pending_and_synthetic_profile_are_separate(self):
        result = analyze(self.data)
        self.assertEqual(result["reproducibility"]["mode"], "definitions_pending")
        self.assertEqual(result["groups"][0]["metrics"][ROAS]["reason"], "definition_unconfirmed")
        self.data["snapshot"]["kind"] = "business"
        with self.assertRaisesRegex(InputError, "requires a synthetic snapshot"):
            self.preview()

    def test_control_presence_does_not_make_it_valid(self):
        for control, reason in ((None, "no_control_data"), ({"source": "synthetic:control"}, "control_design_unconfirmed")):
            with self.subTest(control=control):
                self.data["snapshot"]["control"] = control
                result = self.preview()
                group = result["groups"][0]
                self.assertEqual(result["tool"]["status"], "succeeded")
                self.assertEqual(group["diagnosis"]["status"], "descriptive")
                self.assertEqual(result["evidence"][0]["status"], "insufficient")
                self.assertEqual(group["metrics"][INCREMENTAL]["reason"], reason)
                self.assertIsNone(group["metrics"][INCREMENTAL]["value"])

    def test_provenance_and_replay(self):
        original = self.preview()
        with localcontext() as context:
            context.prec = 2
            context.rounding = ROUND_UP
            self.assertEqual(self.preview(), original)
        evidence = {item["id"]: item for item in original["evidence"]}
        metric = original["groups"][0]["metrics"][CONTRIBUTION]
        refs = [evidence[ref] for ref in metric["evidence_refs"]]
        self.assertEqual(sum(item["kind"] == "ledger" for item in refs), 4)
        self.assertEqual(sum(item["kind"] == "campaign" for item in refs), 3)
        self.cells[0]["ledger"]["net_sales"] = "90"
        updated = self.preview()
        self.assertNotEqual(updated["reproducibility"]["snapshot_ref"],
                            original["reproducibility"]["snapshot_ref"])
        self.assertEqual(updated["groups"][0]["metrics"][CONTRIBUTION]["value"], "10")


class CommandTests(unittest.TestCase):
    def run_cli(self, path, *options):
        completed = subprocess.run(
            [sys.executable, "-B", "-m", "backend", str(path), *options],
            cwd=ROOT, capture_output=True, text=True, check=False,
        )
        return completed.returncode, json.loads(completed.stdout)

    def test_cli_reports_a_local_result(self):
        code, result = self.run_cli(FIXTURE, "--synthetic-preview")
        self.assertEqual(code, 0)
        self.assertEqual(result["tool"]["result_ref"], "#/groups")
        self.assertEqual(result["reproducibility"]["formula_version"], "synthetic-v1")

    def test_cli_reports_read_failure_and_invalid_json_separately(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "input.json"
            code, result = self.run_cli(source)
            self.assertEqual(code, 2)
            self.assertEqual(result["tool"]["error"]["code"], "input_read_failed")
            self.assertEqual(result["groups"], [])
            source.write_text('{"request": {}, "request": {}}', encoding="utf-8")
            code, result = self.run_cli(source)
            self.assertEqual(code, 2)
            self.assertEqual(result["tool"]["error"]["code"], "invalid_input")
            self.assertEqual(result["evidence"], [])


class CompetitionTests(unittest.TestCase):
    def setUp(self):
        self.scenarios = json.loads((FIXTURE.parent / "competition_scenarios.json").read_text())

    def analyze(self, key, **kwargs):
        return analyze(self.scenarios[key], competition_preview=True, **kwargs)

    def test_matched_flat_sales_supports_pattern_not_causal_claim(self):
        result = self.analyze("A", interference="none_reported")
        group = result["groups"][0]
        self.assertEqual(group["metrics"][ROAS]["value"], "5.400000")
        self.assertEqual(group["metrics"][INCREMENTAL]["value"], "-3000")
        self.assertEqual(group["diagnosis"]["hypotheses"][0]["status"], "supported_pattern")
        self.assertEqual(group["suggestion"]["code"], "pause_scaling")
        refs = set(group["metrics"][INCREMENTAL]["evidence_refs"])
        self.assertTrue(any(e["id"] in refs and e["key"].get("week") == "2026-11-02" for e in result["evidence"]))

    def test_cost_restatement_changes_estimate_and_recommendation(self):
        original = self.analyze("B")["groups"][0]
        self.assertEqual(original["metrics"][INCREMENTAL]["value"], "-3700")
        self.assertEqual(original["diagnosis"]["hypotheses"][1]["status"], "supported_pattern")
        self.scenarios["B"]["snapshot"]["cells"][-1]["ledger"]["product_cost"] = "7000"
        updated = self.analyze("B")["groups"][0]
        self.assertEqual(updated["metrics"][INCREMENTAL]["value"], "300")
        self.assertEqual(updated["metrics"][CONTRIBUTION]["value"], "4800")
        self.assertEqual(updated["suggestion"]["code"], "plan_limited_test")
        self.assertIn("+300", updated["suggestion"]["next_step"])
        self.assertIn("而不是直接加预算", updated["suggestion"]["next_step"])
        self.assertEqual(updated["diagnosis"]["hypotheses"][1]["status"], "not_supported_in_comparison")
        self.assertIn("已覆盖增量支出", updated["diagnosis"]["hypotheses"][1]["status_text"])
        plan = updated["action_plan"]
        self.assertTrue(plan["baseline"] and plan["records"] and plan["rejudge"])
        self.assertTrue(any("3,000" in item for item in plan["baseline"]))
        self.assertTrue(any("待 PO 确认" in item for item in plan["rejudge"]))

    def test_action_plan_covers_every_recommendation_branch(self):
        cases = (
            ("A", "none_reported", None, "pause_scaling"),
            ("B", "none_reported", None, "review_unit_cost"),
            ("B", "none_reported", "7000", "plan_limited_test"),
            ("C", "none_reported", None, "plan_limited_test"),
        )
        for scenario, interference, cost, code in cases:
            with self.subTest(scenario=scenario, cost=cost):
                if cost is not None:
                    self.scenarios[scenario]["snapshot"]["cells"][-1]["ledger"]["product_cost"] = cost
                group = self.analyze(scenario, interference=interference)["groups"][0]
                self.assertEqual(group["suggestion"]["code"], code)
                plan = group["action_plan"]
                self.assertTrue(plan["baseline"] and plan["records"] and plan["rejudge"])
        self.scenarios["A"]["snapshot"]["cells"][-1]["ledger"].pop("fees")
        group = self.analyze("A")["groups"][0]
        self.assertEqual(group["suggestion"]["code"], "reconcile")
        self.assertTrue(group["action_plan"]["records"])

    def test_missing_control_or_material_interference_downgrades(self):
        for scenario, interference, reason in (
            ("C", "none_reported", "no_control_data"), ("A", "material", "material_interference"),
            ("A", "unknown", "interference_unconfirmed"),
        ):
            with self.subTest(scenario=scenario, interference=interference):
                group = self.analyze(scenario, interference=interference)["groups"][0]
                self.assertIsNone(group["metrics"][INCREMENTAL]["value"])
                self.assertEqual(group["metrics"][INCREMENTAL]["reason"], reason)
                self.assertEqual(group["diagnosis"]["hypotheses"][2]["status"], "observed_limitation")

    def test_control_missing_costs_or_mismatched_scope_cannot_estimate(self):
        self.scenarios["A"]["snapshot"]["cells"][0]["ledger"].pop("fees")
        group = self.analyze("A")["groups"][0]
        self.assertEqual(group["metrics"][INCREMENTAL]["reason"], "control_coverage_incomplete")
        self.scenarios["A"]["request"]["weeks"] = ["2026-11-02"]
        group = self.analyze("A")["groups"][0]
        self.assertEqual(group["metrics"][INCREMENTAL]["reason"], "control_scope_mismatch")

    def test_failure_keeps_analysis_and_suggestions_empty(self):
        result = self.analyze("A", simulate_failure=True)
        self.assertEqual(result["tool"]["error"]["code"], "simulated_tool_failure")
        self.assertEqual(result["groups"], [])
        self.assertEqual(result["suggestions"], [])

    def test_competition_profile_does_not_enable_business_formulas(self):
        self.scenarios["A"]["snapshot"]["kind"] = "business"
        with self.assertRaisesRegex(InputError, "synthetic"):
            self.analyze("A")

    def test_nonstandard_roi_mode_leaves_panel_metrics_empty(self):
        self.scenarios["A"]["snapshot"]["cells"][-1]["campaigns"][0]["attribution_basis"] = "ad-plus-affiliate"
        metrics = self.analyze("A")["groups"][0]["metrics"]
        self.assertEqual(metrics[ROAS]["reason"], "incompatible_attribution")
        self.assertEqual(metrics[CONTRIBUTION]["value"], "1500")

    def test_tool_input_trace_remains_bound_to_original_snapshot(self):
        result = self.analyze("B")
        self.scenarios["B"]["snapshot"]["cells"][-1]["ledger"]["product_cost"] = "7000"
        inputs = result["tool"]["parameters"]["snapshot_inputs"]
        self.assertEqual(inputs["cells"][-1]["ledger"]["product_cost"], "11000")

    def test_cell_summaries_expose_raw_weekly_totals(self):
        result = self.analyze("A", interference="none_reported")
        summaries = {row["week"]: row for row in result["cell_summaries"]}
        self.assertEqual(summaries["2026-11-02"]["net_orders"], 100)
        self.assertEqual(summaries["2026-11-02"]["ad_spend"], "0")
        self.assertEqual(summaries["2026-11-02"]["attributed_revenue"], "0")
        self.assertEqual(summaries["2026-11-09"]["ad_spend"], "3000")
        self.assertEqual(summaries["2026-11-09"]["attributed_revenue"], "16200")
        self.assertEqual(summaries["2026-11-09"]["non_ad_cost"], "10500")
        self.scenarios["B"]["snapshot"]["cells"][-1]["ledger"]["product_cost"] = "7000"
        updated = {row["week"]: row for row in self.analyze("B")["cell_summaries"]}
        self.assertEqual(updated["2026-11-09"]["product_cost"], "7000")
        self.assertEqual(updated["2026-11-09"]["non_ad_cost"], "12700")
        self.scenarios["A"]["snapshot"]["cells"][0]["ledger"].pop("fees")
        missing = {row["week"]: row for row in self.analyze("A")["cell_summaries"]}
        self.assertIsNone(missing["2026-11-02"]["fees"])
        self.assertIsNone(missing["2026-11-02"]["non_ad_cost"])
        self.assertEqual(missing["2026-11-02"]["net_sales"], "15000")
