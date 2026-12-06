import copy
import io
import json
import unittest
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch
from backend.readiness import evaluate
from backend.olist_store import load_store
from backend.contracts import InputError
from backend.tiktok_orders import KEYS, PATH, sign, sync


class ReadinessTests(unittest.TestCase):
    def setUp(self):
        self.data = {'source': {'kind':'synthetic'}, 'orders':[
            {'order_id':'o', 'line_item_id':'1', 'warehouse_id':'w', 'sku_id':'s', 'quantity':12, 'status':'AWAITING_SHIPMENT'}],
            'warehouse':[{'warehouse_id':'w','sku_id':'s','stock_units_including_reserved':40,'confirmed_at':'2026-12-03T09:00:00+08:00'}],
            'plan':{'warehouse_id':'w','as_of':'2026-12-03T09:00:00+08:00','cutoff':'2026-12-03T18:00:00+08:00','capacity_units':25,'additional_units':{'s':20},'coverage_confirmed':True}}

    def test_capacity_bottleneck_and_state_change(self):
        a = evaluate(self.data)
        self.assertEqual(a['capacity_shortfall_units'],7)
        self.data['orders'][0]['status']='IN_TRANSIT'
        b = evaluate(self.data)
        self.assertEqual(b['diagnosis'],'fits_scenario')
        self.assertNotEqual(a['input_sha256'],b['input_sha256'])

    def test_stock_bottleneck(self):
        self.data['warehouse'][0]['stock_units_including_reserved']=15
        self.assertEqual(evaluate(self.data)['skus'][0]['stock_shortfall_units'],17)

    def test_missing_and_unknown_not_safe(self):
        self.data['warehouse']=[]
        self.assertEqual(evaluate(self.data)['diagnosis'],'insufficient_evidence')
        self.data['orders'][0]['status']='ON_HOLD'
        self.assertTrue(any('ON_HOLD' in x for x in evaluate(self.data)['issues']))

    def test_missing_warehouse_capacity_and_cutoff_stay_unknown(self):
        self.data['plan'].update(capacity_units=None, cutoff=None)
        result = evaluate(self.data)
        self.assertEqual(result['diagnosis'], 'insufficient_evidence')
        self.assertEqual(result['pending_units'], 12)
        self.assertIsNone(result['capacity_shortfall_units'])
        self.assertEqual(len(result['issues']), 2)
        self.data['plan'].update(capacity_units=0, cutoff='2026-12-03T18:00:00+08:00')
        self.assertEqual(evaluate(self.data)['capacity_shortfall_units'], 32)

    def test_duplicate_rejected(self):
        self.data['orders'] *= 2
        with self.assertRaises(InputError): evaluate(self.data)

    def test_no_mutation_and_no_stale_approval(self):
        original=copy.deepcopy(self.data)
        evaluate(self.data)
        self.assertEqual(self.data, original)
        self.data['plan']['coverage_confirmed']=False
        self.assertEqual(evaluate(self.data)['diagnosis'],'insufficient_evidence')

    def test_unconfigured_never_calls_network(self):
        with patch.dict('os.environ',{},clear=True), patch('backend.tiktok_orders.urlopen') as network:
            with self.assertRaises(InputError): sync()
            network.assert_not_called()

    def test_order_detail_reads_only_requested_order_and_retains_evidence(self):
        env = {key: 'test-value' for key in KEYS}
        order = {'id': '123', 'status': 'AWAITING_COLLECTION', 'warehouse_id': 'WH',
                 'rts_sla_time': 1770000000, 'tts_sla_time': 1770000010,
                 'recipient_address': {'name': 'omit this'}, 'line_items': [
                     {'id': 'l1', 'sku_id': 's', 'sku_name': 'Test SKU',
                      'display_status': 'TO_SHIP', 'package_status': 'PROCESSING'}]}
        with patch.dict('os.environ', env, clear=True), patch('backend.tiktok_orders.urlopen') as network:
            network.return_value = io.StringIO(json.dumps({'code': 0, 'request_id': 'req', 'data': {'orders': [order]}}))
            result = sync('123')
            request = network.call_args.args[0]
        url = urlsplit(request.full_url)
        params = {key: value[0] for key, value in parse_qs(url.query).items()}
        self.assertEqual((request.method, url.path, params['ids']), ('GET', PATH, '123'))
        self.assertIsNone(request.data)
        self.assertEqual(params['sign'], sign(PATH, params, '', env['TTS_APP_SECRET']))
        self.assertEqual(result['orders'][0]['status'], 'AWAITING_COLLECTION')
        self.assertEqual(result['orders'][0]['quantity'], 1)
        self.assertEqual(result['platform_times']['tts_sla_time'], 1770000010)
        self.assertEqual(result['missing_fields'], [])
        self.assertNotIn('recipient_address', json.dumps(result))

    def test_order_detail_flags_missing_warehouse_and_rejects_wrong_order(self):
        env = {key: 'test-value' for key in KEYS}
        order = {'id': '123', 'status': 'IN_TRANSIT', 'line_items': [{'id': 'l1', 'sku_id': 's'}]}
        with patch.dict('os.environ', env, clear=True), patch('backend.tiktok_orders.urlopen') as network:
            def reply():
                return io.StringIO(json.dumps({'code': 0, 'data': {'orders': [order]}}))
            network.side_effect = lambda *args, **kwargs: reply()
            result = sync('123')
            self.assertIsNone(result['orders'][0]['warehouse_id'])
            self.assertIn('揽收时限', result['missing_fields'])
            with self.assertRaises(InputError):
                sync('456')

    def test_expired_order_token_refreshes_once_and_retries_read(self):
        env = {key: 'old' for key in KEYS} | {'TTS_REFRESH_TOKEN': 'refresh-old'}
        order = {'id': '123', 'status': 'IN_TRANSIT', 'line_items': [{'id': 'l1', 'sku_id': 's'}]}
        responses = [{'code': 105002},
                     {'code': 0, 'data': {'user_type': 0, 'access_token': 'new', 'refresh_token': 'refresh-new'}},
                     {'code': 0, 'data': {'orders': [order]}}]
        with patch.dict('os.environ', env, clear=True), patch('backend.tiktok_orders.urlopen') as network:
            network.side_effect = [io.StringIO(json.dumps(response)) for response in responses]
            self.assertEqual(sync('123')['status'], 'IN_TRANSIT')
            requests = [call.args[0] for call in network.call_args_list]
            self.assertEqual(urlsplit(requests[1].full_url).path, '/api/v2/token/refresh')
            self.assertEqual(dict(requests[2].header_items())['X-tts-access-token'], 'new')

    def test_olist_replay_changes_only_the_observed_handoff(self):
        store = load_store()
        before, after = (store['replay'][point] for point in ('before', 'after'))
        self.assertEqual(len(store['orders']), 224)
        self.assertEqual(len(store['products']), 61)
        self.assertEqual(sum(len(order['reviews']) for order in store['orders']), 223)
        self.assertEqual(before['warehouse_source']['kind'], 'synthetic')
        for snapshot in (before, after):
            snapshot['plan']['coverage_confirmed'] = True
            approved = {order['order_id'] for order in store['orders'] if order['approved_at']
                        and store['date_start'] <= order['purchased_at'][:10] <= store['date_end']
                        and order['approved_at'] <= snapshot['source']['observed_at_source_time']}
            self.assertEqual({row['order_id'] for row in snapshot['orders']}, approved)
        changes = [(old['order_id'], old['status'], new['status'])
                   for old, new in zip(before['orders'], after['orders'], strict=True) if old != new]
        self.assertEqual(changes, [(store['replay_order_id'], 'AWAITING_SHIPMENT', 'IN_TRANSIT')])
        self.assertEqual([evaluate(snapshot)['capacity_shortfall_units'] for snapshot in (before, after)], [1, 0])
