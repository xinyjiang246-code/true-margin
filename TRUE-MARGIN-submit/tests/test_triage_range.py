import json
import unittest
from pathlib import Path

from backend.contracts import InputError
from backend.store_triage import triage

STORE = json.loads((Path(__file__).resolve().parents[1] / "data" / "simulated-store.json")
                   .read_text(encoding="utf-8"))


def mini(orders):
    return {"name": "测试店", "currency": "USD", "history_start": "2026-06-01", "history_end": "2026-06-30",
            "products": [{"sku_id": "A", "name": "测试品"}], "orders": orders}


def order(order_id, purchased, delivered=None, estimated=None, handoff="2026-06-02 10:00:00", money="100"):
    return {"order_id": order_id, "purchased_at": purchased + " 10:00:00",
            "approved_at": purchased + " 11:00:00", "carrier_handoff_at": handoff,
            "delivered_at": delivered, "estimated_delivery_at": estimated,
            "payment_usd": money, "items": [{"sku_id": "A", "quantity": 1}]}


class TriageRangeTest(unittest.TestCase):
    def test_range_only_counts_orders_inside_the_window(self):
        day = "2026-07-02"
        expected = sum(1 for row in STORE["orders"] if row["purchased_at"][:10] == day)
        report = triage(STORE, start=day, end=day)
        self.assertGreater(expected, 0)
        self.assertEqual(report["summary"]["orders"], expected)
        self.assertEqual(report["range"]["start"], day)
        self.assertEqual(report["range"]["data_window"][1], STORE["history_end"][:10])

    def test_future_range_is_empty_but_says_where_data_ends(self):
        report = triage(STORE, start="2027-01-01", end="2027-01-31")
        self.assertEqual(report["summary"]["orders"], 0)
        self.assertEqual(report["todos"], [])
        self.assertEqual(report["range"]["data_window"][1], STORE["history_end"][:10])

    def test_reversed_dates_are_swapped_not_rejected(self):
        report = triage(STORE, start="2026-07-03", end="2026-07-02")
        self.assertEqual(report["range"]["start"], "2026-07-02")
        self.assertEqual(report["range"]["end"], "2026-07-03")

    def test_bad_date_is_a_400_style_error(self):
        with self.assertRaises(InputError):
            triage(STORE, start="7 月 2 号", end="2026-07-03")


class TriageNeedsTest(unittest.TestCase):
    def setUp(self):
        self.store = mini([
            order("L1", "2026-06-01", "2026-06-06", "2026-06-04"),   # 晚 2 天 → 只要首扫
            order("L2", "2026-06-02", "2026-06-20", "2026-06-05"),   # 晚 15 天 → 轨迹 + 首扫
            order("M1", "2026-06-03"),                                # 缺送达日期
            order("OK", "2026-06-04", "2026-06-06", "2026-06-06"),
        ])

    def test_actions_name_the_document_and_how_many(self):
        report = triage(self.store)
        row = report["todos"][0]
        counts = {item["kind"]: item["orders"] for item in row["needs"]}
        self.assertEqual(counts, {"first_scan": 2, "transport_history": 1})
        self.assertIn("承运商首扫 2 份", row["action"])
        self.assertIn("完整运输轨迹 1 份", row["action"])
        self.assertIn("缺送达日期", row["detail"])

    def test_receipts_move_orders_from_missing_to_awaiting(self):
        before = triage(self.store)["todos"][0]
        receipts = [{"order_id": "L1", "kind": "first_scan"}]
        after = triage(self.store, receipts=receipts)["todos"][0]
        self.assertEqual(after["awaiting"], before["awaiting"] + 1)
        self.assertIn("待核验", after["detail"])
        counts = {item["kind"]: item["orders"] for item in after["needs"]}
        self.assertEqual(counts.get("first_scan"), 1)


if __name__ == "__main__":
    unittest.main()
