import unittest

from backend.contracts import InputError
from backend.olist_store import load_store
from backend.store_investigation import investigate_store

SCOPE = {"sku": "OL-10", "start": "2018-06-01", "end": "2018-08-31"}
RECEIPT = {"kind": "carrier_trace", "observed_at": "2018-07-30T15:30:00",
           "source": "粘贴的承运商轨迹", "origin": "demo"}


def late_order_id(report, days):
    return next(row["order_id"] for row in report["late_orders"] if row["days_late"] == days)


def by_order(report):
    return {item["order_id"]: item for item in report["cases"]}


class CaseLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.store = load_store()
        self.base = investigate_store(self.store, dict(SCOPE))
        self.short = late_order_id(self.base, 4)
        self.long = late_order_id(self.base, 28)

    def test_every_late_order_starts_at_collect(self):
        self.assertEqual(self.base["case_counts"], {"collect": 2, "review": 0, "closed": 0})
        for item in self.base["cases"]:
            self.assertEqual(item["stage"], "collect")
            self.assertEqual(item["reached"], 1)
            self.assertEqual(item["owner"], "你")
            self.assertEqual(item["received"], 0)
            # 每单只问它真正缺的那几份：晚 28 天要轨迹加首扫，晚 4 天只要首扫。
            self.assertIn(item["total"], (1, 2))
            self.assertIn("凭证", item["next"])

    def test_supplement_moves_only_that_order_to_review(self):
        after = investigate_store(self.store, dict(SCOPE, supplement=dict(RECEIPT, order_id=self.short)))
        cases = by_order(after)
        self.assertEqual(cases[self.short]["stage"], "review")
        self.assertEqual(cases[self.short]["reached"], 2)
        self.assertEqual(cases[self.short]["received"], 1)
        self.assertEqual(cases[self.long]["stage"], "collect")
        self.assertEqual(after["case_counts"], {"collect": 1, "review": 1, "closed": 0})

    def test_receipt_keeps_received_state_without_resubmitting_supplement(self):
        receipt = dict(RECEIPT, order_id=self.short)
        after = investigate_store(self.store, dict(SCOPE, receipts=[receipt]))
        cases = by_order(after)
        self.assertEqual(cases[self.short]["stage"], "review")
        self.assertIsNone(after.get("supplement"))
        self.assertEqual(after["comparison"] if "comparison" in after else None, None)

    def test_closing_requires_a_received_receipt(self):
        with self.assertRaises(InputError) as caught:
            investigate_store(self.store, dict(SCOPE, closed_orders=[self.short]))
        self.assertIn("不能结案", str(caught.exception))

    def test_closed_order_leaves_the_open_set_but_keeps_history(self):
        after = investigate_store(self.store, dict(SCOPE, receipts=[dict(RECEIPT, order_id=self.short)],
                                                   closed_orders=[self.short]))
        cases = by_order(after)
        self.assertEqual(cases[self.short]["stage"], "closed")
        self.assertEqual(cases[self.short]["reached"], 4)
        self.assertEqual(cases[self.short]["received"], 1)
        self.assertEqual(cases[self.long]["stage"], "collect")
        self.assertEqual(after["case_counts"], {"collect": 1, "review": 0, "closed": 1})
        self.assertNotIn("case", after["late_orders"][0])
        self.assertEqual([row["days_late"] for row in after["late_orders"]],
                         [row["days_late"] for row in self.base["late_orders"]])
        self.assertEqual(after["summary"], self.base["summary"])

    def test_closing_record_from_another_scope_is_kept_but_does_not_touch_this_one(self):
        after = investigate_store(self.store, dict(SCOPE, receipts=[dict(RECEIPT, order_id=self.short)],
                                                    closed_orders=["not-an-order"]))
        self.assertEqual(after["case_counts"], {"collect": 1, "review": 1, "closed": 0})

    def test_receipts_must_be_a_bounded_list(self):
        with self.assertRaises(InputError):
            investigate_store(self.store, dict(SCOPE, receipts="nope"))
        with self.assertRaises(InputError):
            investigate_store(self.store, dict(SCOPE, receipts=[{"order_id": self.short}]))
        with self.assertRaises(InputError):
            investigate_store(self.store, dict(SCOPE, receipts=[dict(RECEIPT, order_id=self.short)] * 61))

    def test_receipt_time_must_sit_inside_the_order(self):
        with self.assertRaises(InputError):
            investigate_store(self.store, dict(SCOPE, receipts=[dict(RECEIPT, order_id=self.short,
                                                                     observed_at="2019-01-01T00:00:00")]))

    def test_receipt_for_an_order_outside_the_window_is_ignored_not_rejected(self):
        after = investigate_store(self.store, dict(SCOPE, receipts=[dict(RECEIPT, order_id="0" * 32)]))
        self.assertEqual(after["case_counts"], self.base["case_counts"])


if __name__ == "__main__":
    unittest.main()
