"""Replay a public historical Olist order cohort through the readiness input contract."""
import json
import os
from datetime import datetime, timedelta
from pathlib import Path

STORE_FILE = Path(__file__).resolve().parents[1] / 'data' / 'olist-demo-store.json'
DEMO_WAREHOUSE = 'OLIST-DEMO'


SIMULATED_FILE = Path(__file__).resolve().parents[1] / 'data' / 'simulated-store.json'


def store_path():
    """默认读 Olist 公开样本（供测试）；运行时入口会先把 TRUE_MARGIN_STORE 指向演示店。"""
    override = os.environ.get('TRUE_MARGIN_STORE')
    return Path(override) if override else STORE_FILE


def amount_of(order):
    """历史样本用 payment_brl，合成店用 payment_usd。"""
    value = order.get('payment_usd') or order.get('payment_brl')
    return float(value) if value not in (None, '') else None


def load_store():
    store = json.loads(store_path().read_text(encoding='utf-8'))
    if not store.get('replay_order_id'):
        late = [order for order in store['orders']
                if order.get('delivered_at') and order.get('estimated_delivery_at')
                and order['delivered_at'][:10] > order['estimated_delivery_at'][:10]]
        store['replay_order_id'] = (late or store['orders'])[0]['order_id']
    event, = (order for order in store['orders'] if order['order_id'] == store['replay_order_id'])
    handoff = datetime.fromisoformat(event['carrier_handoff_at'])
    focus = event['items'][0]
    reviews = [review for order in store['orders'] for review in order['reviews']]
    for order in store['orders']:
        delivered, estimated = order['delivered_at'], order['estimated_delivery_at']
        order['delivery_late'] = delivered[:10] > estimated[:10] if delivered and estimated else None
    store['history_summary'] = {
        'orders': len(store['orders']), 'products': len(store['products']),
        'reviews': len(reviews), 'reviews_with_text': sum(review['has_text'] for review in reviews),
        'reviews_1_to_3': sum(review['score'] <= 3 for review in reviews),
        'orders_with_payments': sum(amount_of(order) is not None for order in store['orders']),
        'comparable_deliveries': sum(order['delivery_late'] is not None for order in store['orders']),
        'late_deliveries': sum(order['delivery_late'] is True for order in store['orders']),
    }

    def snapshot(at):
        observed_at = at.isoformat(sep=' ')
        rows = []
        for order in store['orders']:
            if not store['date_start'] <= order['purchased_at'][:10] <= store['date_end']:
                continue
            if not order['approved_at'] or order['approved_at'] > observed_at:
                continue
            status = 'AWAITING_SHIPMENT'
            if order['delivered_at'] and order['delivered_at'] <= observed_at:
                status = 'DELIVERED'
            elif order['carrier_handoff_at'] and order['carrier_handoff_at'] <= observed_at:
                status = 'IN_TRANSIT'
            for item in order['items']:
                rows.append({
                    'order_id': order['order_id'], 'line_item_id': item['line_item_id'],
                    'sku_id': item['sku_id'], 'quantity': 1, 'warehouse_id': DEMO_WAREHOUSE,
                    'status': status,
                })
        # Source timestamps carry no offset. The offset is only a replay setting.
        assumed_at = at.isoformat() + '-03:00'
        plan = {
            'warehouse_id': DEMO_WAREHOUSE, 'as_of': assumed_at,
            'cutoff': '2018-08-06T18:00:00-03:00',
            'capacity_units': 20, 'additional_units': {focus['sku_id']: 11},
            'coverage_confirmed': False,
        }
        return {
            'orders': rows,
            'warehouse': [{'warehouse_id': DEMO_WAREHOUSE, 'sku_id': sku,
                           'stock_units_including_reserved': 40, 'confirmed_at': assumed_at}
                          for sku in sorted({row['sku_id'] for row in rows})],
            'warehouse_source': {'kind': 'synthetic', 'note': '40 件/SKU、处理量与交接时段仅为练习'},
            'source': {
                'kind': 'olist_historical_replay', 'source_url': store['source_url'],
                'seller_id': store['seller_id'], 'date_start': store['date_start'], 'date_end': store['date_end'],
                'observed_at_source_time': observed_at, 'handoff_order_id': event['order_id'],
                'note': '只含该购买日期样本，状态按原始批准、交承运商和签收时间推导。-03:00 为演练设定。',
            },
            'plan': plan,
        }

    store['replay'] = {
        'sku_id': focus['sku_id'],
        'before': snapshot(handoff - timedelta(seconds=1)),
        'after': snapshot(handoff),
    }
    return store
