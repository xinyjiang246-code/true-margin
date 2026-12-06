"""Read one authorized TikTok Shop order. Credentials stay on the server."""
import hashlib
import hmac
import json
import os
import time
from datetime import datetime, timezone
from threading import Lock
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .contracts import InputError

PATH = '/order/202309/orders'
KEYS = ('TTS_APP_KEY', 'TTS_APP_SECRET', 'TTS_ACCESS_TOKEN', 'TTS_SHOP_CIPHER', 'TTS_MARKET')
TIME_FIELDS = ('rts_sla_time', 'tts_sla_time', 'shipping_due_time', 'collection_due_time', 'update_time')
TOKEN_LOCK = Lock()


def configured():
    return all(os.environ.get(key) for key in KEYS)


def sign(path, params, body, secret):
    value = path + ''.join(k + str(params[k]) for k in sorted(params) if k not in {'sign', 'access_token'}) + body
    return hmac.new(secret.encode(), (secret + value + secret).encode(), hashlib.sha256).hexdigest()


def read_json(request):
    try:
        with urlopen(request, timeout=20) as response:
            payload = json.load(response)
    except HTTPError as error:
        raise InputError(f'平台接口返回 HTTP {error.code}。请核对应用授权和接口配置。') from None
    except (URLError, TimeoutError, ValueError):
        raise InputError('平台请求失败，请检查网络和接口响应。') from None
    if not isinstance(payload, dict):
        raise InputError('平台响应格式无效。')
    return payload


def refresh(expired_token):
    with TOKEN_LOCK:
        if os.environ['TTS_ACCESS_TOKEN'] != expired_token:
            return os.environ['TTS_ACCESS_TOKEN']
        refresh_token = os.environ.get('TTS_REFRESH_TOKEN')
        if not refresh_token:
            raise InputError('卖家 access token 已过期。请更新本机凭证或配置 TTS_REFRESH_TOKEN。')
        params = {'app_key': os.environ['TTS_APP_KEY'], 'app_secret': os.environ['TTS_APP_SECRET'],
                  'refresh_token': refresh_token, 'grant_type': 'refresh_token'}
        reply = read_json(Request('https://auth.tiktok-shops.com/api/v2/token/refresh?' + urlencode(params)))
        data = reply.get('data')
        if reply.get('code') != 0 or not isinstance(data, dict) or data.get('user_type') != 0:
            raise InputError('卖家令牌刷新失败，请重新获取开发店授权。')
        access, renewed = data.get('access_token'), data.get('refresh_token')
        if not isinstance(access, str) or not access or not isinstance(renewed, str) or not renewed:
            raise InputError('令牌刷新响应不完整，请更新本机凭证。')
        os.environ.update(TTS_ACCESS_TOKEN=access, TTS_REFRESH_TOKEN=renewed)
        return access


def order_detail(order_id, token):
    params = {'app_key': os.environ['TTS_APP_KEY'], 'shop_cipher': os.environ['TTS_SHOP_CIPHER'],
              'timestamp': int(time.time()), 'ids': order_id}
    params['sign'] = sign(PATH, params, '', os.environ['TTS_APP_SECRET'])
    return read_json(Request('https://open-api.tiktokglobalshop.com' + PATH + '?' + urlencode(params),
                             headers={'x-tts-access-token': token}, method='GET'))


def sync(order_id=None):
    if not configured():
        raise InputError('开发店未连接。请在服务端配置 TTS_APP_KEY / TTS_APP_SECRET / TTS_ACCESS_TOKEN / TTS_SHOP_CIPHER / TTS_MARKET。')
    if not isinstance(order_id, str) or not order_id.isascii() or not order_id.isdecimal() or len(order_id) > 32:
        raise InputError('请输入一笔开发店订单的数字 ID。')
    token = os.environ['TTS_ACCESS_TOKEN']
    payload = order_detail(order_id, token)
    if payload.get('code') == 105002:
        payload = order_detail(order_id, refresh(token))
    if payload.get('code') != 0:
        code = payload.get('code')
        raise InputError(f'平台拒绝订单查询，错误码：{code if type(code) is int else "未知"}。')
    data = payload.get('data')
    orders = data.get('orders') if isinstance(data, dict) else None
    if not isinstance(orders, list) or len(orders) != 1 or not isinstance(orders[0], dict) or orders[0].get('id') != order_id:
        raise InputError('平台未返回这笔订单。请核对订单 ID 与授权店铺。')

    order = orders[0]
    status = order.get('status')
    items = order.get('line_items')
    if not isinstance(status, str) or not status or not isinstance(items, list) or not items:
        raise InputError('订单缺少可用状态或行项目。')
    rows, seen = [], set()
    missing = []
    for item in items:
        if not isinstance(item, dict) or any(not isinstance(item.get(key), str) or not item[key] for key in ('id', 'sku_id')):
            raise InputError('订单行缺少有效的行项目 ID 或 SKU。')
        if item['id'] in seen:
            raise InputError('平台返回重复订单行。')
        seen.add(item['id'])
        if item.get('combined_listing_skus') or item.get('sub_item_info'):
            raise InputError('首轮联调请使用普通 SKU 测试单，组合或子商品需要单独核对件数。')
        warehouse_id = item.get('warehouse_id') or order.get('warehouse_id')
        if not isinstance(warehouse_id, str) or not warehouse_id:
            warehouse_id = None
        rows.append({'order_id': order_id, 'line_item_id': item['id'], 'sku_id': item['sku_id'],
                     'sku_name': item.get('sku_name'), 'quantity': 1, 'status': status,
                     'warehouse_id': warehouse_id})
    if any(row['warehouse_id'] is None for row in rows):
        missing.append('warehouse_id')
    times = {key: order[key] for key in TIME_FIELDS if type(order.get(key)) is int and 0 < order[key] < 253402300800}
    if not {'rts_sla_time', 'shipping_due_time'}.intersection(times):
        missing.append('发货时限')
    if not {'tts_sla_time', 'collection_due_time'}.intersection(times):
        missing.append('揽收时限')
    return {'orders': rows, 'source': 'tiktok_api_order_detail', 'market': os.environ['TTS_MARKET'],
            'order_id': order_id, 'status': status, 'synced_at': int(time.time()),
            'request_id': payload.get('request_id'), 'platform_times': times,
            'platform_times_utc': {key: datetime.fromtimestamp(value, timezone.utc).isoformat()
                                   for key, value in times.items()},
            'missing_fields': missing}
