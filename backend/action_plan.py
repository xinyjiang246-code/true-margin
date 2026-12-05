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
    """今晚出的单，最晚什么时候要交给承运商。

    承诺时效取订单表里"下单→承诺送达"的中位数，运输时效取"交承运商→送达"的中位数；
    两者都来自本店历史，不做外部假设。缺字段时返回 None，宁可不说。
    """
    rows = store.get("orders") or []
    promise = _median_days(rows, "purchased_at", "estimated_delivery_at")
    transit = _median_days(rows, "carrier_handoff_at", "delivered_at")
    night = _stamp(session_date or store.get("history_end"))
    if promise is None or transit is None or night is None:
        return None
    ship_by = night + timedelta(days=round(promise - transit))
    return {"ship_by": ship_by.date().isoformat(),
            "promise_days": round(promise, 1), "transit_days": round(transit, 1)}


def build(result, params, store, session_date=None):
    if not isinstance(result, dict) or result.get("applicable") is False:
        return None

    minutes_before = params.get("minutes_before")
    minutes_after = params.get("minutes_after")
    discount_before = params.get("discount_before")
    discount_after = params.get("discount_after")
    packers = params.get("packers") or 1
    pack_per_hour = params.get("pack_per_hour") or 12

    adding = bool(result.get("applicable", True)) and (result.get("recommendation") == "go"
                                                       and result.get("capacity_ok") and result.get("stock_ok"))
    share = min(1.0, max(0.0, float(params.get("sku_order_share") or 1.0)))
    hours_before = float(minutes_before or 0) / 60

    # 加时那一版的缺口：只用来提示"要加时还差几个打包位"，不当成今晚的单量。
    hyp_demand = float(result.get("total_demand") or 0)
    hyp_capacity = float(result.get("capacity") or 0)
    hyp_gap = max(0.0, hyp_demand - hyp_capacity)
    hyp_packers = int(-(-hyp_gap // pack_per_hour)) if hyp_gap else 0

    if adding:
        demand, capacity, late = hyp_demand, hyp_capacity, result.get("after_sales") or {}
    else:
        # 不加时，打包和售后按这一场实际播多久算：单量按参照场折算，产能按打包位 × 每小时单量，
        # 都和 activity_threshold 里用的是同一组参数。
        demand = float(params.get("reference_orders") or 0) * \
            (hours_before / (float(params.get("reference_minutes") or 120) / 60)) * share
        capacity = packers * pack_per_hour * hours_before
        count = demand * float(params.get("late_rate") or 0)
        late = {"late_rate": float(params.get("late_rate") or 0), "late_orders": round(count, 1),
                "extra_minutes": round(count * float(params.get("minutes_per_late_case") or 12))}
    gap = max(0.0, demand - capacity)
    extra_packers = int(-(-gap // pack_per_hour)) if gap else 0
    contribution = result.get("unit_contribution_after")
    stock = result.get("stock") or {}
    blockers = result.get("blockers") or []
    recommendation = result.get("recommendation")

    items = []

    # 1. 场次：能加就加；卡产能时把"还差几个打包位"直接写在理由里。
    if adding:
        items.append({"label": "场次", "value": f"加到 {_hours(minutes_after)}",
                      "note": f"每小时做到 {result.get('threshold_per_hour')} 单就回本",
                      "jump": "#trace"})
    else:
        threshold = result.get("threshold_per_hour")
        if threshold is None:
            note = "折后每件已经是负贡献，加时长只会放大亏损；先动价格"
        elif hyp_packers:
            note = (f"加时要 {hyp_demand:.0f} 单，今晚只接得住 {hyp_capacity:.0f} 单；"
                    f"先补 {hyp_packers} 个位")
        else:
            note = f"加时门槛每小时 {threshold} 单，参照场 {result.get('reference_per_hour')} 单，够不到"
        items.append({"label": "场次", "value": f"按 {_hours(minutes_before)}播",
                      "note": note, "jump": "#trace"})

    # 2. 折扣：净贡献为负就不要再加，回到原折扣。
    if isinstance(contribution, (int, float)) and contribution <= 0:
        items.append({"label": "折扣", "value": f"回到 {discount_before:.0%}",
                      "note": f"按 {discount_after:.0%} 算每单净贡献 {contribution:.2f}，卖一件亏一件",
                      "jump": None})
    else:
        items.append({"label": "折扣", "value": f"保持 {discount_after:.0%}",
                      "note": f"折后每单赚 {contribution:.2f}" if
                              isinstance(contribution, (int, float)) else "折扣没改",
                      "jump": None})

    # 3. 打包：按今晚的预计单量倒推需要几个人。
    if gap and extra_packers:
        items.append({"label": "打包", "value": f"再加 {extra_packers} 个打包位",
                      "note": f"预计 {demand:.0f} 单，{packers} 个人只打 {capacity:.0f} 单，差 {gap:.0f} 单",
                      "jump": "#trace"})
    elif not adding and hyp_packers:
        items.append({"label": "打包", "value": f"{packers} 个人够",
                      "note": f"今晚预计 {demand:.0f} 单，{packers} 个人能打 {capacity:.0f} 单；"
                              f"加到 {_hours(minutes_after)}要 {hyp_demand:.0f} 单，还差 {hyp_packers} 个位",
                      "jump": "#trace"})
    else:
        items.append({"label": "打包", "value": f"{packers} 个人够",
                      "note": f"预计 {demand:.0f} 单，一小时能打 {capacity:.0f} 单",
                      "jump": "#trace"})

    # 4. 售后：这场卖出去之后要跟几单，占多少时间。
    if late.get("late_orders") is not None:
        items.append({"label": "售后", "value": f"约 {round(late.get('late_orders') or 0)} 单要跟",
                      "note": f"晚到率 {((late.get('late_rate') or 0) * 100):.1f}%，"
                              f"多花 {late.get('extra_minutes') or 0} 分钟跟单",
                      "jump": "#triage"})

    if adding:
        headline = f"今晚可以加到 {_hours(minutes_after)}"
    elif hyp_packers:
        headline = f"今晚 {_hours(minutes_before)}；先补 {hyp_packers} 个打包位再谈加时"
    elif recommendation == "go":
        headline = f"今晚可以加到 {_hours(minutes_after)}"
    else:
        headline = f"今晚按 {_hours(minutes_before)}播，把折扣守住"

    plan = {"headline": headline, "items": items}
    deadline = shipping_deadline(store, session_date)
    if deadline:
        plan["deadline"] = deadline
        if stock.get("remaining") is not None:
            plan["deadline"]["note"] = (f"本店承诺 {deadline['promise_days']:g} 天送达、路上走 "
                                       f"{deadline['transit_days']:g} 天；按数据截止日起算，最晚这天交承运商")
    # 供执行单复用的原始数（与上面 items 同一套口径），避免执行单与判定不一致。
    plan["facts"] = {
        "adding": adding,
        "duration_minutes": minutes_after if adding else minutes_before,
        "discount": discount_before if (isinstance(contribution, (int, float)) and contribution <= 0)
                    else discount_after,
        "demand": demand, "capacity": capacity,
        "sku_units": round(demand * (params.get("units_per_order") or 1)
                           * (params.get("sku_unit_share") or 1)),
        "late_orders": late.get("late_orders"),
        "extra_packers": extra_packers,
    }
    return plan
