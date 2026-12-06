"""卡片脚注必须能对上账：106 − 94 = 12，不是 43。"""
import json
import unittest
from pathlib import Path

from backend.activity_intent import answer, parse
from backend.activity_threshold import evaluate, scenario

ROOT = Path(__file__).resolve().parent.parent


class CardNoteTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        store = json.loads((ROOT / "data" / "simulated-store.json").read_text(encoding="utf-8"))
        cls.params = scenario(store, {"minutes_after": 180, "discount_after": 0.18, "packers": 1})
        cls.result = evaluate(dict(cls.params))
        cls.intent = parse("明天多播一小时，折扣再让三个点", cls.params, store)

    def test_gap_in_note_equals_need_minus_estimate(self):
        cards = answer(self.result, self.params, self.intent)["cards"]
        note = next(card["note"] for card in cards if card["key"] == "threshold")
        gap = self.result["break_even_total"] - round(self.result["planned_orders"])
        self.assertIn(f"差 {gap} 单", note)
        # 43 是追加时段那一小时要多卖的量，不能当成整场差额写在卡上。
        self.assertNotIn("多 43 单", note)

    def test_numbers_on_cards_are_the_same_three(self):
        cards = {card["key"]: card["value"] for card in answer(self.result, self.params, self.intent)["cards"]}
        self.assertEqual(cards["threshold"], f"{self.result['break_even_total']} 单")
        self.assertEqual(cards["capacity"], f"{self.result['capacity']:.0f} 单")
        self.assertEqual(cards["demand"], f"{self.result['planned_orders']:.0f} 单")


if __name__ == "__main__":
    unittest.main()
