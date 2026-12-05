"""Store-wide triage: what needs a shop owner's attention across all products."""

from collections import defaultdict

from .product_names import name_map

USABLE = 5  # 可比较订单少于 5 笔时，只算看到现象


def triage(store, settled=()):
    """settled：已结案的订单号。它们不再进待办，但仍算在订单数与可比较数里。"""
    settled = set(settled)
    names = name_map(store["products"])
    start, end = store["history_start"], store["history_end"]
    rows = [row for row in store["orders"] if start <= row["purchased_at"][:10] <= end]

    per = defaultdict(lambda: {"orders": 0, "comparable": 0, "late": 0, "missing": 0,
                               "amount": 0.0, "late_orders": []})
    for row in rows:
        delivered, estimated = row.get("delivered_at"), row.get("estimated_delivery_at")
        dated = bool(delivered and estimated)
        late = dated and delivered[:10] > estimated[:10]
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
                    bucket["amount"] += float((row.get("payment_usd") or row.get("payment_brl")) or 0)
                except (TypeError, ValueError):
                    pass

    products, todos = [], []
    for sku in sorted(per, key=lambda key: (names.get(key, key))):
        bucket = per[sku]
        item = {"sku": sku, "name": names.get(sku, sku), **bucket,
                "late_orders": sorted(bucket["late_orders"]),
                "thin": 0 < bucket["comparable"] < USABLE}
        products.append(item)
        if bucket["late"]:
            detail = f'{bucket["late"]} 笔晚到还没登记凭证'
            if bucket["missing"]:
                detail += f'；{bucket["missing"]} 笔缺送达日期'
            todos.append({"priority": "P1", **item, "detail": detail,
                          "action": "逐单要首扫和交接回执"})
        # 只有「缺送达日期、没有晚到」的商品不再单列成待办：
        # 它没有可执行动作，列出来只会把真正的 P1 稀释掉。数量留在 summary 里。

    for item in todos:
        item["amount"] = round(item["amount"], 2)
    # 先按钱排：最坏情况是全退，金额决定值不值得今天就去追。
    todos.sort(key=lambda row: (-row["amount"], -row["late"], row["name"]))
    dated = sum(1 for row in rows if row.get("delivered_at") and row.get("estimated_delivery_at"))
    late_orders = {row["order_id"] for row in rows
                   if row.get("delivered_at") and row.get("estimated_delivery_at")
                   and row["delivered_at"][:10] > row["estimated_delivery_at"][:10]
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
    }
    return {
        "range": {"start": start, "end": end, "source": store.get("source_url", ""),
                  "sample_name": store.get("name", "")},
        "currency": store.get("currency", "BRL"),
        "summary": summary,
        "todos": todos,
        "products": products,
        "limits": [
            "样本不含曝光、访客、加购字段，转化与流量无法判断",
            "样本不含活动日历、直播场次、成交来源与广告花费，单量变化不能归因到某场活动",
        ],
    }
