import unittest

from backend.olist_store import load_store
from backend.store_triage import triage


class StoreTriageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = triage(load_store())

    def test_summary_counts_match_orders(self):
        stats = self.report["summary"]
        self.assertEqual(stats["orders"], 224)
        self.assertEqual(stats["comparable"], 220)
        self.assertEqual(stats["late"], 6)
        self.assertEqual(stats["missing"], 4)
        self.assertEqual(stats["comparable"] + stats["missing"], stats["orders"])

    def test_p1_covers_every_product_with_a_late_order(self):
        stats = self.report["summary"]
        p1 = [row for row in self.report["todos"] if row["priority"] == "P1"]
        self.assertEqual(len(p1), stats["p1"])
        self.assertEqual(len(p1), stats["skus_with_late"])
        self.assertEqual(sum(row["late"] for row in p1), stats["late"])
        self.assertTrue(all(row["late"] > 0 for row in p1))

    def test_todos_are_sorted_by_money_at_risk(self):
        """最坏情况是全退，所以先按涉及金额排，再看晚到笔数。"""
        keys = [(-row["amount"], -row["late"]) for row in self.report["todos"]]
        self.assertEqual(keys, sorted(keys))
        self.assertTrue(all(row["amount"] > 0 for row in self.report["todos"]))

    def test_thin_sample_is_flagged(self):
        thin = [row for row in self.report["todos"] if row["thin"]]
        self.assertTrue(thin, "样本不足的待办需要有标记")
        self.assertTrue(all(0 < row["comparable"] < 5 for row in thin))
        self.assertFalse(any(row["thin"] for row in self.report["todos"] if row["comparable"] >= 5))

    def test_limits_name_missing_fields(self):
        text = " ".join(self.report["limits"])
        self.assertIn("广告花费", text)
        self.assertIn("曝光", text)


if __name__ == "__main__":
    unittest.main()
