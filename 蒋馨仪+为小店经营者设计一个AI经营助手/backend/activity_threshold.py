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
    # 计划场预计能卖多少：由历史时速乘这版时长得到，只用于产能/库存，绝不写回参照场。
    "planned_orders": None,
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
    # 压仓货的持有成本：每件每月多少钱 × 因这场多卖而提前的月数。
    # 合成参数（与其它费率一样要在页面声明）；它只用来算「清货价值」，默认不进保本门槛。
    # 想回答「算进来门槛降到哪」，把 holding_in_threshold 打开：`scripts/holding_cost_probe.py` 就是这么跑的。
    "holding_cost_per_unit_month": 0.35,
    "holding_months": 1.0,
    "holding_in_threshold": False,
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
    # 计划场「预计能卖」= 历史每小时中位 × 这版时长。它是折算值，不是参照场的实测单量；
    # 写回 reference_orders 会让同一次返回里出现两个历史时速（例如 94/2h=47）。
    planned_orders = p.get("planned_orders")
    planned_orders = (float(planned_orders) if planned_orders is not None
                      else reference_per_hour * (p["minutes_after"] / 60))
    hours_before, hours_after = p["minutes_before"] / 60, p["minutes_after"] / 60
    share = min(1.0, max(0.0, p["sku_order_share"]))
    packers = p["packers"]
    backlog = max(0, int(p.get("backlog_orders") or 0))
    window_minutes = float(p.get("fulfil_minutes") or p["minutes_after"])
    stated_capacity = p.get("pack_capacity")
    capacity_raw = (float(stated_capacity) if stated_capacity
                    else packers * p["pack_per_hour"] * (window_minutes / 60))
    capacity = max(0.0, capacity_raw - backlog)
    demand_estimate = planned_orders
    estimate_units = demand_estimate * p["units_per_order"] * p["sku_unit_share"]

    # 每清掉一件压仓货，提前省下的持有成本（仓储、资金占用）。
    # 月份按「因为这场多卖而提前的月数」算，不是「清完库存所需月数」：后者会把三个月仓储
    # 全额记在这一场头上，等于说这 420 件不办活动就一直躺着不动。
    holding_rate = max(0.0, float(p.get("holding_cost_per_unit_month") or 0.0))
    holding_months = max(0.0, float(p.get("holding_months") or 0.0))
    holding_value = holding_rate * holding_months
    # 默认不进门槛：门槛只回答「这场活动本身的现金账」，清货是另一笔收益，单独列出来。
    holding_in_threshold = bool(p.get("holding_in_threshold"))
    common = {
        "sku": p["sku"], "name": p["name"],
        "unit_contribution_before": round(before, 2),
        "unit_contribution_after": round(after, 2),
        "holding_value_per_unit": round(holding_value, 2),
        "holding_months": holding_months,
        "holding_rate_per_unit_month": round(holding_rate, 2),
        "holding_in_threshold": holding_in_threshold,
        # 清货价值：这场预计卖掉的件数 × 每件提前省下的仓储。默认只展示，不进保本门槛。
        # 先按整件取整再乘，页面上「52 件 × $0.35」才能对得上那个总额。
        "release_units": round(estimate_units),
        "release_value": round(round(estimate_units) * holding_value, 2),
        "net_price_before": round(net_before, 2), "net_price_after": round(net_after, 2),
        "sku_order_share": share,
        "reference_orders": reference_orders,
        "reference_minutes": reference_minutes,
        "reference_per_hour": round(reference_per_hour, 1),
        # 只有一场时这里为 None：页面就别装出"区间"，照实说样本不够。
        "reference_band": p.get("reference_band"),
        "demand_estimate": round(demand_estimate, 1),
        "planned_orders": round(planned_orders, 1),
        "demand_basis": "reference_rate_times_planned_hours",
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

    # 缩场：时长比原方案短。这时没有追加时段，经济门槛算不出来，只能核这版的产能。
    if hours_after < hours_before - 1e-9:
        shrink_note = (f"已从 {hours_before:g} 小时缩到 {hours_after:g} 小时："
                       "没有追加时段，这版只核产能，不做回本测算。")
        if discount_changed and p.get("discount_touched"):
            shrink_note += (f"折扣同时从 {p['discount_before']:.0%} 改到 "
                            f"{p['discount_after']:.0%}，少赚的部分也没算进来。")
        return dict(common, applicable=False, recommendation="shrink", mode="shrink",
                    feasible=None, blockers=[], total_demand=demand_estimate,
                    threshold_orders=0.0, threshold_orders_sku=0.0, break_even_extra=0,
                    break_even_total=0, added_fixed=0.0, temp_cost=0.0, baseline_loss=0.0,
                    threshold_per_hour=None, capacity_ok=demand_estimate <= capacity,
                    stock_ok=estimate_units <= p["inventory"],
                    reasons=[shrink_note])

    if extra_hours <= 0 and not discount_changed:
        return dict(common, applicable=False, recommendation="no_change", mode="no_change",
                    feasible=None, blockers=[], total_demand=demand_estimate,
                    threshold_orders=0.0, threshold_orders_sku=0.0, break_even_extra=0,
                    break_even_total=int(reference_orders), added_fixed=0.0, temp_cost=0.0,
                    baseline_loss=0.0, threshold_per_hour=None, capacity_ok=None, stock_ok=None,
                    reasons=["没有追加时段，折扣也没变：这就是原方案。要比较的是加时或加深折扣值不值。"])

    # 店主加搭档是两个人；第 3 个人起才是临时工，按人头计，4 个人就是两份工钱。
    temp_cost = p["temp_hourly"] * max(0, int(packers) - 2) * hours_after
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

    # 口径：默认按整场四款的实际订单组合算；只有没有组合数据时才退回「只看主推款」。
    # 这样「整场至少卖多少」不再拿大号的单件贡献代表另外三款。
    mix = p.get("product_mix") or []
    mix_scope = "live_mix" if (mix and p.get("scope") != "sku") else "sku"
    mix_rows = []
    weighted_before = weighted_after = baseline_loss_per_unit = 0.0
    if mix_scope == "live_mix":
        total_share = sum(float(row.get("share") or 0) for row in mix) or 1.0
        for row in mix:
            row_share = float(row.get("share") or 0) / total_share
            row_after_discount = (p["discount_after"] if row["sku"] == p["sku"]
                                  else p["discount_before"])
            row_before, _ = unit_contribution(row["price"], row["cost"],
                                              p["discount_before"], p)
            row_after, _ = unit_contribution(row["price"], row["cost"],
                                             row_after_discount, p)
            weighted_before += row_share * row_before
            weighted_after += row_share * row_after
            baseline_loss_per_unit += row_share * max(0.0, row_before - row_after)
            mix_rows.append({
                "sku": row["sku"],
                "name": row.get("name") or row["sku"],
                "share": round(row_share, 3),
                "units": row.get("units"),
                "unit_before": round(row_before, 2),
                "unit_after": round(row_after, 2),
                "discount_after": round(row_after_discount, 4),
            })
        baseline_loss = reference_orders * p["units_per_order"] * baseline_loss_per_unit
        if weighted_after <= 0:
            return dict(common, applicable=True, feasible=False, recommendation="no_go",
                        mode="extend" if extra_hours > 0 else "discount_only",
                        blockers=["组合贡献"], added_fixed=round(added_fixed, 2),
                        temp_cost=round(temp_cost, 2), baseline_loss=round(baseline_loss, 2),
                        threshold_orders=0.0, threshold_orders_sku=0.0,
                        break_even_extra=0, break_even_total=int(planned_orders),
                        threshold_per_hour=None, negative_margin=True,
                        total_demand=demand_estimate,
                        capacity_ok=demand_estimate <= capacity, stock_ok=True,
                        scope=mix_scope, product_mix=mix_rows,
                        weighted_unit_before=round(weighted_before, 2),
                        weighted_unit_after=round(weighted_after, 2),
                        reasons=["四款按现在的组合卖，折后每件加权贡献是负的；"
                                 "这场卖得越多亏得越多，门槛不存在。先改价格或组合。"])
        per_unit_cover = weighted_after + (holding_value if holding_in_threshold else 0.0)
        break_even_units = (added_fixed + baseline_loss) / per_unit_cover
        break_even = break_even_units / p["units_per_order"]
        break_even_sku = break_even_units * share
    else:
        # 单款口径：主推款自己承担追加成本，不再把成本乘份额后又除回去。
        per_unit_cover = after + (holding_value if holding_in_threshold else 0.0)
        break_even_sku = (added_fixed + baseline_loss) / per_unit_cover
        break_even = break_even_sku
        break_even_units = break_even_sku
        weighted_before, weighted_after = before, after

    break_even_extra = int(-(-break_even // 1))  # 向上取整到整单
    # 保本总数 = 参照场实测单量 + 追加门槛。
    # 追加门槛只覆盖「多出来的时段要多卖几单」，计划场折算值里已经含了这段需求；
    # 再拿 planned_orders 当基线，等于把追加时段算两遍（4 小时方案会出现
    # 126 + 80 = 206 单，而这家店按历史整场只能卖 126 单，任何参数都过不去）。
    break_even_total = int(reference_orders) + break_even_extra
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
        f"整场至少要卖 {break_even_total} 单（参照场实测 {reference_orders:.0f} 单 + 追加门槛 "
        f"{break_even_extra} 单）才不亏；这版按历史折算约 {planned_orders:.0f} 单；"
        "这是保本下限，不是预计成交。")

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

    # 接满也够不到保本量时，不能给「可以延」：产能上限先卡死了。
    reachable = capacity >= break_even_total
    if not reachable:
        reasons.append(
            f"就算这个打包窗口整场接满 {capacity:.0f} 单，也够不到保本下限 {break_even_total} 单；"
            "加时长也补不上这个缺口，先别延。")
        blockers.append("接满也不够")

    stock_ok = estimate_units <= p["inventory"]
    if not stock_ok:
        reasons.append(f"库存 {p['inventory']} 件不够覆盖按参照场估的 {estimate_units:.0f} 件。")
        blockers.append("库存")

    if mix_scope == "live_mix":
        mix_desc = "、".join(f"{row['name']} {row['share']:.0%}" for row in mix_rows)
        reasons.append(
            f"整场按近 8 周实际订单组合算：{mix_desc}；这次只折主推款，其余按原折扣。"
            f"组合折后每件加权贡献 {weighted_after:.2f} 美元，不是主推款单款的 {after:.2f} 美元。")
        hero_units_total = break_even_total * p["units_per_order"] * share
        hero_units_gap = max(0.0, hero_units_total - estimate_units)
        reasons.append(
            f"整场保本 {break_even_total} 单里，主推款约占 {hero_units_total:.0f} 件；"
            f"按计划需求预计只能清 {estimate_units:.0f} 件，"
            + (f"差 {hero_units_gap:.0f} 件。" if hero_units_gap > 0 else "能覆盖。"))

    band = p.get("reference_band") or {}
    band_note = (f"参照场 {reference_per_hour:.1f} 单/小时正好落在 9 场的中位，不是最好那场；"
                 if band else "")
    reasons.append(
        band_note +
        f"但第 {hours_before:.0f} 到 {hours_after:.0f} 小时的成交通常低于前 "
        f"{hours_before:.0f} 小时均值，这里整段按均值算，属于偏乐观的估计；需求本身还没有验证。")

    return dict(common,
                applicable=True, mode=mode,
                scope=mix_scope,
                scope_label=("整场四款组合" if mix_scope == "live_mix" else "只看主推款"),
                product_mix=mix_rows,
                weighted_unit_before=round(weighted_before, 2),
                weighted_unit_after=round(weighted_after, 2),
                mix_contribution_per_order=round(weighted_after * p["units_per_order"], 2),
                added_fixed=round(added_fixed, 2), temp_cost=round(temp_cost, 2),
                baseline_loss=round(baseline_loss, 2),
                threshold_orders=round(break_even, 1),
                threshold_orders_sku=round(break_even_sku, 1),
                break_even_units=round(break_even_units, 1),
                break_even_sku=round(break_even_sku, 1),
                hero_units_planned=round(estimate_units, 1),
                hero_units_break_even=round(break_even_total * p["units_per_order"] * share, 1),
                hero_units_gap=round(max(0.0, break_even_total * p["units_per_order"] * share
                                         - estimate_units), 1),
                break_even_extra=break_even_extra,
                break_even_total=break_even_total,
                threshold_per_hour=round(threshold_per_hour, 1) if threshold_per_hour is not None else None,
                total_demand=demand_estimate,
                recommendation="no_go" if blockers else "go",
                blockers=blockers,
                feasible=(economics_ok and reachable) if mode == "extend" else False,
                reachable=reachable,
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
    # 参照场就是上一场的实测：63 单 / 120 分钟。折算到计划场时长由 evaluate 的
    # planned_orders 负责；改写 reference_orders / reference_minutes 会让同一次返回里
    # 出现两个历史时速（计划 94 单 ÷ 原场 2 小时 = 47）。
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
    recent_all = [row for row in orders
                  if cutoff <= str(row.get("purchased_at", ""))[:10] <= end]
    recent = [row for row in mine if cutoff <= str(row.get("purchased_at", ""))[:10] <= end]
    recent_units = sum(item.get("quantity", 1) for row in recent for item in row.get("items", [])
                       if item.get("sku_id") == sku_id)

    # 整场口径要用的商品组合：按近 8 周实际卖出的件数分，不是拍脑袋各 25%。
    mix_counts = {}
    for row in (recent_all or orders):
        for item in row.get("items", []):
            sku = item.get("sku_id")
            if sku:
                mix_counts[sku] = mix_counts.get(sku, 0) + item.get("quantity", 1)
    mix_total = sum(mix_counts.values()) or 1
    by_sku = {row["sku_id"]: row for row in store.get("products", [])}
    product_mix = []
    for sku, count in mix_counts.items():
        product = by_sku.get(sku)
        if not product or product.get("list_price_usd") is None or product.get("unit_cost_usd") is None:
            continue
        product_mix.append({
            "sku": sku,
            "name": product.get("name") or sku,
            "share": round(count / mix_total, 3),
            "units": count,
            "price": product["list_price_usd"],
            "cost": product["unit_cost_usd"],
        })
    product_mix.sort(key=lambda row: -row["share"])
    return {
        "units_per_order": round(units / len(orders), 2),
        "sku_unit_share": round(my_units / units, 3),
        "sku_order_share": round(my_units / units, 3),
        "late_rate": round(len(late) / len(orders), 4),
        "weekly_units": round(recent_units / 8, 1),
        "product_mix": product_mix,
    }


def narrate(result, params):
    """判决一句话，原因一句话。原因超过两个就只留最硬的那个。"""
    if result.get("mode") == "shrink":
        return {"verdict": "缩短时段", "reason": result["reasons"][0], "tone": "muted"}
    if result.get("mode") == "discount_only":
        return {"verdict": "只打折不值", "reason": result["reasons"][0], "tone": "no"}
    if not result.get("applicable", True):
        return {"verdict": "不涉及", "reason": result["reasons"][0], "tone": "muted"}
    if result.get("feasible") is False and not result.get("blockers"):
        return {"verdict": "先别做", "reason": result["reasons"][0], "tone": "no"}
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
    elif "接满也不够" in blockers:
        reason = (f"整场接满 {result['capacity']:.0f} 单，也够不到保本下限 "
                  f"{result['break_even_total']} 单。")
    else:
        reason = f"库存 {result['inventory']} 件，盖不住按参照场估的 {result['demand_estimate']:.0f} 单。"
    return {"verdict": "先别做", "reason": reason, "tone": "no"}
