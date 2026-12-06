"""Build the TRUE MARGIN demo snapshot from Olist CSVs."""
import argparse
import csv
import hashlib
import json
from decimal import Decimal
from pathlib import Path

SELLER = '955fee9216a65b617aa5c0531780ce60'
START = '2018-08-01'
END = '2018-08-07'
HISTORY_START = '2018-06-01'
HISTORY_END = '2018-08-31'
EVENT_ORDER_PREFIX = '8c077233'
SOURCE = 'https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce'
HASHES = {
    'orders': '8df58ef3d2d7e9944010f7beecd9b75367f5588ec6e3c91cec19ae3345ef9ecf',
    'order_items': '0bc4d068c4fe38cbb01bd90e8746e3c613fe7b4baef75fab7b0e329701c3e279',
    'products': '3e6569628a17fbc75fd206ee357b59e20364b9afa90f5b6cd5b4d624c58aa9cc',
    'order_payments': '4f713964f2815dbbaa40b9488268c55aac3627bfce5aa96cf58d1f3616de3cc0',
    'order_reviews': '012b61c7593e34f51fa614efdf802b9c7056ce6aae5307ddb93236e7cfc797d7',
}
REVIEW_NOTES = {
    'b0dd685689ac81ab4c5fddc3d4e1e07d': ('少件', '买家称买了两件，收到一件，正在等补寄或回复。'),
    'd100adcddcef25bfa83bb819d562211c': ('少件', '买家报告订单里少了一件商品。'),
    'f5e58f641f22f422a0f0abf47321e722': ('破损', '买家称收到损坏商品，并对投诉处理表示不满。'),
    '2b22e145b387bcfa47c3086c47eee536': ('破损', '买家报告商品破损，外箱看起来像被反复打开过。'),
    '9d62041f4ef5fe84c3974c07f272ea50': ('缺配件', '买家表示认可店家，但收到的商品少了固定夹。'),
    '27cefd189ac0c1aea90f6913beb4726f': ('正向对照', '买家称包裹提前送达，收到的东西与订单相符。'),
}


def read_rows(directory, stem):
    path = directory / f'olist_{stem}_dataset.csv'
    if hashlib.sha256(path.read_bytes()).hexdigest() != HASHES[stem]:
        raise ValueError(f'Unexpected source version: {path.name}')
    with path.open(encoding='utf-8-sig', newline='') as file:
        yield from csv.DictReader(file)


def build(directory):
    orders = {row['order_id']: row for row in read_rows(directory, 'orders')
              if HISTORY_START <= row['order_purchase_timestamp'][:10] <= HISTORY_END}
    period_items = [row for row in read_rows(directory, 'order_items') if row['order_id'] in orders]
    seller_items = [row for row in period_items if row['seller_id'] == SELLER]
    other_orders = {item['order_id'] for item in period_items if item['seller_id'] != SELLER}
    mixed = {item['order_id'] for item in seller_items} & other_orders
    seller_items = [item for item in seller_items if item['order_id'] not in mixed]
    product_ids = sorted({item['product_id'] for item in seller_items})
    categories = {row['product_id']: row['product_category_name'] for row in read_rows(directory, 'products')
                  if row['product_id'] in product_ids}
    if set(categories) != set(product_ids):
        raise ValueError('Missing product rows')
    replay_products = sorted({item['product_id'] for item in seller_items
                              if START <= orders[item['order_id']]['order_purchase_timestamp'][:10] <= END})
    alias_order = replay_products + sorted(set(product_ids) - set(replay_products))
    skus = {product_id: f'OL-{index:02}' for index, product_id in enumerate(alias_order, 1)}
    out = {}
    keys = set()
    for item in seller_items:
        order_id = item['order_id']
        key = (order_id, item['order_item_id'])
        if key in keys:
            raise ValueError(f'Duplicate order item: {key}')
        keys.add(key)
        order = orders[order_id]
        if order_id not in out:
            out[order_id] = {
                'order_id': order_id, 'purchased_at': order['order_purchase_timestamp'],
                'approved_at': order['order_approved_at'] or None,
                'carrier_handoff_at': order['order_delivered_carrier_date'] or None,
                'delivered_at': order['order_delivered_customer_date'] or None,
                'estimated_delivery_at': order['order_estimated_delivery_date'] or None,
                'historical_status': order['order_status'], 'items': [], 'reviews': [],
            }
        out[order_id]['items'].append({
            'line_item_id': item['order_item_id'], 'sku_id': skus[item['product_id']],
            'item_price_brl': item['price'], 'freight_value_brl': item['freight_value'],
            'shipping_limit_at': item['shipping_limit_date'] or None,
        })
    payments = {}
    for row in read_rows(directory, 'order_payments'):
        if row['order_id'] in out:
            order_id = row['order_id']
            payments.setdefault(order_id, []).append(Decimal(row['payment_value']))
    for order_id, order in out.items():
        entries = payments.get(order_id, [])
        order['payment_brl'] = str(sum(entries)) if entries else None
        order['payment_entries'] = len(entries)
    for row in read_rows(directory, 'order_reviews'):
        if row['order_id'] not in out:
            continue
        review = {
            'review_id': row['review_id'], 'score': int(row['review_score']),
            'answered_at': row['review_answer_timestamp'] or None,
            'has_text': bool(row['review_comment_title'].strip() or row['review_comment_message'].strip()),
        }
        if row['review_id'] in REVIEW_NOTES:
            review['topic'], review['summary_zh'] = REVIEW_NOTES[row['review_id']]
        out[row['order_id']]['reviews'].append(review)
    event, = (order for order in out.values() if order['order_id'].startswith(EVENT_ORDER_PREFIX))
    return {
        'name': 'Olist 虚拟小店', 'country': '巴西', 'currency': 'BRL',
        'source_url': SOURCE, 'source_license': 'CC BY-NC-SA 4.0',
        'seller_id': SELLER, 'date_start': START, 'date_end': END, 'source_sha256': HASHES,
        'history_start': HISTORY_START, 'history_end': HISTORY_END, 'mixed_orders_excluded': len(mixed),
        'products': [{'sku_id': skus[product_id], 'source_product_id': product_id,
                      'category': categories[product_id]} for product_id in product_ids],
        'orders': sorted(out.values(), key=lambda order: (order['purchased_at'], order['order_id'])),
        'replay_order_id': event['order_id'],
    }


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    args.output.write_text(json.dumps(build(args.directory), ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
