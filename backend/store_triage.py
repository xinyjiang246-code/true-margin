"""Store-wide triage: what needs a shop owner's attention across all products."""

from collections import defaultdict
from datetime import date, datetime

from .contracts import InputError
from .product_names import name_map

USABLE = 5  # 可比较订单少于 5 笔时，只算看到现象

KIND_LABEL = {"first_scan": "承运商首扫", "transport_history": "完整运输轨迹",
              "handoff_receipt": "仓库交接回执"}


def _required_kinds(order, days_late):
    """这一单真正要问的那几份东西：晚得少先要首扫，晚得久要轨迹，没交接时间先要回执。"""
    if not order.get("carrier_handoff_at"):
        return ["handoff_receipt"]
    if days_late is None:
        return ["first_scan"]
    if days_late > 14:
        return ["transport_history", "first_scan"]
    if days_late > 7:
        return ["first_scan", "transport_history"]
    return ["first_scan"]


def _days_late(order):
    delivered, estimated = order.get("delivered_at"), order.get("estimated_delivery_at")
    if not (delivered and estimated):
        return None
    try:
        return (date.fromisoformat(str(delivered)[:10]) - date.fromisoformat(str(estimated)[:10])).days
    except ValueError:
        return None


def _parse_day(value, label):
    if value in (None, ""):
        return None
    try:
        return datetime.strptime(str(value)[:10], "%Y-%m-%d").date().isoformat()
    except ValueError:
        raise InputError(f"{label}要用 2026-06-18 这样的日期。")


def _item_share(row, item):
    """整单实付摊到这一行商品：优先按行金额（单价×件数）占比，没有行金额就按件数占比。

    多 SKU 订单不能把整单 payment 记到每个 SKU 头上——那会把同一笔钱重复计进几款商品，
    待办按金额排序就失真了。分摊后同一单各 SKU 的金额之和仍等于整单实付。
    """
    items = row.get("items") or []

    def line_amount(entry):
        try:
            return float(entry.get("item_price_usd") or entry.get("item_price_brl") or 0) * \
                float(entry.get("quantity", 1) or 1)
        except (TypeError, ValueError):
            return 0.0

    def qty(entry):
        try:
            return float(entry.get("quantity", 1) or 1)
        except (TypeError, ValueError):
            return 1.0

    total = sum(line_amount(entry) for entry in items)
    if total > 0:
        return line_amount(item) / total
    count = sum(qty(entry) for entry in items) or 1.0
    return qty(item) / count


def triage(store, settled=(), receipts=(), start=None, end=None):
    """settled：已结案的订单号；receipts：已登记的凭证。

    起止日期只筛选「下单日」落在区间里的订单，默认是整份样本；
    允许选到未来日期，那时没有订单，返回全零并标明数据覆盖到哪天。
    """
    settled = set(settled)
    data_start = str(store["history_start"])[:10]
    data_end = str(store["history_end"])[:10]
    start = _parse_day(start, "起始日期") or data_start
    end = _parse_day(end, "结束日期") or data_end
    if start > end:
        start, end = end, start
    names = name_map(store["products"])
    rows = [row for row in store["orders"] if start <= str(row["purchased_at"])[:10] <= end]

    received = defaultdict(set)
    for item in receipts or ():
        if isinstance(item, dict) and item.get("order_id") and item.get("kind"):
            received[item["order_id"]].add(item["kind"])

    per = defaultdict(lambda: {"orders": 0, "comparable": 0, "late": 0, "missing": 0,
                               "amount": 0.0, "late_orders": [], "awaiting": 0})
    needs = defaultdict(lambda: defaultdict(int))
    for row in rows:
        delivered, estimated = row.get("delivered_at"), row.get("estimated_delivery_at")
        dated = bool(delivered and estimated)
        late = dated and str(delivered)[:10] > str(estimated)[:10]
        closed = row["order_id"] in settled
        for item in row["items"]:
            bucket = per[item["sku_id"]]
            bucket["orders"] += 1
            if dated:
                bucket["comparable"] += 1
            elif not closed:
                bucket["missing"] += 1
            if late and not closed:
                bucket["late"] += 1
                bucket["late_orders"].append(row["order_id"])
                try:
                    bucket["amount"] += float((row.get("payment_usd") or row.get("payment_brl")) or 0) \
                        * _item_share(row, item)
                except (TypeError, ValueError):
                    pass
                wanted = _required_kinds(row, _days_late(row))
                have = received.get(row["order_id"], set())
                lacking = [kind for kind in wanted if kind not in have]
                if not lacking:
                    bucket["awaiting"] += 1
                for kind in lacking:
                    needs[item["sku_id"]][kind] += 1

    products, todos = [], []
    for sku in sorted(per, key=lambda key: (names.get(key, key))):
        bucket = per[sku]
        detail_needs = [{"kind": kind, "label": KIND_LABEL.get(kind, kind), "orders": count}
                        for kind, count in sorted(needs[sku].items(), key=lambda pair: -pair[1])]
        item = {"sku": sku, "name": names.get(sku, sku), **bucket, "needs": detail_needs,
                "late_orders": sorted(set(bucket["late_orders"])),
                "thin": 0 < bucket["comparable"] < USABLE}
        products.append(item)
        if bucket["late"]:
            parts = [f"{bucket['late'] - bucket['awaiting']} 笔晚到没登记凭证"]
            if detail_needs:
                parts[0] += "（" + "、".join(f"{row['label']} {row['orders']}" for row in detail_needs) + "）"
            if bucket["awaiting"]:
                parts.append(f"{bucket['awaiting']} 笔凭证已收待核验")
            if bucket["missing"]:
                parts.append(f"{bucket['missing']} 笔缺送达日期")
            asks = "、".join(f"{row['label']} {row['orders']} 份" for row in detail_needs)
            actions = [f"向承运商要：{asks}"] if asks else []
            if bucket["awaiting"]:
                actions.append(f"核对已收凭证 {bucket['awaiting']} 笔")
            if not actions:
                actions.append("先补登记凭证")
            todos.append({"priority": "P1", **item, "detail": "；".join(parts),
                          "action": "；".join(actions)})
        # 只有「缺送达日期、没有晚到」的商品不再单列成待办：
        # 它没有可执行动作，列出来只会把真正的 P1 稀释掉。数量留在 summary 里。

    for item in todos:
        item["amount"] = round(item["amount"], 2)
    # 先按钱排：最坏情况是全退，金额决定值不值得今天就去追。
    todos.sort(key=lambda row: (-row["amount"], -row["late"], row["name"]))
    dated = sum(1 for row in rows if row.get("delivered_at") and row.get("estimated_delivery_at"))
    late_orders = {row["order_id"] for row in rows
                   if row.get("delivered_at") and row.get("estimated_delivery_at")
                   and str(row["delivered_at"])[:10] > str(row["estimated_delivery_at"])[:10]
                   and row["order_id"] not in settled}
    summary = {
        "orders": len(rows),
        "comparable": dated,
        "late": len(late_orders),
        "missing": sum(1 for row in rows if not (row.get("delivered_at") and row.get("estimated_delivery_at"))
                       and row["order_id"] not in settled),
        "skus": len(per),
        "skus_with_late": sum(1 for bucket in per.values() if bucket["late"]),
        "skus_usable": sum(1 for bucket in per.values() if bucket["comparable"] >= USABLE),
        "skus_thin": sum(1 for bucket in per.values() if 0 < bucket["comparable"] < USABLE),
        "skus_without_dates": sum(1 for bucket in per.values() if bucket["comparable"] == 0),
        "p1": sum(1 for row in todos if row["priority"] == "P1"),
        "p2": 0,
        "usable_threshold": USABLE,
        # 角标说的是「全店」，不能被页面上的日期区间改小：区间只影响上面这块的范围统计。
        "late_all": sum(1 for row in store["orders"]
                        if row.get("delivered_at") and row.get("estimated_delivery_at")
                        and str(row["delivered_at"])[:10] > str(row["estimated_delivery_at"])[:10]
                        and row["order_id"] not in settled),
        "awaiting": sum(1 for row in rows
                        if row["order_id"] not in settled
                        and row.get("delivered_at") and row.get("estimated_delivery_at")
                        and str(row["delivered_at"])[:10] > str(row["estimated_delivery_at"])[:10]
                        and received.get(row["order_id"])),
    }
    return {
        "range": {"start": start, "end": end, "source": store.get("source_url", ""),
                  "sample_name": store.get("name", ""),
                  "data_window": [data_start, data_end]},
        "currency": store.get("currency", "BRL"),
        "summary": summary,
        "todos": todos,
        "products": products,
        "limits": [
            "样本不含曝光、访客、加购字段，转化与流量无法判断",
            "样本不含活动日历、直播场次、成交来源与广告花费，单量变化不能归因到某场活动",
        ],
    }
