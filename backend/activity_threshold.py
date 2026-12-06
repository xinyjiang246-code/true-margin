"""活动门槛：多播一小时、折扣再深一点，到底要卖多少才划算。

只算三件事：
1. 追加的固定成本（主播时间、投流）；
2. 折扣加深后，原本就会成交的那些单少赚的贡献；
3. 卖出去之后，打包和库存接不接得住。

判定是条件性的：门槛低于参照场每小时成交才有讨论价值，不等于一定会发生。
所有费率、成本、残值都是合成参数，正式口径【待 PO 确认】。
"""

from datetime import date, timedelta

from .contracts import InputError
from .pack_ledger import build as build_ledger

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
    "reference_band": None,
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
    # 打包窗口（分钟）：默认等于这一场的直播时长；店主说「取件前只有半小时」时单独给。
    # 不假设「直播结束还能接着打包」，那会把产能算乐观。
    "fulfil_minutes": None,
    # 这一场开播前已经压着、但还没交承运商的单；占的是同一个打包窗口。
    "backlog_orders": 0,
    # 店主直接说「取件前总共能打 N 单」时用这个数，不再拿每小时 12 单的默认费率去猜。
    "pack_capacity": None,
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
    """一次计算，三个不同的数必须分开：

    - 至少卖多少（保本下限，整场口径，向上取整）
    - 最多接多少（打包窗口内能处理的量，已扣掉积压）
    - 预计卖多少（参照场折算，只是参照，不是预测）

    把门槛加参照场再写成「预计成交」是错的：那是保本下限，不是需求预测。
    """
    p = dict(DEFAULTS, **(p or {}))
    before, net_before = unit_contribution(p["price"], p["cost"], p["discount_before"], p)
    after, net_after = unit_contribution(p["price"], p["cost"], p["discount_after"], p)

    hours_before = p["minutes_before"] / 60
    hours_after = p["minutes_after"] / 60
    extra_hours = max(0.0, hours_after - hours_before)
    discount_changed = abs(after - before) > 1e-9
    reference_orders = float(p["reference_orders"])
    reference_minutes = float(p["reference_minutes"] or 120)
    reference_per_hour = reference_orders / reference_minutes * 60
    share = min(1.0, max(0.0, p["sku_order_share"]))
    packers = p["packers"]
    backlog = max(0, int(p.get("backlog_orders") or 0))
    window_minutes = float(p.get("fulfil_minutes") or p["minutes_after"])
    stated_capacity = p.get("pack_capacity")
    capacity_raw = (float(stated_capacity) if stated_capacity
                    else packers * p["pack_per_hour"] * (window_minutes / 60))
    capacity = max(0.0, capacity_raw - backlog)
    demand_estimate = reference_orders
    estimate_units = demand_estimate * p["units_per_order"] * p["sku_unit_share"]

    common = {
        "sku": p["sku"], "name": p["name"],
        "unit_contribution_before": round(before, 2),
        "unit_contribution_after": round(after, 2),
        "net_price_before": round(net_before, 2), "net_price_after": round(net_after, 2),
        "sku_order_share": share,
        "reference_orders": reference_orders,
        "reference_minutes": reference_minutes,
        "reference_per_hour": round(reference_per_hour, 1),
        # 只有一场时这里为 None：页面就别装出"区间"，照实说样本不够。
        "reference_band": p.get("reference_band"),
        "demand_estimate": reference_orders,
        "demand_basis": "reference_session",
        "demand_verified": False,
        "capacity_window_minutes": window_minutes,
        "capacity_raw": round(capacity_raw, 1),
        "backlog_orders": backlog,
        "capacity": round(capacity, 1),
        "inventory": p["inventory"],
        "sku_units": round(estimate_units),
        "stock": stock_view(estimate_units, p),
        "after_sales": after_sales(demand_estimate, p),
    }
    common["pack_ledger"] = build_ledger(p, common)

    if extra_hours <= 0 and not discount_changed:
        return dict(common, applicable=False, recommendation="no_change", mode="no_change",
                    feasible=None, blockers=[], total_demand=demand_estimate,
                    threshold_orders=0.0, threshold_orders_sku=0.0, break_even_extra=0,
                    break_even_total=int(reference_orders), added_fixed=0.0, temp_cost=0.0,
                    baseline_loss=0.0, threshold_per_hour=None, capacity_ok=None, stock_ok=None,
                    reasons=["没有追加时段，折扣也没变：这就是原方案。要比较的是加时或加深折扣值不值。"])

    temp_cost = p["temp_hourly"] * hours_after if packers >= 3 else 0.0
    # 只加深折扣、不加时，没有额外的主播时长，也没有额外投流；成本只来自少赚。
    added_fixed = (p["fixed_cost_per_hour"] * extra_hours + p["ad_spend_delta"]) if extra_hours > 0 else 0.0
    added_fixed += temp_cost if extra_hours > 0 else 0.0

    if after <= 0:
        return dict(common, applicable=True, feasible=False, recommendation="no_go",
                    mode="extend" if extra_hours > 0 else "discount_only",
                    blockers=["单位贡献"], added_fixed=round(added_fixed, 2),
                    temp_cost=round(temp_cost, 2), baseline_loss=0.0,
                    threshold_orders=0.0, threshold_orders_sku=0.0,
                    break_even_extra=0, break_even_total=int(reference_orders),
                    threshold_per_hour=None, negative_margin=True, total_demand=demand_estimate,
                    capacity_ok=demand_estimate <= capacity, stock_ok=True,
                    reasons=[f"这款折后每件只剩 {after:.2f} 美元，卖一件亏一件。"
                             "再让折扣只会放大亏损，门槛不存在；要动的是价格或这款本身。"])

    baseline_sku = reference_orders * share
    baseline_loss = baseline_sku * max(0.0, before - after)
    # 保本下限：覆盖追加固定成本 + 原有订单因折扣少赚的钱，全按折后每单贡献折算。
    break_even_sku = (added_fixed * share + baseline_loss) / after
    break_even = break_even_sku / share if share > 0 else float("inf")
    break_even_extra = int(-(-break_even // 1))  # 向上取整到整单
    break_even_total = int(reference_orders + break_even_extra)
    threshold_per_hour = (break_even / extra_hours) if extra_hours > 0 else None

    mode = "extend" if extra_hours > 0 else "discount_only"
    reasons = []
    blockers = []

    if mode == "extend":
        economics_ok = threshold_per_hour <= reference_per_hour
        if not economics_ok:
            reasons.append(
                f"追加时段每小时要卖 {threshold_per_hour:.1f} 单才回本，参照场每小时 "
                f"{reference_per_hour:.1f} 单，够不到。"
                + _band_sentence(p.get("reference_band"), reference_per_hour))
            blockers.append("经济门槛")
        else:
            reasons.append(
                f"追加时段每小时卖 {threshold_per_hour:.1f} 单即可回本，参照场每小时 "
                f"{reference_per_hour:.1f} 单，有空间。"
                + _band_sentence(p.get("reference_band"), reference_per_hour))
    else:
        economics_ok = False
        growth = break_even / reference_orders if reference_orders else 0
        reasons.append(
            f"只加深折扣、不加时：每单少赚 {max(0.0, before - after):.2f} 美元，原有 "
            f"{baseline_sku:.0f} 单共少赚 {baseline_loss:.0f} 美元；要靠这场多卖 "
            f"{break_even_extra} 单（+{growth * 100:.0f}%）才补得回来。")
        blockers.append("折扣单改")

    if baseline_loss > 0:
        reasons.append(
            f"折扣从 {p['discount_before']:.0%} 加深到 {p['discount_after']:.0%}，原有 {baseline_sku:.0f} 单"
            f"每单少赚 {max(0.0, before - after):.2f} 美元，合计 {baseline_loss:.0f} 美元，这部分也算进门槛。")

    reasons.append(
        f"整场至少要卖 {break_even_total} 单（参照场 {reference_orders:.0f} 单 + 追加 {break_even_extra} 单）"
        "才不亏；这是保本下限，不是预计成交。")

    if demand_estimate > capacity:
        backlog_note = f"，其中 {backlog} 单是开播前就压着的" if backlog else ""
        if stated_capacity:
            reasons.append(
                f"最多只能接 {capacity:.0f} 单：你说取件前总共能打 {capacity_raw:.0f} 单"
                f"{backlog_note}。")
        else:
            reasons.append(
                f"最多只能接 {capacity:.0f} 单：{window_minutes:.0f} 分钟的打包窗口里，{packers} 人按每小时 "
                f"{p['pack_per_hour']} 单算得 {capacity_raw:.0f} 单{backlog_note}。")
        blockers.append("打包能力")

    stock_ok = estimate_units <= p["inventory"]
    if not stock_ok:
        reasons.append(f"库存 {p['inventory']} 件不够覆盖按参照场估的 {estimate_units:.0f} 件。")
        blockers.append("库存")

    reasons.append(
        f"参照场是旺季峰值场，第 {hours_before:.0f} 到 {hours_after:.0f} 小时的成交通常低于前 "
        f"{hours_before:.0f} 小时均值，这里按均值算，属于偏乐观的估计；需求本身还没有验证。")

    return dict(common,
                applicable=True, mode=mode,
                added_fixed=round(added_fixed, 2), temp_cost=round(temp_cost, 2),
                baseline_loss=round(baseline_loss, 2),
                threshold_orders=round(break_even, 1),
                threshold_orders_sku=round(break_even_sku, 1),
                break_even_extra=break_even_extra,
                break_even_total=break_even_total,
                threshold_per_hour=round(threshold_per_hour, 1) if threshold_per_hour is not None else None,
                total_demand=demand_estimate,
                recommendation="no_go" if blockers else "go",
                blockers=blockers,
                feasible=economics_ok,
                capacity_ok=demand_estimate <= capacity,
                stock_ok=stock_ok,
                reasons=reasons)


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
    if inventory <= 0:
        return {"on_hand": 0, "units_sold": 0.0, "remaining": 0,
                "cleared_ratio": 0.0, "sessions_needed": None, "weeks_to_clear": None}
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


def _band_sentence(band, reference_per_hour):
    """把"这个参照数有多稳"讲清楚；样本不够就直说不够，不编区间。"""
    if not band:
        return "（只有一场历史直播，没有区间）"
    return f"（{band['count']} 场，中位 {band['p50']:.1f}，八成 {band['p10']:.1f}–{band['p90']:.1f}）"


def _quantile(values, q):
    """线性插值分位数；样本少于 3 场就不算，返回 None。"""
    if not values or len(values) < 3:
        return None
    ordered = sorted(values)
    pos = (len(ordered) - 1) * q
    low = int(pos)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (pos - low)


def reference_band(store):
    """这家店历史直播的每小时单量区间：中位与八成区间，样本少于 3 场就不给。"""
    finished = [row for row in store.get("live_sessions", [])
                if row.get("status") == "finished" and row.get("orders") and row.get("minutes")]
    rates = [float(row["orders"]) / float(row["minutes"]) * 60 for row in finished]
    if len(rates) < 3:
        return None
    return {"count": len(rates), "p10": round(_quantile(rates, 0.1), 1),
            "p50": round(_quantile(rates, 0.5), 1), "p90": round(_quantile(rates, 0.9), 1),
            "sessions": [row.get("session_id") for row in finished]}


def scenario(store, params=None):
    """从店铺数据里把这一场直播的参数拼出来。"""
    params = params or {}
    wanted = params.get("sku")
    if wanted and not any(row["sku_id"] == wanted for row in store["products"]):
        raise InputError("所选商品不在当前数据里。")
    sku = next((row for row in store["products"] if row["sku_id"] == (wanted or "HM-02")),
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
        "reference_band": reference_band(store),
        "reference_minutes": live.get("minutes", base["reference_minutes"]),
        "minutes_before": live.get("minutes", base["minutes_before"]),
        "discount_before": live.get("discount", base["discount_before"]),
        "discount_after": planned.get("discount", base["discount_after"]),
        "minutes_after": planned.get("minutes", base["minutes_after"]),
    })
    base.update(store_shape(store, sku["sku_id"]))
    base.update({k: v for k, v in params.items() if v is not None})
    # 参照场是两小时 63 单，不能直接当三小时的预计量：按每小时中位折算到这一场的时长。
    band = base.get("reference_band")
    rate = band["p50"] if band else (
        float(base["reference_orders"]) / float(base["reference_minutes"] or 120) * 60)
    if rate and base.get("minutes_after"):
        base["reference_orders"] = int(round(rate * float(base["minutes_after"]) / 60))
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
    # 近 8 周窗口跟着数据截止日走，不写死日期：导入店的历史区间不同，写死会把周销算成 0。
    end = str(store.get("history_end") or max(
        (str(row.get("purchased_at", ""))[:10] for row in orders), default=""))[:10]
    try:
        cutoff = (date.fromisoformat(end) - timedelta(days=55)).isoformat()
    except ValueError:
        cutoff = ""
    recent = [row for row in mine if cutoff <= str(row.get("purchased_at", ""))[:10] <= end]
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
    if result.get("mode") == "discount_only":
        return {"verdict": "只打折不值", "reason": result["reasons"][0], "tone": "no"}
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
        reason = (f"按参照场约 {result['demand_estimate']:.0f} 单，{who}，这个打包窗口也只能打 "
                  f"{result['capacity']:.0f} 单。")
    elif "经济门槛" in blockers:
        reason = f"每小时要卖 {threshold:.0f} 单，参照场只有 {reference:.0f} 单，余量不够。"
    else:
        reason = f"库存 {result['inventory']} 件，盖不住按参照场估的 {result['demand_estimate']:.0f} 单。"
    return {"verdict": "先别做", "reason": reason, "tone": "no"}
