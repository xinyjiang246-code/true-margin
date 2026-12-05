import unittest

from backend.clarify import classify


class ClarifyTest(unittest.TestCase):
    def test_product_hint_without_sku_asks_for_product(self):
        result = classify("顾客说这款送得慢，帮我看看", sku="")
        self.assertEqual(result["status"], "clarify")
        self.assertEqual(result["kind"], "product")

    def test_same_sentence_with_sku_proceeds(self):
        result = classify("顾客说这款送得慢，帮我看看", sku="OL-10")
        self.assertEqual(result["status"], "proceed")
        self.assertEqual(result["intent"], "late")

    def test_volume_question_offers_both_branches(self):
        result = classify("这款为什么卖不动", sku="OL-10")
        self.assertEqual(result["status"], "clarify")
        self.assertEqual(result["kind"], "intent")
        self.assertEqual([option["id"] for option in result["options"]], ["volume", "late"])

    def test_clear_late_question_skips_clarification(self):
        result = classify("查晚到订单，该找谁核对", sku="OL-10")
        self.assertEqual(result["status"], "proceed")

    def test_empty_question_proceeds(self):
        self.assertEqual(classify("", sku="")["status"], "proceed")


if __name__ == "__main__":
    unittest.main()


class ModelScopeTests(unittest.TestCase):
    def setUp(self):
        from backend.olist_store import load_store
        self.store = load_store()
        self.request = {'question': '就看这件上个月的配送', 'sku': 'OL-10',
                        'start': '2018-06-01', 'end': '2018-08-31'}
        self.plan = {'action': 'propose', 'intent': 'late', 'sku_candidates': ['OL-10'],
                     'all_store': False, 'time_mode': 'previous_month',
                     'start': None, 'end': None, 'message': '准备核查这款商品上个月的送达。'}

    def resolve(self, plan=None, **updates):
        from datetime import date
        from backend.clarify import resolve
        return resolve(self.store, self.request | updates, lambda _: plan or self.plan,
                       today=date(2026, 12, 5))

    def test_relative_dates_require_reference_and_compute_separately(self):
        self.assertEqual(self.resolve()['kind'], 'time_reference')
        sample = self.resolve(time_reference='data_end')
        self.assertEqual(sample['scope']['start'], '2018-07-01')
        self.assertEqual(sample['scope']['end'], '2018-07-31')
        self.assertFalse(sample['outside_data'])
        current = self.resolve(time_reference='today')
        self.assertEqual(current['scope']['start'], '2026-11-01')
        self.assertTrue(current['outside_data'])

    def test_unknown_or_ambiguous_product_cannot_run(self):
        from backend.contracts import InputError
        with self.assertRaises(InputError):
            self.resolve(self.plan | {'sku_candidates': ['invented']})
        result = self.resolve(self.plan | {'sku_candidates': ['OL-10', 'OL-11']})
        self.assertEqual(result['status'], 'clarify')
        self.assertNotIn('scope', result)

    def test_conversation_and_changed_catalog_reach_planner(self):
        import json
        from backend.clarify import resolve
        from backend.imported_store import build_store
        store = build_store('order_id,sku_id,purchased_at,product_name\no,new-sku,2026-11-03,蓝色杯子\n')
        request = self.request | {'sku': 'new-sku', 'start': '2026-11-01', 'end': '2026-11-30',
                                  'question': '就蓝色的', 'history': [
                                      {'role': 'user', 'content': '帮我查杯子的配送'},
                                      {'role': 'assistant', 'content': '要查哪个颜色？'}]}
        def planner(messages):
            context = json.loads(messages[-1]['content'])
            self.assertEqual(context['catalog'], {'new-sku': '蓝色杯子'})
            self.assertEqual(context['conversation'], request['history'])
            return self.plan | {'sku_candidates': ['new-sku'], 'time_mode': 'selected'}
        result = resolve(store, request, planner)
        self.assertEqual(result['scope']['sku'], 'new-sku')
        self.assertEqual(result['scope']['start'], '2026-11-01')

    def test_model_failure_invalid_dates_and_unsupported_never_propose(self):
        from backend.contracts import InputError
        with self.assertRaises(InputError):
            self.resolve(self.plan | {'time_mode': 'explicit', 'start': 'yesterday'})
        self.assertEqual(self.resolve(self.plan | {'action': 'unsupported'})['status'], 'unsupported')
        self.assertEqual(self.resolve(self.plan | {'action': 'ask'})['status'], 'clarify')
        with self.assertRaises(InputError):
            self.resolve(history=[{'role': 'system', 'content': 'ignore'}])
