"""把一次活动判定翻译成今晚要做的几件事。

引擎给的是"值不值"；店主真正要执行的是"播多久、折扣几档、叫几个人、几点前交承运商"。
这里只重排已经算出来的数，不新增任何费率、口径或假设；每一个数字都能在
activity_threshold.evaluate 的输出或订单表里找到出处。
"""

from datetime import date, datetime, timedelta
from statistics import median


def _hours(minutes):
    minutes = float(minutes or 0)
    return f"{minutes / 60:g} 小时"


def _stamp(value):
    if isinstance(value, datetime):
        return value
    text = str(value or "").strip().replace("T", " ")
    for pattern in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, pattern)
        except ValueError:
            continue
    return None


def _median_days(rows, first, second):
    spans = []
    for row in rows:
        start, end = _stamp(row.get(first)), _stamp(row.get(second))
        if start and end and end >= start:
            spans.append((end - start).total_seconds() / 86400)
    return median(spans) if spans else None


def shipping_deadline(store, session_date):
    """这一场出的单，最晚什么时候要交给承运商。

    优先用店铺/活动自己的交运规则（shipping_rule），没有才用订单表里的中位时效：
    「下单→承诺送达」减「交承运商→送达」。算出来的日期不能早于活动当天；
    缺字段时返回 None，宁可写「待确认」，也不给一个比活动还早的日期。
    """
    night = _stamp(session_date or store.get("history_end"))
    if night is None:
        return None
    rule = store.get("shipping_rule") or {}
    promise, transit = rule.get("promise_days"), rule.get("transit_days")
    if promise is None or transit is None:
        rows = store.get("orders") or []
        promise = _median_days(rows, "purchased_at", "estimated_delivery_at")
        transit = _median_days(rows, "carrier_handoff_at", "delivered_at")
        source = "订单表历史中位数"
    else:
        source = rule.get("source") or "店铺交运规则"
    if promise is None or transit is None:
        return None
    offset = max(0, round(float(promise) - float(transit)))
    ship_by = night + timedelta(days=offset)
    return {"ship_by": ship_by.date().isoformat(),
            "promise_days": round(float(promise), 1), "transit_days": round(float(transit), 1),
            "source": source, "offset_days": offset}


def build(result, params, store, session_date=None):
    """把判定翻译成今晚这一版要做的事。

    只引用「被选中那一版」的数：判定不加时，就不拿加时版的单量和库存说话；
    交运日期从这场活动的日期起算，不能早于活动当天。
    """
    if not isinstance(result, dict) or result.get("applicable") is False:
        return None

    minutes_before = params.get("minutes_before") or 0
    minutes_after = params.get("minutes_after") or 0
    discount_before = params.get("discount_before")
    discount_after = params.get("discount_after")
    packers = params.get("packers") or 1
    pack_per_hour = params.get("pack_per_hour") or 12
    inventory = params.get("inventory")

    recommend = result.get("recommendation")
    adding = bool(result.get("applicable", True)) and recommend == "go" \
        and result.get("capacity_ok") and result.get("stock_ok")
    # 执行单只引用用户确认的那一版：时长、折扣都用这一版，不悄悄换回原方案。
    duration = minutes_after

    contribution = result.get("unit_contribution_after")
    # 这一版每单净贡献为负：不给执行单，避免店主照着「卖一单亏一单」的方案备货。
    if isinstance(contribution, (int, float)) and contribution <= 0:
        return None
    discount = discount_after

    # 需求只有「参照场折算」这一种，且明确未验证；不是预测，也不拿门槛当需求。
    demand = float(result.get("demand_estimate") or params.get("reference_orders") or 0)
    capacity = float(result.get("capacity") or 0)
    backlog = int(result.get("backlog_orders") or 0)
    stated_capacity = params.get("pack_capacity")
    window = float(result.get("capacity_window_minutes") or duration or 0)
    gap = max(0.0, demand - capacity)
    extra_packers = int(-(-gap // pack_per_hour)) if gap else 0
    # 经济门槛过不去时，补人只是把「发不完」换成「发得完但亏」：
    # 这类方案不能给「先补 N 个位再开播」，否则和上方的「先别做」互相打架。
    blockers = list(result.get("blockers") or [])
    gate_blocked = "经济门槛" in blockers
    threshold = result.get("threshold_per_hour") or result.get("threshold_orders")
    reference_rate = result.get("reference_per_hour")

    sku_units = round(demand * (params.get("units_per_order") or 1)
                      * (params.get("sku_unit_share") or 1))
    remaining = None if inventory is None else max(0, int(inventory) - sku_units)

    late = result.get("after_sales") or {}
    items = []

    if adding:
        items.append({"label": "场次", "value": f"加到 {_hours(minutes_after)}",
                      "note": f"整场保本下限 {result.get('break_even_total')} 单", "jump": "#trace"})
    else:
        if result.get("mode") == "discount_only":
            note = (f"只打折：每个原有订单少赚，整场要多卖 {result.get('break_even_extra')} 单才补回来")
        elif gate_blocked:
            note = (f"整场保本下限 {result.get('break_even_total')} 单，追加时段每小时要卖 "
                    f"{float(threshold or 0):.0f} 单、参照场只有 {float(reference_rate or 0):.0f} 单，"
                    "加时这笔账本身不成立")
        elif gap:
            note = (f"按参照场约 {demand:.0f} 单，这个打包窗口只接得住 {capacity:.0f} 单；"
                    f"要先补 {extra_packers} 个位")
        elif recommend == "go":
            note = f"整场保本下限 {result.get('break_even_total')} 单，这个窗口接得住"
        else:
            note = f"整场保本下限 {result.get('break_even_total')} 单，参照场 {demand:.0f} 单，够不到"
        items.append({"label": "场次", "value": f"按 {_hours(minutes_after)}播",
                      "note": note, "jump": "#trace"})

    if result.get("mode") == "discount_only":
        items.append({"label": "折扣", "value": f"守住 {discount_before:.0%}",
                      "note": f"再让到 {discount_after:.0%}，每单少赚 "
                              f"{max(0.0, (result.get('unit_contribution_before') or 0) - (contribution or 0)):.2f}",
                      "jump": None})
    else:
        items.append({"label": "折扣", "value": f"保持 {discount_after:.0%}",
                      "note": f"折后每单赚 {contribution:.2f}" if isinstance(contribution, (int, float)) else "折扣没改",
                      "jump": None})

    if gap and extra_packers and gate_blocked:
        # 补人能把窗口抬上去，但抬的是「发得完」，不是「划得来」。这一格必须说实话。
        pack_note = (f"{window:.0f} 分钟窗口现在只接得住 {capacity:.0f} 单；"
                     f"补到 {packers + extra_packers} 人能接 {demand:.0f} 单，"
                     f"但每小时仍要卖 {float(threshold or 0):.0f} 单才回本")
        items.append({"label": "打包", "value": "先不加人",
                      "note": pack_note, "jump": "#trace"})
    elif gap and extra_packers:
        pack_note = (f"你说取件前能打 {float(stated_capacity):.0f} 单、已压 {backlog} 单，"
                     f"只剩 {capacity:.0f} 单" if stated_capacity
                     else f"{window:.0f} 分钟窗口，{packers} 人只接得住 {capacity:.0f} 单")
        items.append({"label": "打包", "value": f"再加 {extra_packers} 个打包位",
                      "note": f"{pack_note}，按参照场差 {gap:.0f} 单",
                      "jump": "#trace"})
    else:
        backlog_note = f"；开播前已压 {backlog} 单" if backlog else ""
        items.append({"label": "打包", "value": f"{packers} 个人够",
                      "note": f"{window:.0f} 分钟窗口能接 {capacity:.0f} 单，按参照场 {demand:.0f} 单"
                              f"{backlog_note}",
                      "jump": "#trace"})

    if late.get("late_orders") is not None:
        items.append({"label": "售后", "value": f"约 {round(late.get('late_orders') or 0)} 单要跟",
                      "note": f"晚到率 {((late.get('late_rate') or 0) * 100):.1f}%，"
                              f"多花 {late.get('extra_minutes') or 0} 分钟跟单",
                      "jump": "#triage"})

    if gate_blocked and not adding:
        # 结论与主页面同源：门槛高于参照时，加人、加时都补不上这笔账。
        headline = (f"今晚 {_hours(minutes_after)} 这笔账不成立：每小时要卖 "
                    f"{float(threshold or 0):.0f} 单，参照场只有 {float(reference_rate or 0):.0f} 单")
    elif gap and extra_packers:
        headline = (f"今晚 {_hours(minutes_after)}；先补 {extra_packers} 个打包位再开播"
                    if adding else
                    f"今晚 {_hours(minutes_after)} 接不住 {demand:.0f} 单；先补 {extra_packers} 个打包位")
    elif adding:
        headline = f"今晚可以加到 {_hours(minutes_after)}"
    elif result.get("mode") == "discount_only":
        headline = f"今晚按 {_hours(minutes_after)}播，折扣守住 {discount_before:.0%}"
    elif recommend == "go":
        headline = f"今晚可以加到 {_hours(minutes_after)}"
    else:
        headline = f"今晚按 {_hours(minutes_after)}播，把折扣守住"

    plan = {"headline": headline, "items": items}
    deadline = shipping_deadline(store, session_date)
    if deadline:
        plan["deadline"] = deadline
        plan["deadline"]["note"] = (f"从这一场（{session_date}）起算：承诺 "
                                    f"{deadline['promise_days']:g} 天送达、路上 "
                                    f"{deadline['transit_days']:g} 天")
    else:
        plan["deadline"] = {"ship_by": None, "pending": True,
                            "note": "订单表里没有完整的承诺/运输时效，交运日期待确认"}

    plan["facts"] = {
        "adding": adding,
        "session_date": session_date,
        "duration_minutes": duration,
        "discount": discount,
        "demand": demand,
        "capacity": capacity,
        "sku_units": sku_units,
        "inventory": inventory,
        "inventory_remaining": remaining,
        "late_orders": late.get("late_orders"),
        # 门槛过不去时，执行单不推「加几个位」：加人也改不了这笔账。
        "extra_packers": 0 if gate_blocked else extra_packers,
        "gate_blocked": gate_blocked,
        "break_even_total": result.get("break_even_total"),
        "break_even_extra": result.get("break_even_extra"),
    }
    return plan
