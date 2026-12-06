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
    """执行单：只引用「被确认的这一版」，店主拿去平台逐项照着填。

    时长 / 折扣 / 备货 / 人手 / 库存都取 action_plan.facts；判定不加时，
    这里绝不会出现加时版的单量或「剩 369 件」这种另一套方案的数字。
    """
    facts = (plan or {}).get("facts") or {}
    late = result.get("after_sales") or {}
    deadline = (plan or {}).get("deadline") or {}
    packers = params.get("packers") or 1
    adding = facts.get("adding")
    duration = facts.get("duration_minutes", params.get("minutes_after"))
    discount = facts.get("discount", params.get("discount_after"))
    contribution = result.get("unit_contribution_after")

    duration_note = f"原计划 {_hours(params.get('minutes_before'))}"
    if adding is False:
        # 执行单写的就是这一版：时长若已改，不能说「先不加时」，只能说这一版还没过门槛/产能。
        if duration and params.get("minutes_before") and duration > params["minutes_before"]:
            duration_note += ("；这一版经济门槛过不去，建议按原时长播"
                              if result.get("blockers") and "经济门槛" in result.get("blockers")
                              else "；这一版产能还没过，先补卡点再开播")
        else:
            duration_note += "；门槛或产能未过，按原时长播"
    discount_note = f"原 {_pct(params.get('discount_before'))}"
    if isinstance(contribution, (int, float)):
        discount_note += f"；主推款单件净贡献 {contribution}"
        if contribution <= 0:
            discount_note += "，卖一件亏一件，先回到原折扣"

    rows = []
    if facts.get("session_date"):
        rows.append({"field": "session", "label": "这一场", "value": facts["session_date"],
                     "note": f"计划场次；数据截至 {params.get('data_until') or '订单表最后一天'}"})
    rows += [
        {"field": "live_duration", "label": "直播时长", "value": _hours(duration), "note": duration_note},
        {"field": "discount", "label": "折扣力度", "value": _pct(discount), "note": discount_note},
    ]
    sku_units = facts.get("sku_units")
    if sku_units is not None:
        inventory = facts.get("inventory")
        remaining = facts.get("inventory_remaining")
        share = result.get("sku_order_share") or params.get("sku_order_share")
        total = result.get("demand_estimate")
        note = ("只列主推款：整场按历史折算约 "
                f"{float(total or 0):.0f} 单，这款占 {float(share or 0):.0%}；"
                "另三款不在这张单里（不是承诺）；")
        if inventory is not None and remaining is not None:
            note += f"库存 {inventory} 件，播后余 {remaining} 件"
        rows.append({"field": "listing_qty", "label": "上架件数（建议备货）",
                     "value": f"{sku_units} 件", "note": note})
    extra = facts.get("extra_packers") or 0
    if facts.get("gate_blocked"):
        note = f"现有 {packers} 人；门槛过不去，先不加人"
    else:
        note = f"现有 {packers} 人" + (f"，需再加 {extra} 个打包位" if extra else "，够用")
    rows.append({"field": "packers", "label": "打包人手", "value": f"{packers + extra} 人",
                 "note": note})
    if deadline.get("ship_by"):
        rows.append({"field": "ship_by", "label": "最晚交承运商",
                     "value": deadline["ship_by"],
                     "note": deadline.get("note") or "按本店历史时效推算"})
    else:
        rows.append({"field": "ship_by", "label": "最晚交承运商", "value": "待确认",
                     "note": deadline.get("note") or "缺本场交运规则，先跟承运商确认取件窗口"})
    late_count = facts.get("late_orders", late.get("late_orders"))
    if late_count is not None:
        minutes_each = late.get("minutes_each") or 12
        rows.append({"field": "aftersale", "label": "售后跟单",
                     "value": f"约 {round(late_count or 0)} 单",
                     "note": f"按预计卖出 {float(result.get('demand_estimate') or 0):.0f} 单算；"
                             f"晚到率 {round((late.get('late_rate') or 0) * 100, 1)}%，"
                             f"预留 {round((late_count or 0) * minutes_each)} 分钟"})
    headline = (plan or {}).get("headline") or (result.get("answer") or {}).get("verdict") or ""
    # 判定是「先别做」时，这张单不是行动指令，而是「若坚持要播」的对照。
    # 不写这一行，店主会照着七行数字直接开播。
    caveat = None
    if result.get("recommendation") == "no_go":
        caveat = ("这一版不建议开播。下面是若坚持要播的对照，七项都按这一版的条件算，"
                  "不是已经发生的计划。")
    return {"headline": headline, "caveat": caveat, "rows": rows,
            "sku": params.get("name") or params.get("sku"),
            "recommendation": result.get("recommendation"),
            "session_date": facts.get("session_date"),
            "confirmation": {key: facts.get(key) for key in
                             ("adding", "duration_minutes", "discount", "sku_units",
                              "inventory", "inventory_remaining", "extra_packers")}}


def write_preview(result, params, plan):
    """模拟写预览：若接了真店会改哪几项。before 只在有本地基线时给出，否则标「待读取」。

    明确标注 simulated=True；前端必须显示「模拟演示 · 未真实写入」。
    """
    sheet = execution_sheet(result, params, plan)
    facts = (plan or {}).get("facts") or {}
    before_map = {
        "live_duration": _hours(params.get("minutes_before")),
        "discount": _pct(params.get("discount_before")),
    }
    rows = []
    for row in sheet["rows"]:
        if row["field"] in ("ship_by", "aftersale", "session"):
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