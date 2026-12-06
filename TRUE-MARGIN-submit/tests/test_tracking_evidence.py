import unittest

from backend.olist_store import load_store
from backend.store_investigation import investigate_store
from backend.tracking_evidence import local_extractor, prepare_tracking


class TrackingEvidenceTests(unittest.TestCase):
    def setUp(self):
        result = investigate_store(load_store(), {"sku": "OL-10"})
        self.order = result["late_orders"][1]
        self.link = f"订单号：{self.order['order_id']}"
        self.scan = "2018-07-30 15:30:00 承运商首次扫描（演示记录）"

    def test_draft_preserves_verbatim_source_and_confirm_revalidates(self):
        source = f"{self.link}\n{self.scan}"
        draft = prepare_tracking(source, self.order, local_extractor)
        self.assertEqual(draft["status"], "ready")
        self.assertEqual(draft["quote"], self.scan)
        self.assertEqual(draft["order_quote"], self.link)
        self.assertEqual(draft["observed_at"], "2018-07-30T15:30:00")
        self.assertEqual(prepare_tracking(source, self.order, quote=draft["quote"]), draft)
        self.assertEqual(prepare_tracking(source, self.order, quote="模型编写的事件")["status"],
                         "unsupported_extraction")

    def test_wrong_order_and_label_only_never_enter_extraction(self):
        def must_not_call(_):
            self.fail("The invalid source should be rejected before model extraction.")
        mismatch = prepare_tracking(f"订单号：other-order\n{self.scan}", self.order, must_not_call)
        self.assertEqual(mismatch["status"], "order_mismatch")
        label = prepare_tracking(f"{self.link}\n2018-07-30 15:30:00 电子面单已创建，等待揽收",
                                 self.order, must_not_call)
        self.assertEqual(label["status"], "label_only")

    def test_ambiguous_and_out_of_range_events_do_not_create_a_draft(self):
        later = prepare_tracking(f"{self.link}\n2018-08-30 15:30:00 已揽收", self.order, local_extractor)
        self.assertEqual(later["status"], "time_out_of_range")
        ambiguous = prepare_tracking(f"{self.link}\n{self.scan}\n2018-07-30 15:41:00 已揽收",
                                     self.order, local_extractor)
        self.assertEqual(ambiguous["status"], "ambiguous_event")

    def test_model_selects_earliest_acceptance_and_confirmation_revalidates(self):
        later = '2018-07-30 16:00:00 picked up by carrier'
        source = f'{self.link}\n{later}\n2018-07-30 14:00:00 label created\n{self.scan}\n2018-07-31 09:00:00 到达网点'
        draft = prepare_tracking(source, self.order, lambda _: {'quote': self.scan})
        self.assertEqual(draft['status'], 'ready')
        self.assertEqual(prepare_tracking(source, self.order, quote=draft['quote']), draft)
        self.assertEqual(prepare_tracking(source, self.order, lambda _: {'quote': later})['status'],
                         'ambiguous_event')
        self.assertEqual(prepare_tracking(source, self.order, local_extractor)['status'], 'ambiguous_event')

    def test_model_cannot_promote_depot_arrival_or_skip_uncertain_earlier_event(self):
        depot = '2018-07-30 15:30:00 包裹已到达网点'
        source = f'{self.link}\n{depot}\n{self.scan}'
        self.assertEqual(prepare_tracking(source, self.order, lambda _: {'quote': depot})['status'],
                         'unsupported_extraction')
        uncertain = f'{self.link}\n{self.scan}\n时间不明 承运商已接收'
        self.assertEqual(prepare_tracking(uncertain, self.order, lambda _: {'quote': self.scan})['status'],
                         'ambiguous_event')
