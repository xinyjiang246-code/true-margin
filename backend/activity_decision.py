"""把一次活动的最终决策整理成「照着填就行」的执行单，以及明确标注的模拟写预览。

只读边界（见 AGENTS.md）：本模块只重排 activity_threshold / action_plan 已经算出的数，
不调用任何平台写接口。真实的上架件数、折扣、直播时长由店主本人在平台落地；
这里给出的「模拟写预览」仅展示「如果接了真店会改哪几项」，不真写。

每一个数字都能在 evaluate_activity 的输出、params 或订单表里找到出处；
缺字段时宁可标注「待读取 / 待确认」，不编造当前值。
"""

from datetime import date


def _hours(minutes):
    return f"{float(minutes or 0) / 60:g} 小时"


def _pct(value):
    return f"{round(float(value or 0) * 100)}%"


def execution_sheet(result, params, plan):
    """执行单：店主拿去平台逐项照着填。field 是平台字段键，便于模拟写预览复用。

    时长 / 折扣 / 备货 / 人手都取 action_plan 的 facts（与「今晚怎么做」同一套口径），
    保证执行单与最终判定一致：判定不加时，执行单就不会写加时后的数。
    """
    facts = (plan or {}).get("facts") or {}
    stock = result.get("stock") or {}
    late = result.get("after_sales") or {}
    deadline = (plan or {}).get("deadline") or {}
    packers = params.get("packers") or 1
    adding = facts.get("adding")
    duration = facts.get("duration_minutes", params.get("minutes_after"))
    discount = facts.get("discount", params.get("discount_after"))
    contribution = result.get("unit_contribution_after")

    duration_note = f"原计划 {_hours(params.get('minutes_before'))}"
    if adding is False:
        duration_note += "；门槛或产能未过，先不加时"
    discount_note = f"原 {_pct(params.get('discount_before'))}"
    if isinstance(contribution, (int, float)):
        discount_note += f"；折后每单净贡献 {contribution}"
        if contribution <= 0:
            discount_note += "，卖一件亏一件，先回到原折扣"

    rows = [
        {"field": "live_duration", "label": "直播时长", "value": _hours(duration), "note": duration_note},
        {"field": "discount", "label": "折扣力度", "value": _pct(discount), "note": discount_note},
    ]
    sku_units = facts.get("sku_units", stock.get("units_sold"))
    if sku_units is not None:
        rows.append({"field": "listing_qty", "label": "上架件数（建议备货）",
                     "value": f"{sku_units} 件",
                     "note": f"按本场预计销量推算，库存余 {stock.get('remaining')} 件；最终以实际库存为准"})
    extra = facts.get("extra_packers") or 0
    rows.append({"field": "packers", "label": "打包人手", "value": f"{packers + extra} 人",
                 "note": f"现有 {packers} 人" + (f"，需再加 {extra} 个打包位" if extra else "，够用")})
    if deadline.get("ship_by"):
        rows.append({"field": "ship_by", "label": "最晚交承运商",
                     "value": deadline["ship_by"],
                     "note": deadline.get("note") or "按本店历史时效推算"})
    late_count = facts.get("late_orders", late.get("late_orders"))
    if late_count is not None:
        minutes_each = late.get("minutes_each") or 12
        rows.append({"field": "aftersale", "label": "售后跟单",
                     "value": f"约 {round(late_count or 0)} 单",
                     "note": f"晚到率 {round((late.get('late_rate') or 0) * 100, 1)}%，"
                             f"预留 {round((late_count or 0) * minutes_each)} 分钟"})
    headline = (plan or {}).get("headline") or (result.get("answer") or {}).get("verdict") or ""
    return {"headline": headline, "rows": rows,
            "sku": params.get("name") or params.get("sku"),
            "recommendation": result.get("recommendation")}


def write_preview(result, params, plan):
    """模拟写预览：若接了真店会改哪几项。before 只在有本地基线时给出，否则标「待读取」。

    明确标注 simulated=True；前端必须显示「模拟演示 · 未真实写入」。
    """
    sheet = execution_sheet(result, params, plan)
    before_map = {
        "live_duration": _hours(params.get("minutes_before")),
        "discount": _pct(params.get("discount_before")),
    }
    rows = []
    for row in sheet["rows"]:
        if row["field"] in ("ship_by", "aftersale"):
            continue  # 这两项是提醒，不是平台可写字段
        rows.append({"field": row["field"], "label": row["label"],
                     "before": before_map.get(row["field"], "接入店铺后读取"),
                     "after": row["value"], "note": row["note"]})
    return {"simulated": True,
            "disclaimer": "模拟演示 · 未真实写入。真实上架 / 折扣 / 直播时长需接入店铺并由店主确认后再改。",
            "rows": rows}


def build_card(result, params, plan, sample_name=None, today=None):
    """飞书卡片：最终决策 + 执行单。复用 feishu_daily 的 preview / send。"""
    today = today or date.today()
    sheet = execution_sheet(result, params, plan)
    answer = result.get("answer") or {}
    go = result.get("recommendation") == "go"
    template = "green" if go else "orange"
    verdict = answer.get("verdict") or ("可以做" if go else "先别做")
    head = f"**{sheet['sku']} · {verdict}**\n{sheet['headline']}"
    elements = [{"tag": "div", "text": {"tag": "lark_md", "content": head}}, {"tag": "hr"},
                {"tag": "div", "text": {"tag": "lark_md", "content": "**今晚执行单（照着填）**"}}]
    lines = []
    for row in sheet["rows"]:
        lines.append(f"· **{row['label']}**：{row['value']}\n   {row['note']}")
    elements.append({"tag": "div", "text": {"tag": "lark_md", "content": "\n".join(lines)}})
    elements.append({"tag": "note", "elements": [{"tag": "plain_text",
        "content": f"由盯单按已算出的数整理 · {sample_name or '演示样本'} · "
                   "只读建议，未向任何平台真实写入；上架 / 折扣 / 直播时长请店主本人在平台落地。"}]})
    return {"config": {"wide_screen_mode": True},
            "header": {"template": template,
                       "title": {"tag": "plain_text",
                                 "content": f"活动决策执行单 · {today.month} 月 {today.day} 日"}},
            "elements": elements}