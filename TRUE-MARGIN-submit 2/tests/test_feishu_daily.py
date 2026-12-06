import json
import os
import unittest
from datetime import date
from unittest import mock

from backend import feishu_daily
from backend.olist_store import load_store


def fake_planner(rows):
    return lambda messages: {"items": rows}


class FeishuCardTest(unittest.TestCase):
    def setUp(self):
        self.store = load_store()
        self.items = feishu_daily.facts(self.store)

    def test_card_has_header_and_sections(self):
        card = feishu_daily.build_card(self.store)
        text = feishu_daily.preview(card)
        self.assertIn("今日核查清单", text)
        self.assertIn("晚到", text)

    def test_payload_is_interactive(self):
        body = feishu_daily.payload(feishu_daily.build_card(self.store))
        self.assertEqual(body["msg_type"], "interactive")

    def test_preview_mentions_sample_window(self):
        text = feishu_daily.preview(feishu_daily.build_card(self.store))
        self.assertIn(self.store["history_start"], text)
        self.assertIn("原件仍需人工核验", text)

    def test_no_late_orders_uses_calm_header(self):
        store = dict(self.store)
        store["orders"] = [
            dict(row, delivered_at=row["estimated_delivery_at"])
            if row.get("delivered_at") and row.get("estimated_delivery_at") else row
            for row in self.store["orders"]]
        card = feishu_daily.build_card(store)
        self.assertNotEqual(card["header"]["template"], "orange")

    def test_rule_grading_orders_by_severity(self):
        graded = feishu_daily.rule_grade(self.items)
        self.assertEqual(len(graded), len(self.items))
        rank = {"now": 0, "week": 1, "watch": 2}
        first = [row for row in graded if rank[row["urgency"]] == 0]
        self.assertTrue(first, "样本里应至少有一款被判今天处理")
        self.assertTrue(all(row["late"] or row["missing"] for row in graded))

    def test_missing_dates_get_date_action(self):
        item = {"sku": "X", "name": "某商品", "orders": 3, "late": 0, "missing": 2,
                "max_days_late": 0, "thin": False}
        graded = feishu_daily.rule_grade([item])[0]
        self.assertIn("送达日期", graded["action"])

    def test_ai_grading_accepted(self):
        rows = [{"sku": item["sku"], "urgency": "week", "why": "先确认是不是偶发", "action": "补齐送达日期"}
                for item in self.items]
        graded = feishu_daily.grade(self.store, fake_planner(rows))
        self.assertEqual(graded["mode"], "ai")
        self.assertEqual(len(graded["items"]), len(self.items))

    def test_ai_grading_rejects_numbers(self):
        rows = [{"sku": item["sku"], "urgency": "now", "why": "晚了 28 天", "action": "去追"} for item in self.items]
        graded = feishu_daily.grade(self.store, fake_planner(rows))
        self.assertEqual(graded["mode"], "fallback")

    def test_ai_grading_rejects_unknown_sku(self):
        rows = [{"sku": "NOT-A-SKU", "urgency": "now", "why": "x", "action": "y"} for _ in self.items]
        self.assertEqual(feishu_daily.grade(self.store, fake_planner(rows))["mode"], "fallback")

    def test_ai_grading_rejects_thin_as_today(self):
        items = [{**item, "thin": True} for item in self.items]
        rows = [{"sku": item["sku"], "urgency": "now", "why": "先追", "action": "去追"} for item in items]
        with mock.patch.object(feishu_daily, "facts", return_value=items):
            graded = feishu_daily.grade(self.store, fake_planner(rows))
        self.assertEqual(graded["mode"], "fallback")

    def test_ai_grading_rejects_wrong_count(self):
        rows = [{"sku": self.items[0]["sku"], "urgency": "now", "why": "先追", "action": "去追"}]
        self.assertEqual(feishu_daily.grade(self.store, fake_planner(rows))["mode"], "fallback")

    def test_scripted_planner_is_valid(self):
        graded = feishu_daily.grade(self.store, feishu_daily.scripted_planner(), mode="demo")
        self.assertEqual(graded["mode"], "demo")

    def test_card_labels_who_graded(self):
        rows = [{"sku": item["sku"], "urgency": "week", "why": "先确认是不是偶发", "action": "补齐送达日期"}
                for item in self.items]
        text = feishu_daily.preview(feishu_daily.build_card(self.store, planner=fake_planner(rows)))
        self.assertIn("由助手按严重程度分级", text)
        fallback_text = feishu_daily.preview(feishu_daily.build_card(
            self.store, planner=fake_planner([])))
        self.assertIn("退回规则排序", fallback_text)

    def test_send_requires_webhook(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(feishu_daily.WEBHOOK_ENV, None)
            with self.assertRaises(SystemExit):
                with mock.patch("sys.argv", ["feishu", "--send", "--grade", "rule"]):
                    feishu_daily.main()

    def test_send_posts_json(self):
        card = feishu_daily.build_card(self.store)
        reply = mock.MagicMock()
        reply.__enter__.return_value.read.return_value = json.dumps({"code": 0}).encode()
        with mock.patch("urllib.request.urlopen", return_value=reply) as opener:
            self.assertTrue(feishu_daily.send(card, "https://example.invalid/hook"))
        sent = opener.call_args[0][0]
        self.assertEqual(sent.get_header("Content-type"), "application/json; charset=utf-8")

    def test_deadline_wording(self):
        card = feishu_daily.build_card(self.store, today=date(2026, 12, 5))
        text = feishu_daily.preview(card)
        self.assertIn("12 月 5 日", text)


if __name__ == "__main__":
    unittest.main()
