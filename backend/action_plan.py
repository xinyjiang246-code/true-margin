"""把一次活动判定翻译成今晚要做的几件事。

引擎给的是"值不值"；店主真正要执行的是"播多久、折扣几档、叫几个人、几点前交承运商"。
这里只重排已经算出来的数，不新增任何费率、口径或假设；每一个数字都能在
activity_threshold.evaluate 的输出或订单表里找到出处。
"""

from datetime import date, datetime, timedelta
from statistics import median

from .activity_threshold import evaluate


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
    # 不加时长时，打包和售后要按"这一场实际播多久"算，不能拿加时那版的单量吓人。
    active = result
    if not adding and minutes_before is not None:
        active = evaluate({**params, "minutes_after": minutes_before})
    demand = float(active.get("total_demand") or 0)
    capacity = float(active.get("capacity") or 0)
    gap = max(0.0, demand - capacity)
    extra_packers = int(-(-gap // pack_per_hour)) if gap else 0
    contribution = result.get("unit_contribution_after")
    late = active.get("after_sales") or {}
    stock = result.get("stock") or {}
    blockers = result.get("blockers") or []
    recommendation = result.get("recommendation")

    items = []

    # 1. 场次：能加就加，卡产能就先按原场播。
    if adding:
        items.append({"label": "场次", "value": f"加到 {_hours(minutes_after)}",
                      "note": f"追加时段每小时卖到 {result.get('threshold_per_hour')} 单就回本，"
                              f"参照场 {result.get('reference_per_hour')} 单，够得到",
                      "jump": "#trace"})
    else:
        threshold = result.get("threshold_per_hour")
        if threshold is None:
            note = "折后每件已经是负贡献，加时长只会放大亏损；先动价格"
        else:
            reason = "产能接不住" if ("产能" in blockers or not result.get("capacity_ok")) else "门槛够不到"
            note = (f"加时门槛是每小时 {threshold} 单、参照场 {result.get('reference_per_hour')} 单；"
                    f"{reason}，先别把时长压上去")
        items.append({"label": "场次", "value": f"按 {_hours(minutes_before)}播",
                      "note": note, "jump": "#trace"})

    # 2. 折扣：净贡献为负就不要再加，回到原折扣。
    if isinstance(contribution, (int, float)) and contribution <= 0:
        items.append({"label": "折扣", "value": f"回到 {discount_before:.0%}",
                      "note": f"按 {discount_after:.0%} 算每单净贡献 {contribution:.2f}，卖一件亏一件",
                      "jump": None})
    else:
        items.append({"label": "折扣", "value": f"保持 {discount_after:.0%}",
                      "note": f"折后每单净贡献 {contribution:.2f}；再让折扣，少赚的就是这部分" if
                              isinstance(contribution, (int, float)) else "折扣没改",
                      "jump": None})

    # 3. 打包：按今晚的预计单量倒推需要几个人。
    if gap and extra_packers:
        items.append({"label": "打包", "value": f"再加 {extra_packers} 个打包位",
                      "note": f"预计 {demand:.0f} 单，{packers} 个人一小时只打 {capacity:.0f} 单，"
                              f"差 {gap:.0f} 单；一个位按每小时 {pack_per_hour:g} 单折算",
                      "jump": "#trace"})
    else:
        items.append({"label": "打包", "value": f"{packers} 个人够",
                      "note": f"预计 {demand:.0f} 单，一小时能打 {capacity:.0f} 单",
                      "jump": "#trace"})

    # 4. 售后：这场卖出去之后要跟几单，占多少时间。
    if late.get("late_orders") is not None:
        items.append({"label": "售后", "value": f"约 {round(late.get('late_orders') or 0)} 单要跟",
                      "note": f"按样本晚到率 {((late.get('late_rate') or 0) * 100):.1f}% 推，"
                              f"额外 {late.get('extra_minutes') or 0} 分钟跟单；这是你的时间",
                      "jump": "#triage"})

    if gap and extra_packers and recommendation == "go":
        headline = f"今晚先补 {extra_packers} 个打包位，再接加时"
    elif gap and extra_packers:
        headline = f"今晚按原场播；加时前先补 {extra_packers} 个打包位"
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
    return plan
