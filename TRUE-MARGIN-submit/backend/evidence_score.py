"""证据强度：给「这单的凭证够不够硬」打分，不给结论打置信度。

结论是确定性算出来的，1+1 不需要置信度；真正不确定的是**证据**：
凭证齐不齐、是不是店主给的、时间对不对得上、几份之间矛不矛盾。
四项按规则插件的权重加总，分数线由店铺口径决定：

- ≥ claim_at：可以拿去平台申诉
- ≥ close_at：可以结案，但只能对内
- 低于 close_at：先别结案，缺什么补什么
"""

ORDER_KIND_ORDER = {"handoff_receipt": 0, "first_scan": 1, "transport_history": 2}
BAND_LABELS = {
    "claim": "证据够硬，可以对外申诉",
    "close": "够结案，不建议对外申诉",
    "insufficient": "证据还不够，先补齐",
}


def _stamp(value):
    text = (value or "").strip()
    return text.replace(" ", "T") if text else ""


def _in_window(receipt, order):
    observed = _stamp(receipt.get("observed_at"))
    start = _stamp(order.get("approved_at") or order.get("purchased_at"))
    end = _stamp(order.get("delivered_at"))
    if not observed or not start or not end:
        return False, "事件时间、审核时间或送达时间缺一个，无法判断"
    if len(observed) <= 10:
        return False, "事件时间只到日期，没有具体时刻"
    return start <= observed <= end, f"{observed.replace('T', ' ')} 是否落在 {start[:10]} 到 {end[:10]} 之间"


def _origin(receipts):
    if not receipts:
        return False, "还没有收到任何凭证"
    for item in receipts:
        origin = str(item.get("origin") or "")
        source = str(item.get("source") or "").strip()
        if origin not in ("operator_provided", "manual", "import"):
            return False, "有凭证来自演示替身，不能当店主提供"
        if not source:
            return False, "有凭证没写出处"
        if "演示" in source or source.lower().startswith("demo"):
            return False, "有凭证的出处写着演示数据"
    return True, "都由店主提供并写了出处"


def _consistent(receipts, order):
    if not receipts:
        return False, "还没有凭证，谈不上互相印证"
    if len(receipts) < 2:
        return True, "只有一份凭证，不涉及互相印证"
    kinds = [item.get("kind") for item in receipts]
    if len(set(kinds)) != len(kinds):
        return False, "同一种凭证登记了不止一份"
    ordered = [ORDER_KIND_ORDER.get(kind, 9) for kind in kinds]
    if ordered != sorted(ordered):
        return False, "凭证的先后顺序和事实相反"
    stamps = [_stamp(item.get("observed_at")) for item in receipts]
    if len(set(stamps)) != len(stamps):
        return False, "两份凭证的时间一模一样，分不出先后"
    return True, "先后与种类对得上"


def score(order, items, receipts, config):
    """items 是这一单要求/已收到的凭证清单，receipts 是同单已登记凭证。"""
    weights = config["weights"]
    total = config["total"]
    required = [item for item in items or [] if item.get("status") != "extra"]
    received = [item for item in required if item.get("status") == "received_unverified"]
    ratio = (len(received) / len(required)) if required else 0.0
    complete = bool(required) and len(received) == len(required)

    ok_origin, note_origin = _origin(receipts)
    ok_window = bool(receipts)
    window_notes = []
    for item in receipts:
        ok, note = _in_window(item, order)
        ok_window = ok_window and ok
        window_notes.append(note)
    ok_consistent, note_consistent = _consistent(receipts, order)

    reasons = [
        {"key": "complete", "label": "齐", "ok": complete,
         "points": round(weights["complete"] * ratio, 1), "max": weights["complete"],
         "note": f"要求 {len(required)} 项，已收到 {len(received)} 项" if required else "这一单没有要求凭证"},
        {"key": "origin", "label": "源", "ok": ok_origin,
         "points": weights["origin"] if ok_origin else 0, "max": weights["origin"], "note": note_origin},
        {"key": "window", "label": "窗", "ok": ok_window,
         "points": weights["window"] if ok_window else 0, "max": weights["window"],
         "note": "；".join(window_notes) if window_notes else "还没有凭证时间可核"},
        {"key": "consistency", "label": "一致", "ok": ok_consistent,
         "points": weights["consistency"] if ok_consistent else 0, "max": weights["consistency"],
         "note": note_consistent},
    ]
    value = round(sum(item["points"] for item in reasons) / total * 100)
    # 齐、窗、一致是能不能结案的必要条件：三样缺一样，这单的证据就证明不了什么。
    gate = complete and ok_window and ok_consistent
    # 对外申诉还要「源」也过：平台先问这张图哪来的，分数再高也补不了。
    if gate and ok_origin and value >= config["claim_at"]:
        band = "claim"
    elif gate and value >= config["close_at"]:
        band = "close"
    else:
        band = "insufficient"
    gaps = [item["label"] for item in reasons if not item["ok"]]
    return {"score": value, "band": band, "label": BAND_LABELS[band],
            "gap": ("缺：" + "、".join(gaps)) if gaps else "四项都过",
            "close_at": config["close_at"], "claim_at": config["claim_at"],
            "reasons": reasons}
