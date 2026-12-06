"""Conditional, single-warehouse capacity preview. No platform policy thresholds."""
from datetime import datetime
import hashlib
import json
from .contracts import InputError


def instant(value):
    try:
        result = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if result.tzinfo is None:
            raise ValueError()
        return result
    except (ValueError, TypeError, AttributeError):
        raise InputError('时间必须包含时区。') from None


def count(value):
    if type(value) is not int or value < 0:
        raise InputError('件数必须为非负整数；缺值不能填零。')
    return value


def evaluate(request):
    if not isinstance(request, dict):
        raise InputError('需要结构化输入。')
    orders, warehouse, plan = request['orders'], request['warehouse'], request['plan']
    cutoff = instant(plan['cutoff']) if plan.get('cutoff') is not None else None
    as_of = instant(plan['as_of'])
    if cutoff is not None and cutoff <= as_of:
        raise InputError('交接时间必须晚于检查时间。')
    if not isinstance(orders, list) or not isinstance(warehouse, list):
        raise InputError('订单与仓库记录必须为数组。')
    issues, demand, seen = [], {}, set()
    pending = {'AWAITING_SHIPMENT', 'AWAITING_COLLECTION'}
    excluded = {'UNPAID', 'CANCELLED', 'IN_TRANSIT', 'DELIVERED', 'COMPLETED'}
    for row in orders:
        key = (row['order_id'], row['line_item_id'])
        if key in seen:
            raise InputError('订单行重复。')
        seen.add(key)
        if row.get('warehouse_id') != plan['warehouse_id']:
            issues.append('订单仓库未匹配，不能确认完整负荷。')
            continue
        status = row['status']
        if status not in pending | excluded:
            issues.append('存在未知或待确认订单状态：' + str(status))
        if status in pending:
            sku = row['sku_id']
            demand[sku] = demand.get(sku, 0) + count(row['quantity'])
    index = {}
    for row in warehouse:
        if row['warehouse_id'] != plan['warehouse_id']:
            continue
        if row['sku_id'] in index:
            raise InputError('同仓 SKU 库存重复。')
        index[row['sku_id']] = row
    extra = plan['additional_units']
    if not isinstance(extra, dict) or not extra:
        raise InputError('请填写各 SKU 预计新增件数。')
    if plan.get('coverage_confirmed') is not True:
        issues.append('待发订单覆盖范围尚未确认。')
    capacity = count(plan['capacity_units']) if plan.get('capacity_units') is not None else None
    if cutoff is None:
        issues.append('缺少本仓交接时间。')
    if capacity is None:
        issues.append('缺少仓库确认的窗口总处理量。')
    total = sum(demand.values())
    results = []
    for sku in sorted(set(demand) | set(extra)):
        added = count(extra.get(sku, 0))
        backlog = demand.get(sku, 0)
        stock = index.get(sku)
        remaining = None
        if stock is None:
            issues.append(f'{sku} 缺少仓库库存。')
        else:
            # Gross sellable stock, including stock reserved for current pending orders.
            remaining = count(stock['stock_units_including_reserved']) - backlog
            if instant(stock['confirmed_at']) != as_of:
                issues.append(f'{sku} 库存与检查快照时间不一致，需人工重确认。')
        results.append({'sku_id': sku, 'backlog_units': backlog, 'additional_units': added,
                        'stock_headroom_units': remaining,
                        'stock_shortfall_units': None if remaining is None else max(0, added - remaining)})
    headroom = None if capacity is None or cutoff is None else capacity - total
    capacity_shortfall = None if headroom is None else max(0, sum(extra.values()) - headroom)
    shortage = bool(capacity_shortfall) or any(r['stock_shortfall_units'] for r in results)
    diagnosis = 'insufficient_evidence' if issues else 'reduce_or_reschedule' if shortage else 'fits_scenario'
    digest = hashlib.sha256(json.dumps(request, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    return {'rule_version': 'readiness-preview-v1', 'tool_status': 'success',
            'evidence_status': 'incomplete' if issues else 'scenario_complete',
            'diagnosis': diagnosis, 'issues': sorted(set(issues)), 'skus': results,
            'pending_units': total,
            'capacity_headroom_units': headroom, 'capacity_shortfall_units': capacity_shortfall,
            'source': request.get('source', 'user_snapshot'), 'input_sha256': digest,
            'input_snapshot': request,
            'limits': '单仓、同一交接窗口、按件测算；可处理量由仓库确认，新增件数为卖家假设。未评估利润、平台 SLA 或活动收益。'}
