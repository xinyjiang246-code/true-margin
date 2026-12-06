import json
import unittest
from unittest.mock import patch

from backend.contracts import InputError
from backend.olist_store import load_store
from backend.demo_planner import scripted_planner
from backend.store_investigation import TOOLS, investigate_store
from backend.workspace_agent import call_model, call_tool_model


def tool(name, **arguments):
    return {"content": "", "tool_calls": [{"name": name, "arguments": arguments}]}


def scripted(*steps):
    seen = []

    def planner(messages):
        seen.append(messages[-1])
        return steps[min(len(seen) - 1, len(steps) - 1)]

    return planner, seen


class StoreInvestigationTests(unittest.TestCase):
    def test_evidence_routes_follow_delivery_availability_and_calendar_scope(self):
        store = load_store()
        scope = {"sku": "OL-10", "start": "2018-08-01", "end": "2018-08-31"}
        august = investigate_store(store, scope)
        self.assertEqual(august["summary"]["comparable"], 3)
        self.assertEqual(august["evidence_state"], {
            "delivery": "no_late_in_partial_records", "partial_calendar_month": False,
            "next_evidence": ["collect_delivery_dates"],
        })
        partial = investigate_store(store, scope | {"start": "2018-06-15", "end": "2018-07-15"})
        self.assertTrue(partial["evidence_state"]["partial_calendar_month"])
        self.assertGreater(partial["summary"]["orders"], 0)
        self.assertFalse(investigate_store(store, {"sku": "OL-10"})["evidence_state"]["partial_calendar_month"])

        for order in store["orders"]:
            order["delivered_at"] = None
        unavailable = investigate_store(store, scope)
        self.assertEqual(unavailable["summary"]["missing_delivery_dates"], 4)
        self.assertIsNone(unavailable["overview"]["late_rate"])
        self.assertEqual(unavailable["evidence_state"]["delivery"], "no_comparable")
        self.assertEqual(unavailable["evidence_state"]["next_evidence"], ["collect_delivery_dates"])

    def test_planner_reads_two_orders_then_writes_cited_diagnosis(self):
        calls = []

        def planner(messages):
            calls.append(messages[-1])
            if len(calls) == 1:
                return tool("read_order_timeline", ref="E1")
            if len(calls) == 2:
                self.assertEqual(json.loads(messages[-1]["content"])["approval_to_handoff_minutes"], 277)
                return tool("read_order_timeline", ref="E2")
            return tool("finish",
                        diagnosis="E2 比预计晚 4 天，交接后没有首次扫描，责任段目前无法判断。",
                        cites=["E2"], next_checks=[{"kind": "carrier_trace", "refs": ["E2"]}])

        report = investigate_store(load_store(), {"sku": "OL-10"}, planner)
        self.assertEqual(report["summary"]["comparable"], 20)
        self.assertEqual(report["status"], "ready_for_review")
        self.assertEqual(report["checks"][0]["refs"], ["E2"])
        self.assertEqual(report["cites"], ["E2"])
        self.assertTrue(report["evidence"][1]["order_id"].startswith("1fed6df7"))
        self.assertNotIn(report["evidence"][1]["order_id"], json.dumps(calls))
        self.assertEqual(report["trace"][2]["caller"], "model")

    def test_cited_numbers_must_come_from_tool_results(self):
        planner, _ = scripted(tool("read_order_timeline", ref="E1"),
                              tool("finish", diagnosis="E1 实际比预计晚 28 天，审核到交接用了 277 分钟。",
                                   cites=["E1"], next_checks=[{"kind": "carrier_trace", "refs": ["E1"]}]))
        report = investigate_store(load_store(), {"sku": "OL-10"}, planner)
        self.assertEqual(report["status"], "ready_for_review")
        self.assertEqual(report["unverified_figures"], [])
        self.assertEqual(report["narration"], [])

    def test_untraceable_number_hides_the_conclusion_but_keeps_evidence(self):
        planner, _ = scripted(tool("read_order_timeline", ref="E1"),
                              tool("finish", diagnosis="这笔订单让本月利润掉了 63%，退货率也到了 41%。",
                                   cites=["E1"], next_checks=[{"kind": "carrier_trace", "refs": ["E1"]}]))
        report = investigate_store(load_store(), {"sku": "OL-10"}, planner)
        self.assertEqual(report["status"], "ready_for_review")
        self.assertIsNone(report["diagnosis"])
        self.assertIn("63%", report["rejected_diagnosis"])
        self.assertEqual(sorted(report["unverified_figures"]), ["41%", "63%"])
        self.assertEqual(len(report["evidence"]), 1)
        self.assertEqual(report["checks"][0]["refs"], ["E1"])

    def test_model_gets_one_chance_to_rewrite_untraceable_numbers(self):
        state = {"turn": 0}

        def planner(messages):
            state["turn"] += 1
            if state["turn"] == 1:
                return tool("read_order_timeline", ref="E1")
            if state["turn"] == 2:
                return tool("finish", diagnosis="利润掉了 63%。", cites=["E1"],
                            next_checks=[{"kind": "carrier_trace", "refs": ["E1"]}])
            return tool("finish", diagnosis="E1 实际比预计晚 28 天，交接后没有首次扫描。", cites=["E1"],
                        next_checks=[{"kind": "carrier_trace", "refs": ["E1"]}])

        report = investigate_store(load_store(), {"sku": "OL-10"}, planner)
        self.assertEqual(report["status"], "ready_for_review")
        self.assertIsNone(report.get("rejected_diagnosis"))
        self.assertIn("28 天", report["diagnosis"])

    def test_uninspected_reference_is_not_an_accepted_cite(self):
        planner, _ = scripted(tool("finish", diagnosis="E1 这单延迟发生在运输段。", cites=["E1"],
                                   next_checks=[{"kind": "carrier_trace", "refs": ["E1"]}]))
        report = investigate_store(load_store(), {"sku": "OL-10"}, planner)
        self.assertEqual(report["status"], "invalid_plan")
        self.assertEqual(report["checks"], [])

    def test_unknown_tool_returns_an_error_the_model_can_read(self):
        planner, seen = scripted(tool("drop_table"), tool("drop_table"), tool("drop_table"))
        report = investigate_store(load_store(), {"sku": "OL-10"}, planner)
        self.assertEqual(report["status"], "invalid_plan")
        self.assertIn("未知工具", json.loads(seen[1]["content"])["error"])

    def test_local_mode_has_no_ai_findings(self):
        report = investigate_store(load_store(), {"sku": "OL-10", "start": "2018-08-01"})
        self.assertEqual(report["summary"]["late"], 0)
        self.assertEqual(report["status"], "not_requested")
        self.assertFalse(report["evidence"])

    def test_scope_and_overview_are_deterministic(self):
        report = investigate_store(load_store(), {"sku": "OL-10"})
        self.assertEqual([row["orders"] for row in report["overview"]["monthly"]], [10, 7, 4])
        self.assertAlmostEqual(report["overview"]["late_rate"], 0.1)
        self.assertEqual(report["late_orders"][0]["days_late"], 28)

    def test_evidence_is_scoped_to_how_late_the_order_is(self):
        report = investigate_store(load_store(), {"sku": "OL-10"})
        by_days = {row["days_late"]: row for row in report["late_orders"]}
        wanted = {row["ref"]: [item["kind"] for item in row["items"]] for row in report["order_evidence"]}
        longest = by_days[28]
        shortest = by_days[4]
        self.assertEqual(wanted[longest["ref"]], ["transport_history", "first_scan"])
        self.assertEqual(wanted[shortest["ref"]], ["first_scan"])

    def test_first_scan_changes_only_that_orders_evidence_state(self):
        store = load_store()
        scope = {"sku": "OL-10"}
        before = investigate_store(store, scope)
        order = before["late_orders"][1]
        record = {"order_id": order["order_id"], "kind": "carrier_trace",
                  "observed_at": "2018-07-30T15:30", "source": "演示", "origin": "demo"}
        after = investigate_store(store, scope | {"supplement": record})
        self.assertEqual(after["summary"], before["summary"])
        self.assertEqual(after["order_evidence"][0], before["order_evidence"][0])
        # 第 2 单只晚 4 天，按档位只问首次扫描；补进来的首扫正好落在它唯一的缺口上。
        states = {item["kind"]: item["status"] for item in after["order_evidence"][1]["items"]}
        self.assertEqual(states, {"first_scan": "received_unverified"})

    def test_supplement_reaches_planner_without_overwriting_history(self):
        store = load_store()
        scope = {"sku": "OL-10"}
        before = investigate_store(store, scope)
        order = before["late_orders"][1]
        record = {"order_id": order["order_id"], "kind": "carrier_trace",
                  "observed_at": "2018-07-30T15:30", "source": "demo note", "origin": "demo"}
        calls = []

        def planner(messages):
            payload = json.loads(messages[-1]["content"])
            calls.append(payload)
            if len(calls) == 1:
                return tool("read_order_timeline", ref=payload["required_review_ref"])
            return tool("finish",
                        diagnosis="补充凭证显示交接后 13 分钟已有扫描，仓库与交接环节可排除，延迟在运输段。",
                        cites=[payload["ref"]],
                        next_checks=[{"kind": "verify_supplement", "refs": [payload["ref"]]}])

        after = investigate_store(store, scope | {"supplement": record}, planner)
        self.assertEqual(after["summary"], before["summary"])
        self.assertEqual(after["snapshot_sha256"], before["snapshot_sha256"])
        self.assertEqual(after["late_orders"], before["late_orders"])
        self.assertEqual(after["supplement"]["minutes_from_historical_handoff"], 13)
        self.assertEqual(after["checks"][0]["kind"], "verify_supplement")
        self.assertEqual(calls[1]["supplement"]["observed_at"], "2018-07-30T15:30:00")
        self.assertNotIn("demo note", json.dumps(calls))

    def test_wrong_order_and_out_of_window_event_are_rejected(self):
        store = load_store()
        scope = {"sku": "OL-10"}
        record = {"order_id": "wrong", "kind": "handoff_receipt", "observed_at": "2018-07-30T15:30",
                  "source": "demo note", "origin": "demo"}
        with self.assertRaisesRegex(InputError, "晚到订单"):
            investigate_store(store, scope | {"supplement": record})
        record["order_id"] = investigate_store(store, scope)["late_orders"][0]["order_id"]
        record["observed_at"] = "2026-12-03T10:00"
        with self.assertRaisesRegex(InputError, "与送达之间"):
            investigate_store(store, scope | {"supplement": record})

    def test_provider_failure_keeps_first_lookup(self):
        plans = iter([tool("read_order_timeline", ref="E1")])

        def planner(_):
            step = next(plans, None)
            if step:
                return step
            raise InputError("Provider unavailable.")

        result = investigate_store(load_store(), {"sku": "OL-10"}, planner)
        self.assertEqual(result["status"], "model_error")
        self.assertEqual([row["ref"] for row in result["evidence"]], ["E1"])

    def test_deepseek_json_mode_is_still_available_for_the_workspace(self):
        with patch("backend.workspace_agent.urlopen") as request:
            response = request.return_value.__enter__.return_value
            response.read.return_value = b'{"choices":[{"message":{"content":"{\\"action\\":\\"finish\\"}"}}]}'
            result = call_model(("https://api.deepseek.com/chat/completions", "deepseek-flash", "example"),
                                [{"role": "user", "content": "Return JSON."}], investigation_mode=True)
        self.assertEqual(result["action"], "finish")
        body = json.loads(request.call_args.args[0].data)
        self.assertEqual(body["response_format"], {"type": "json_object"})
        self.assertEqual(request.call_args.kwargs["timeout"], 10)

    def test_tool_model_parses_native_tool_calls(self):
        with patch("backend.workspace_agent.urlopen") as request:
            response = request.return_value.__enter__.return_value
            response.read.return_value = json.dumps({"choices": [{"message": {
                "content": "先读这单。",
                "tool_calls": [{"id": "a1", "type": "function", "function": {
                    "name": "read_order_timeline", "arguments": "{\"ref\": \"E1\"}"}}]}}]}).encode()
            reply = call_tool_model(("https://api.deepseek.com/chat/completions", "deepseek-flash", "example"),
                                    [{"role": "user", "content": "x"}], TOOLS)
        self.assertEqual(reply["content"], "先读这单。")
        self.assertEqual(reply["tool_calls"][0]["name"], "read_order_timeline")
        self.assertEqual(reply["tool_calls"][0]["arguments"], {"ref": "E1"})
        body = json.loads(request.call_args.args[0].data)
        self.assertEqual(body["tool_choice"], "auto")
        self.assertEqual(len(body["tools"]), 4)
        self.assertNotIn("response_format", body)


class DemoPlannerTest(unittest.TestCase):
    """The scripted stand-in must stay inside the same protocol as a real model."""

    def test_demo_planner_reaches_a_traceable_conclusion(self):
        report = investigate_store(load_store(), {"sku": "OL-10"}, scripted_planner())
        self.assertEqual(report["status"], "ready_for_review")
        self.assertEqual([step["tool"] for step in report["steps"]],
                         ["sku_stats", "store_baseline", "read_order_timeline", "read_order_timeline"])
        self.assertEqual(report["unverified_figures"], [])
        self.assertIn("21 笔", report["diagnosis"])
        self.assertEqual(report["cites"], ["E1", "E2"])

    def test_demo_planner_reads_the_supplement_before_concluding(self):
        base = investigate_store(load_store(), {"sku": "OL-10"}, None)
        target = [row for row in base["late_orders"] if row["order_id"].endswith("5b86c")][0]
        record = {"order_id": target["order_id"], "kind": "carrier_trace", "origin": "demo",
                  "observed_at": "2018-07-30T15:30", "source": "演示"}
        report = investigate_store(load_store(), {"sku": "OL-10", "supplement": record}, scripted_planner())
        self.assertEqual(report["status"], "ready_for_review")
        self.assertEqual([step["tool"] for step in report["steps"]], ["read_order_timeline"])
        self.assertIn("承运商首次扫描", report["diagnosis"])
        self.assertEqual(report["unverified_figures"], [])
        self.assertEqual(report["summary"], base["summary"])


if __name__ == "__main__":
    unittest.main()
