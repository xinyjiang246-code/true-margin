"""在店主没点中快捷档时，多算几套能直接比较的方案。

只动三个店主真的能改的旋钮：播多久、折扣多深、几个人打包；不新增费率或假设。
每套都用 activity_threshold.evaluate 重算，所以页面上的产能、缺口、每单贡献与
主计算完全同源。排序先看还卡不卡，再看缺口，最后才看每单赚多少。
"""

from .activity_threshold import evaluate


def _hours(minutes):
    return f"{float(minutes or 0) / 60:g}"


def _candidate(params, title, note, **changes):
    q = dict(params, **changes)
    # 店主口述的是「这班人取件前能打 N 单」；多叫一个人时按人头等比放大，
    # 否则加人不会改变产能，备选方案会看起来全是白加。
    stated = params.get("pack_capacity")
    old_packers = max(1, int(params.get("packers") or 1))
    new_packers = max(1, int(q.get("packers") or 1))
    if stated and new_packers != old_packers:
        q["pack_capacity"] = round(float(stated) / old_packers * new_packers)
    return {"title": title, "note": note, "params": q}


def build(params, current, limit=4):
    """返回最多 limit 套备选；每套都带能直接落到控件上的参数。"""
    if not isinstance(current, dict) or current.get("status") == "incomplete":
        return []
    base_minutes = float(params.get("minutes_before") or 0)
    minutes = float(params.get("minutes_after") or 0)
    discount = float(params.get("discount_after") or 0)
    before_discount = float(params.get("discount_before") or 0)
    packers = int(params.get("packers") or 1)

    raw = [
        _candidate(params, "加 1 个打包位", "人手 +1，时长和折扣都不动",
                   packers=min(6, packers + 1)),
        _candidate(params, "多播半小时 + 加 1 人", "用时段换产能，门槛会跟着抬",
                   minutes_after=minutes + 30, packers=min(6, packers + 1)),
        _candidate(params, "多播 1 小时，人手不动", "只加时，不加人",
                   minutes_after=minutes + 60),
        _candidate(params, "再加 2 个打包位", "产能拉满，但临时工成本也进门槛",
                   packers=min(8, packers + 2)),
    ]
    if discount > before_discount + 1e-9:
        raw.append(_candidate(params, "折扣收回 3 个点", "少让一点，保住每单贡献",
                              discount_after=max(before_discount, discount - 0.03)))
    if minutes > base_minutes + 1:
        raw.append(_candidate(params, "早半小时收播", "缩短时段，先把利润守住",
                              minutes_after=max(base_minutes, minutes - 30)))

    seen = set()
    rows = []
    for item in raw:
        q = item["params"]
        key = (round(q["minutes_after"], 2), round(q["discount_after"], 4),
               int(q["packers"]), q.get("pack_capacity"))
        if key in seen:
            continue
        seen.add(key)
        result = evaluate(q)
        if result.get("negative_margin"):
            continue
        if not result.get("applicable", True):
            continue
        demand = float(result.get("demand_estimate") or 0)
        capacity = float(result.get("capacity") or 0)
        gap = max(0.0, demand - capacity)
        blockers = list(result.get("blockers") or [])
        contribution = float(result.get("unit_contribution_after") or 0)
        rows.append({
            "title": item["title"],
            "note": item["note"],
            "params": {key: q.get(key) for key in
                       ("minutes_after", "discount_after", "packers", "pack_capacity")
                       if q.get(key) is not None},
            "minutes_after": q["minutes_after"],
            "discount_after": q["discount_after"],
            "packers": q["packers"],
            "capacity": round(capacity, 1),
            "demand": round(demand, 1),
            # 差单是整数：34.5 单的缺口，说「还差 35 单」比「还差 34.5 单」可执行。
            "gap_orders": int(-(-gap // 1)),
            "unit_contribution": round(contribution, 2),
            "break_even_total": result.get("break_even_total"),
            "threshold_per_hour": result.get("threshold_per_hour"),
            "blockers": blockers,
            "verdict": _verdict(result, gap, blockers),
            "why": _why(q, result, gap, blockers, demand, capacity, contribution),
        })

    severity = {"接满也不够": 3, "经济门槛": 2, "折扣单改": 2, "打包能力": 1, "库存": 1}
    rows.sort(key=lambda row: (len(row["blockers"]),
                               max([severity.get(name, 1) for name in row["blockers"]] or [0]),
                               row["gap_orders"], -row["unit_contribution"]))
    return rows[:limit]


def _verdict(result, gap, blockers):
    if result.get("negative_margin"):
        return "卖一单亏一单"
    if not blockers:
        return "接得住"
    if "接满也不够" in blockers:
        return "接满也不够"
    if "经济门槛" in blockers:
        return "经济门槛过不去"
    if "打包能力" in blockers:
        return f"还差 {gap:.0f} 单"
    if "折扣单改" in blockers:
        return "只打折不划算"
    return "、".join(blockers)


def _why(params, result, gap, blockers, demand, capacity, contribution):
    text = (f'{_hours(params["minutes_after"])} 小时 / '
            f'{params["discount_after"]:.0%} / {params["packers"]} 人：'
            f'能接 {capacity:.0f} 单')
    if gap:
        text += f'，按历史折算 {demand:.0f} 单还差 {gap:.0f} 单'
    else:
        text += f'，覆盖历史折算 {demand:.0f} 单'
    text += f'；每单净贡献 ${contribution:.2f}，保本 {result.get("break_even_total")} 单'
    threshold = result.get("threshold_per_hour")
    if "经济门槛" in blockers and threshold is not None:
        text += f'；每小时要卖 {threshold:.0f} 单，参照场只有 {result.get("reference_per_hour"):.0f} 单'
    elif "打包能力" in blockers:
        text += f'；这个窗口就是接不住 {demand:.0f} 单'
    return text + "。"
