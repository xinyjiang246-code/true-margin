"""Scripted stand-in for the model, so the page can be shown without any API call.

The stub reads the tool payloads returned so far and writes a conclusion from those exact
numbers, which keeps the figure-traceability check meaningful. It is never a real model.
"""

import json

def _pct(value):
    if value is None:
        return "—"
    shown = value * 100
    return f"{shown:.1f}%" if shown < 10 else f"{shown:.0f}%"


def _context(messages):
    for message in messages:
        if message.get("role") == "user":
            try:
                return json.loads(message.get("content") or "{}")
            except ValueError:
                return {}
    return {}


def _results(messages):
    out = []
    for message in messages:
        if message.get("role") == "tool":
            try:
                out.append(json.loads(message.get("content") or "{}"))
            except ValueError:
                out.append({})
    return out


def _call(name, **arguments):
    return {"content": "", "tool_calls": [{"name": name, "arguments": arguments}]}


def scripted_planner():
    calls = {"turn": 0}

    def planner(messages):
        calls["turn"] += 1
        turn = calls["turn"]
        context = _context(messages)
        evidence = [item for item in context.get("late_orders") or []]
        supplement = context.get("supplement")

        if supplement:
            if turn == 1:
                return {"content": "先读这单的时间线，看补充记录落在哪一段。",
                        "tool_calls": [{"name": "read_order_timeline",
                                        "arguments": {"ref": context.get("required_review_ref") or evidence[0]["ref"]}}]}
            return _finish_after_supplement(messages, context)

        if turn == 1:
            return {"content": "先看这款商品和全店在同一窗口内的数字。",
                    "tool_calls": [{"name": "sku_stats", "arguments": {}}]}
        if turn == 2:
            return _call("store_baseline")
        if turn == 3 and evidence:
            return _call("read_order_timeline", ref=evidence[0]["ref"])
        if turn == 4 and len(evidence) > 1:
            return _call("read_order_timeline", ref=evidence[1]["ref"])
        return _finish(messages, context, evidence)

    return planner


def _digest(messages, context):
    """Collect tool payloads, pairing each order timeline with the ref the stub asked for."""
    stats, baseline, orders = dict(context.get("summary") or {}), {}, {}
    pending = None
    for message in messages:
        if message.get("role") == "assistant":
            calls = message.get("tool_calls") or []
            if calls:
                arguments = calls[0].get("function", {}).get("arguments") or "{}"
                try:
                    pending = json.loads(arguments).get("ref")
                except ValueError:
                    pending = None
        elif message.get("role") == "tool":
            try:
                payload = json.loads(message.get("content") or "{}")
            except ValueError:
                continue
            if "ref" in payload and "days_late" in payload:
                orders[pending or payload["ref"]] = payload
            elif "store_orders" in payload:
                baseline = payload
            elif "monthly" in payload:
                stats.update(payload)
    return stats, baseline, orders


def scripted_activity(store):
    """Stand-in for the activity-page extractor: same JSON protocol, keyword rules.

    It is never presented as a real model; the page labels the source.
    """
    names = {row["sku_id"]: row.get("name", row["sku_id"]) for row in store.get("products", [])}

    def planner(messages):
        payload = _context(messages)
        question = str(payload.get("question") or "")
        current = dict(payload.get("current") or {})
        params = {"sku": current.get("sku"), "minutes_after": current.get("minutes_after"),
                  "discount_after": current.get("discount_after"), "packers": current.get("packers")}
        for sku, name in names.items():
            if not name:
                continue
            tokens = [name] + [part for part in name.replace("·", " ").split() if len(part) > 1]
            if any(token in question for token in tokens):
                params["sku"] = sku
        if any(word in question for word in ("多叫", "叫一个", "叫个人", "请个人", "请人", "临时工", "加一个人", "加个人", "人手")):
            params["packers"] = 3
        elif any(word in question for word in ("搭档", "对象", "我老公", "我老婆")):
            params["packers"] = 2
        if not any(word in question for word in ("播", "直播", "折扣", "优惠", "让利", "打包", "主推", "库存", "清")):
            return {"understood": False, "missing": [],
                    "question": "这台计算器只回答直播时长、折扣和人手。要不要先说说这场直播你打算怎么改？",
                    "note": ""}
        if any(word in question for word in ("两小时", "2 小时", "2小时")):
            params["minutes_after"] = 240
        elif any(word in question for word in ("一小时", "1 小时", "1小时", "多播", "再播", "延长")):
            params["minutes_after"] = 180
        if any(word in question for word in ("五个点", "5 个点", "再让五", "20%")):
            params["discount_after"] = 0.20
        elif any(word in question for word in ("三个点", "3 个点", "再让三", "18%")):
            params["discount_after"] = 0.18
        if any(word in question for word in ("临时工", "请个人", "叫个人", "加一个人")):
            params["packers"] = 3
        elif any(word in question for word in ("搭档", "对象", "我老公", "我老婆")):
            params["packers"] = 2
        if any(word in question for word in ("主推", "哪款", "推哪")) and params["sku"] == current.get("sku"):
            named = any(name and any(token in question for token in
                                     [name] + [part for part in name.replace("·", " ").split() if len(part) > 1])
                        for name in names.values())
            if len(names) > 1 and not named:
                return {"understood": False, "missing": ["sku"],
                        "question": "要主推哪一款？先在下面选一个商品，或者说出款名。",
                        "note": ""}
        label = names.get(params["sku"]) or params["sku"]
        return {"understood": True, "sku": params["sku"], "minutes_after": params["minutes_after"],
                "discount_after": params["discount_after"], "packers": params["packers"],
                "missing": [],
                "note": f"{label}，播 {int(params['minutes_after'] or 0) // 60} 小时，"
                        f"折扣 {float(params['discount_after'] or 0):.0%}，"
                        f"打包 {'就我俩' if params['packers'] == 1 else '搭档不播' if params['packers'] == 2 else '请临时工'}。"}

    return planner


def _finish(messages, context, evidence):
    stats, baseline, orders = _digest(messages, context)
    monthly = stats.get("monthly") or []
    reviews = stats.get("reviews") or {}
    store_reviews = baseline.get("store_reviews") or {}
    parts = [
        f"本期共 {stats.get('orders')} 笔订单，{stats.get('comparable')} 笔可比较，"
        f"{stats.get('late')} 笔晚到，{stats.get('missing_delivery_dates')} 笔缺送达日期，这部分不进晚到率的分母。",
        f"晚到率 {_pct(stats.get('late_rate'))}，同期全店 {_pct(baseline.get('store_late_rate'))}"
        f"（{baseline.get('store_orders')} 单可比）。",
    ]
    if monthly:
        parts.append("分月是 " + "、".join(f"{int(item['month'][5:])} 月 {item['orders']} 笔" for item in monthly)
                     + "。")
        if len(monthly) <= 3:
            parts.append("只有三个月、样本不大，波动可能只是噪声。")
    if reviews.get("count"):
        parts.append(f"评价 {reviews.get('count')} 条，均分 {reviews.get('average')}，{reviews.get('low')} 条 ≤3 分；"
                     f"同期全店 {store_reviews.get('average')}（{store_reviews.get('count')} 条）。"
                     "这是同一时段的对比，不能判断评分趋势。")
    lines = [f"{ref} 实际比预计晚 {item.get('days_late')} 天"
             for ref, item in orders.items() if item.get("days_late")]
    if lines:
        parts.append("；".join(lines) + "。")
    parts.append("时间间隔本身不代表责任归属，现在只能说观察到了晚到，不能说晚到就是单量下降的原因。")
    refs = [ref for ref in orders] or [item["ref"] for item in evidence]
    checks = [
        {"kind": "carrier_trace", "refs": refs},
        {"kind": "handoff_receipt", "refs": refs},
    ]
    return {"content": "",
            "tool_calls": [{"name": "finish", "arguments": {
                "diagnosis": "".join(parts), "cites": refs, "next_checks": checks}}]}


def _finish_after_supplement(messages, context):
    stats, baseline, orders = _digest(messages, context)
    supplement = context.get("supplement") or {}
    refs = list(orders) or [context.get("required_review_ref")]
    minutes = supplement.get("minutes_from_historical_handoff")
    when = (supplement.get("observed_at") or "").replace("T", " ")[5:16]
    kind = {"carrier_trace": "承运商首次扫描", "handoff_receipt": "仓库交接回执"}.get(
        supplement.get("kind"), supplement.get("kind"))
    offset = f"，与历史交接相差 {abs(minutes)} 分钟" if minutes is not None else ""
    source = "演示记录" if supplement.get("origin") == "demo" else "店主提供的记录"
    text = (f"这笔订单已收到一条{kind}记录（{source}，{when}{offset}），原件待核。"
            "完整运输轨迹仍需调取。单条记录不足以判断延迟发生在哪一段。")
    return {"content": "", "tool_calls": [{"name": "finish", "arguments": {
        "diagnosis": text, "cites": refs,
        "next_checks": [{"kind": "verify_supplement", "refs": refs},
                        {"kind": "carrier_trace", "refs": refs}]}}]}
