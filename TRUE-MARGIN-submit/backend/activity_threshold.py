"""活动门槛：多播一小时、折扣再深一点，到底要卖多少才划算。

只算三件事：
1. 追加的固定成本（主播时间、投流）；
2. 折扣加深后，原本就会成交的那些单少赚的贡献；
3. 卖出去之后，打包和库存接不接得住。

判定是条件性的：门槛低于参照场每小时成交才有讨论价值，不等于一定会发生。
所有费率、成本、残值都是合成参数，正式口径【待 PO 确认】。
"""

DEFAULTS = {
    "sku": "HM-02",
    "name": "折叠收纳盒·大号",
    "price": 38.00,
    "cost": 14.20,
    "discount_before": 0.15,
    "discount_after": 0.18,
    "minutes_before": 120,
    "minutes_after": 180,
    "reference_orders": 63,
    "reference_minutes": 120,
    "fixed_cost_per_hour": 30.00,
    "ad_spend_delta": 60.00,
    "commission_rate": 0.08,
    "payment_rate": 0.029,
    "payment_fixed": 0.30,
    "fulfillment": 6.19,
    "return_rate": 0.09,
    "resale_ratio": 0.70,
    "return_handling": 3.50,
    "packers": 1,
    "pack_per_hour": 12,
    "temp_hourly": 18.00,
    "inventory": 420,
    "units_per_order": 1.0,
    "sku_unit_share": 1.0,
    "sku_order_share": 1.0,
    "late_rate": 0.0,
    "minutes_per_late_case": 12.0,
    "weekly_units": 0.0,
}


def per_return_loss(net, cost, resale_ratio, return_handling):
    """退一单净损失：退掉的钱，减去能再卖的残值，加上处理成本。"""
    return net - cost * resale_ratio + return_handling


def unit_contribution(price, cost, discount, p):
    net = price * (1 - discount)
    fees = net * (p["commission_rate"] + p["payment_rate"]) + p["payment_fixed"] + p["fulfillment"]
    loss = p["return_rate"] * per_return_loss(net, cost, p["resale_ratio"], p["return_handling"])
    return net - cost - fees - loss, net


def evaluate(p=None):
    p = dict(DEFAULTS, **(p or {}))
    before, net_before = unit_contribution(p["price"], p["cost"], p["discount_before"], p)
    after, net_after = unit_contribution(p["price"], p["cost"], p["discount_after"], p)

    hours_before = p["minutes_before"] / 60
    hours_after = p["minutes_after"] / 60
    extra_hours = hours_after - hours_before
    temp_cost = p["temp_hourly"] * hours_after if p["packers"] >= 3 else 0.0
    added_fixed = p["fixed_cost_per_hour"] * extra_hours + p["ad_spend_delta"] + temp_cost

    share = min(1.0, max(0.0, p["sku_order_share"]))
    reference_per_hour = p["reference_orders"] / p["reference_minutes"] * 60
    capacity = p["packers"] * p["pack_per_hour"] * hours_after

    reasons = []
    if extra_hours <= 0:
        return {"applicable": False, "recommendation": "no_change",
                "reasons": ["没有追加时段，不涉及延长门槛；要比较的是折扣本身值不值。"]}

    if after <= 0:
        demand = p["reference_orders"]
        return {"applicable": True, "feasible": False, "recommendation": "no_go",
                "blockers": ["单位贡献"], "sku": p["sku"], "name": p["name"],
                "unit_contribution_before": round(before, 2),
                "unit_contribution_after": round(after, 2),
                "net_price_before": round(net_before, 2), "net_price_after": round(net_after, 2),
                "added_fixed": round(added_fixed, 2), "temp_cost": round(temp_cost, 2),
                "baseline_loss": 0.0, "sku_order_share": share,
                "reference_per_hour": round(reference_per_hour, 1),
                "total_demand": demand, "capacity": capacity,
                "inventory": p["inventory"], "capacity_ok": demand <= capacity,
                "stock_ok": True, "after_sales": after_sales(demand, p),
                "stock": stock_view(demand * p["units_per_order"] * p["sku_unit_share"], p),
                "reasons": [f"这款折后每件只剩 {after:.2f} 美元，卖一件亏一件。"
                            "加时长、再加深折扣只会放大亏损，门槛不存在；要动的是价格或这款本身。"]}

    # 固定成本服务整场，按销售结构分摊到这款；折扣损失只算这款自己的单。
    baseline_sku = p["reference_orders"] * share
    baseline_loss = baseline_sku * max(0.0, before - after)
    threshold_sku = (added_fixed * share + baseline_loss) / after
    threshold_total = threshold_sku / share if share > 0 else float("inf")
    threshold_per_hour = threshold_total / extra_hours
    threshold = threshold_total

    demand = p["reference_orders"] + threshold_total
    demand_units = demand * p["units_per_order"]
    sku_units = demand_units * p["sku_unit_share"]
    stock_ok = sku_units <= p["inventory"]

    verdict = threshold_per_hour <= reference_per_hour
    if not verdict:
        reasons.append(
            f"追加时段每小时要卖 {threshold_per_hour:.1f} 单才回本，参照场每小时 {reference_per_hour:.1f} 单，够不到。")
    else:
        reasons.append(
            f"追加时段每小时卖 {threshold_per_hour:.1f} 单即可回本，参照场每小时 {reference_per_hour:.1f} 单，有空间。")
    if baseline_loss > 0:
        reasons.append(
            f"折扣从 {p['discount_before']:.0%} 加深到 {p['discount_after']:.0%}，原有 {baseline_sku:.0f} 单这款"
            f"每单少赚 {before - after:.2f} 美元，合计 {baseline_loss:.0f} 美元，这部分也算进门槛。")
    if demand > capacity:
        reasons.append(
            f"卖得出去也发不出去：{hours_after:.0f} 小时预计 {demand:.0f} 单，{p['packers']} 人按每小时 "
            f"{p['pack_per_hour']} 单只能处理 {capacity:.0f} 单。")
    if not stock_ok:
        reasons.append(f"库存 {p['inventory']} 件不够覆盖预计要卖的 {sku_units:.0f} 件。")
    reasons.append(
        f"参照场是旺季峰值场，第 {hours_before:.0f} 到 {hours_after:.0f} 小时的成交通常低于前 {hours_before:.0f} 小时均值，"
        "这里按均值算，属于偏乐观的估计。")

    blockers = []
    if not verdict:
        blockers.append("经济门槛")
    if demand > capacity:
        blockers.append("打包能力")
    if not stock_ok:
        blockers.append("库存")

    return {
        "sku": p["sku"],
        "name": p["name"],
        "unit_contribution_before": round(before, 2),
        "unit_contribution_after": round(after, 2),
        "net_price_before": round(net_before, 2),
        "net_price_after": round(net_after, 2),
        "added_fixed": round(added_fixed, 2),
        "temp_cost": round(temp_cost, 2),
        "baseline_loss": round(baseline_loss, 2),
        "threshold_orders": round(threshold, 1),
        "threshold_orders_sku": round(threshold_sku, 1),
        "sku_order_share": share,
        "threshold_per_hour": round(threshold_per_hour, 1),
        "reference_per_hour": round(reference_per_hour, 1),
        "total_demand": round(demand, 1),
        "capacity": capacity,
        "inventory": p["inventory"],
        "recommendation": "no_go" if blockers else "go",
        "blockers": blockers,
        "feasible": verdict,
        "capacity_ok": demand <= capacity,
        "stock_ok": stock_ok,
        "after_sales": after_sales(demand, p),
        "stock": stock_view(sku_units, p),
        "reasons": reasons,
    }


def after_sales(demand, p):
    """卖出去之后的售后：按近半年晚到率推算要跟几单、占多少时间。"""
    late = demand * p["late_rate"]
    return {
        "late_rate": round(p["late_rate"], 4),
        "late_orders": round(late, 1),
        "minutes_each": p["minutes_per_late_case"],
        "extra_minutes": round(late * p["minutes_per_late_case"]),
    }


def stock_view(sku_units, p):
    """这场能清掉多少库存，剩下多少，还要几场。"""
    inventory = p["inventory"]
    if sku_units <= 0:
        return {"on_hand": inventory, "units_sold": 0.0, "remaining": inventory,
                "cleared_ratio": 0.0, "sessions_needed": None, "weeks_to_clear": None}
    return {
        "on_hand": inventory,
        "units_sold": round(sku_units),
        "remaining": round(inventory - sku_units),
        "cleared_ratio": round(min(1.0, sku_units / inventory), 3),
        "sessions_needed": int(-(-inventory // sku_units)),
        "weeks_to_clear": round(inventory / p["weekly_units"], 1) if p["weekly_units"] else None,
    }


def main(argv=None):
    import argparse
    import json
    parser = argparse.ArgumentParser(description="算多播一小时 / 折扣加深的经营门槛")
    parser.add_argument("--discount-after", type=float, help="加深后的折扣，如 0.18；等于原折扣则只算延长时间")
    parser.add_argument("--minutes-after", type=int, help="延长后的总时长，分钟")
    parser.add_argument("--reference-orders", type=int, help="参照场成交单量")
    parser.add_argument("--inventory", type=int)
    parser.add_argument("--pack-per-hour", type=int)
    parser.add_argument("--packers", type=int, help="直播期间能打包的人数")
    args = parser.parse_args(argv)
    patch = {}
    if args.discount_after is not None:
        patch["discount_after"] = args.discount_after
    if args.minutes_after is not None:
        patch["minutes_after"] = args.minutes_after
    if args.reference_orders is not None:
        patch["reference_orders"] = args.reference_orders
    if args.inventory is not None:
        patch["inventory"] = args.inventory
    if args.pack_per_hour is not None:
        patch["pack_per_hour"] = args.pack_per_hour
    if args.packers is not None:
        patch["packers"] = args.packers
    print(json.dumps(evaluate(patch), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()


def scenario(store, params=None):
    """从店铺数据里把这一场直播的参数拼出来。"""
    params = params or {}
    sku = next((row for row in store["products"] if row["sku_id"] == params.get("sku", "HM-02")),
               store["products"][0])
    live = next((row for row in store.get("live_sessions", []) if row["status"] == "finished"), {})
    planned = next((row for row in store.get("live_sessions", []) if row["status"] == "planned"), {})
    stock = next((row for row in store.get("inventory", []) if row["sku_id"] == sku["sku_id"]), {})
    base = dict(DEFAULTS)
    base.update({
        "sku": sku["sku_id"],
        "name": sku.get("name", sku["sku_id"]),
        "price": sku.get("list_price_usd", base["price"]),
        "cost": sku.get("unit_cost_usd", base["cost"]),
        "inventory": stock.get("on_hand", base["inventory"]),
        "reference_orders": live.get("orders", base["reference_orders"]),
        "reference_minutes": live.get("minutes", base["reference_minutes"]),
        "minutes_before": live.get("minutes", base["minutes_before"]),
        "discount_before": live.get("discount", base["discount_before"]),
        "discount_after": planned.get("discount", base["discount_after"]),
        "minutes_after": planned.get("minutes", base["minutes_after"]),
    })
    base.update(store_shape(store, sku["sku_id"]))
    base.update({k: v for k, v in params.items() if v is not None})
    return base


def store_shape(store, sku_id):
    """从订单里量出：平均每单几件、这个款占多少件、晚到率、近 8 周周销。"""
    orders = store.get("orders", [])
    if not orders:
        return {}
    units = sum(item.get("quantity", 1) for row in orders for item in row.get("items", []))
    units = units or len(orders)
    mine = [row for row in orders
            if any(item.get("sku_id") == sku_id for item in row.get("items", []))]
    my_units = sum(item.get("quantity", 1) for row in mine for item in row.get("items", [])
                   if item.get("sku_id") == sku_id)
    # 晚到判定与全店待办、飞书推送同一口径：预计与实际送达都在，按自然日比较。
    # 不用 late_days 字段——导入店的订单没有这个字段，只有日期。
    late = [row for row in orders
            if row.get("delivered_at") and row.get("estimated_delivery_at")
            and row["delivered_at"][:10] > row["estimated_delivery_at"][:10]]
    recent = [row for row in mine if row.get("purchased_at", "") >= "2026-10-10"]
    recent_units = sum(item.get("quantity", 1) for row in recent for item in row.get("items", [])
                       if item.get("sku_id") == sku_id)
    return {
        "units_per_order": round(units / len(orders), 2),
        "sku_unit_share": round(my_units / units, 3),
        "sku_order_share": round(my_units / units, 3),
        "late_rate": round(len(late) / len(orders), 4),
        "weekly_units": round(recent_units / 8, 1),
    }


def narrate(result, params):
    """判决一句话，原因一句话。原因超过两个就只留最硬的那个。"""
    if not result.get("applicable", True):
        return {"verdict": "不涉及", "reason": result["reasons"][0], "tone": "muted"}
    if result.get("feasible") is False:
        return {"verdict": "别加码", "reason": result["reasons"][0], "tone": "no"}
    threshold, reference = result["threshold_per_hour"], result["reference_per_hour"]
    blockers = result.get("blockers", [])
    if not blockers:
        return {
            "verdict": "可以延",
            "reason": f"每小时卖 {threshold:.0f} 单就回本，参照场 {reference:.0f} 单；"
                      f"{params['packers']} 个人打 {result['capacity']:.0f} 单，接得住。",
            "tone": "go",
        }
    if "打包能力" in blockers:
        who = {1: "你和搭档都在播", 2: "搭档不播、去打包", 3: "临时工顶上来"}.get(params["packers"], "人手")
        reason = (f"整场 {result['total_demand']:.0f} 单，{who}，当晚也只能打 "
                  f"{result['capacity']:.0f} 单。")
    elif "经济门槛" in blockers:
        reason = f"每小时要卖 {threshold:.0f} 单，参照场只有 {reference:.0f} 单，余量不够。"
    else:
        reason = f"库存 {result['inventory']} 件，盖不住预计 {result['total_demand']:.0f} 单。"
    return {"verdict": "先别做", "reason": reason, "tone": "no"}
