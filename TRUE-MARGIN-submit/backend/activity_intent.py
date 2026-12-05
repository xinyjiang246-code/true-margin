"""把店主的一句话翻成这一场直播的参数，并按他问的那件事回答。

分工只有两件：理解问句（本地规则，可复现、可测试），以及把已算好的结果写成一句人话。
金额、门槛、产能、库存全部仍由 activity_threshold 确定性计算。
听不清就问一句，不硬猜；问的东西算不了就直说，不假装。
"""

import re

CN = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
      "六": 6, "七": 7, "八": 8, "九": 9, "十": 10, "半": 0.5}

DURATION_ADD = re.compile(
    r"(?:多播|再播|多播上|延长|加播|再多播|加时|多播个|播多|再多一点)\s*"
    r"([0-9一二两三四五六七八九十半.]+)\s*个?\s*小时")
DURATION_TOTAL = re.compile(
    r"(?:播到|播满|直播到|做到|延到|直播|播)\s*"
    r"([0-9一二两三四五六七八九十半.]+)\s*个?\s*小时")
DISCOUNT_POINTS = re.compile(
    r"(?:再让|再多让|再降|再便宜|再松|让|降|优惠)\s*"
    r"([0-9一二两三四五六七八九十.]+)\s*个?\s*(?:点|百分点)")
DISCOUNT_PERCENT = re.compile(r"(?:折扣|优惠|做到|打到|降到)\s*(?:到)?\s*([0-9]{1,2})\s*%")
DISCOUNT_ZHE = re.compile(r"([0-9一二两三四五六七八九十.]+)\s*折")

CAPACITY_WORDS = ("打包", "发货", "人手", "发不完", "打不完", "忙不过来", "排班", "接得住", "够不够发")
STOCK_WORDS = ("库存", "压货", "压了", "压着", "清一批", "清掉", "够卖", "几场", "清库存")
SKU_WORDS = ("主推", "哪款", "哪个款", "哪一款", "哪个品", "推哪", "先推")
UNSUPPORTED = {
    "涨价": "涨价要看竞品价和需求弹性，订单表里没有这两个",
    "提价": "提价要看竞品价和需求弹性，订单表里没有这两个",
    "定价": "定价要成本结构、竞品价和需求弹性，样本里只有售价和成本",
    "调价": "调价要看竞品价和需求弹性，订单表里没有这两个",
    "上新": "上新要看选品和供应，订单表里没有这些",
    "进货": "进货要看供应商报价和交期，订单表里没有这些",
    "补货": "补货要看供应商报价和交期，订单表里没有这些",
    "投广告": "投广告要看曝光、点击和归因，这些字段不在本品数据里",
    "投放": "投放要看曝光、点击和归因，这些字段不在本品数据里",
    "投流": "投流要看曝光、点击和归因，这些字段不在本品数据里",
    "预算": "预算要看投放归因，这些字段不在本品数据里",
}
VAGUE_DURATION = ("多播一会儿", "再播一会儿", "播久一点", "播长一点", "延长一点", "多播点", "再播久")
VAGUE_DISCOUNT = ("优惠再大", "再让点", "再便宜点", "折扣再深", "优惠大点", "再让一点", "多让点", "优惠一点")


def _num(token):
    token = (token or "").strip().rstrip(".")
    if not token:
        return None
    try:
        return float(token)
    except ValueError:
        pass
    if token in CN:
        return float(CN[token])
    if "十" in token:
        head, _, tail = token.partition("十")
        tens = CN.get(head, 1) if head else 1
        ones = CN.get(tail, 0) if tail else 0
        return float(tens * 10 + ones)
    total = 0.0
    for char in token:
        if char not in CN or char == "十":
            return None
        total += CN[char]
    return total or None


def _zhe_discount(token):
    token = (token or "").strip()
    if len(token) == 2 and all(char in CN and char != "十" for char in token):
        value = CN[token[0]] * 10 + CN[token[1]]
        value /= 10
    else:
        value = _num(token)
    if value is None or not 1 <= value <= 10:
        return None
    discount = round(1 - value / 10, 4)
    return discount if 0 <= discount < 1 else None


def _earliest(question, words):
    hits = [question.find(word) for word in words if word and word in question]
    return min(hits) if hits else None


def _packers(question):
    for words, value in ((("请临时工", "临时工", "多叫一个人", "多叫个人", "再叫一个人", "雇人",
                           "加个人", "多一个人", "再雇", "叫个人"), 3),
                         (("搭档不播", "搭档去打包", "一个人播", "我自己播", "没人帮忙", "只有我"), 2),
                         (("就我俩", "两个人", "都在播", "我们俩", "两个人一起"), 1)):
        if any(word in question for word in words):
            return value
    return None


def _sku_alias(store, question):
    for row in store.get("products", []):
        name = row.get("name") or ""
        aliases = {name}
        if "·" in name:
            aliases.add(name.split("·")[-1].strip())
        aliases.discard("")
        if any(alias in question for alias in aliases if len(alias) >= 2):
            return row["sku_id"]
    return None


def parse(question, params, store):
    """question -> intent。只读、无副作用；applied 里是明确解析出来的参数。"""
    q = (question or "").strip()
    applied, touched, signals = {}, [], []

    if any(word in q for word in STOCK_WORDS):
        signals.append(("stock", _earliest(q, STOCK_WORDS)))
    if any(word in q for word in CAPACITY_WORDS):
        signals.append(("capacity", _earliest(q, CAPACITY_WORDS)))
    if any(word in q for word in SKU_WORDS):
        signals.append(("sku", _earliest(q, SKU_WORDS)))

    hours_add = None
    match = DURATION_ADD.search(q)
    if match:
        hours_add = _num(match.group(1))
        if hours_add and 0 < hours_add <= 8:
            applied["minutes_after"] = int(params["minutes_before"] + hours_add * 60)
            touched.append("minutes_after")
        else:
            hours_add = None
    else:
        match = DURATION_TOTAL.search(q)
        total = _num(match.group(1)) if match else None
        if total and 1 <= total <= 12:
            applied["minutes_after"] = int(total * 60)
            touched.append("minutes_after")
    if "minutes_after" in touched or any(word in q for word in ("多播", "再播", "延长", "加播", "播久", "播长")):
        signals.append(("duration", _earliest(q, ("多播", "再播", "延长", "加播", "播久", "播长", "小时"))))

    points = None
    match = DISCOUNT_POINTS.search(q)
    if match:
        points = _num(match.group(1))
        if points and 0 < points <= 30:
            applied["discount_after"] = round(params["discount_before"] + points / 100, 4)
            touched.append("discount_after")
        else:
            points = None
    if "discount_after" not in applied:
        match = DISCOUNT_ZHE.search(q)
        value = _zhe_discount(match.group(1)) if match else None
        if value is not None:
            applied["discount_after"] = value
            touched.append("discount_after")
        else:
            match = DISCOUNT_PERCENT.search(q)
            if match:
                value = int(match.group(1)) / 100
                if 0 <= value < 1:
                    applied["discount_after"] = value
                    touched.append("discount_after")
    if "discount_after" in touched or any(word in q for word in ("折扣", "优惠", "便宜", "让利")):
        signals.append(("discount", _earliest(q, ("折扣", "优惠", "便宜", "让利", "让", "折"))))

    packers = _packers(q)
    if packers is not None:
        applied["packers"] = packers
        touched.append("packers")

    sku = _sku_alias(store, q)
    mentioned = []
    if sku:
        mentioned.append("sku")
        if sku != params.get("sku"):
            applied["sku"] = sku
            touched.append("sku")

    unsupported = next((word for word in UNSUPPORTED if word in q), None)

    # —— 什么时候该问一句 ——
    ask = None
    vague_duration = any(word in q for word in VAGUE_DURATION) and "minutes_after" not in touched
    vague_discount = any(word in q for word in VAGUE_DISCOUNT) and "discount_after" not in touched
    if vague_duration and not vague_discount:
        ask = {"field": "duration", "question": "你想多播多久？这个数会直接改变门槛。",
               "options": [{"label": "再多播 1 小时", "text": "多播一小时，值不值？"},
                           {"label": "再多播 2 小时", "text": "多播两小时，值不值？"}]}
    elif vague_discount and not vague_duration:
        ask = {"field": "discount", "question": "折扣再让几个点？差一个点，门槛就不一样。",
               "options": [{"label": "再让 2 个点", "text": "优惠再让两个点，还能赚吗？"},
                           {"label": "再让 5 个点", "text": "优惠再让五个点，还能赚吗？"}]}

    if unsupported and not (applied or ask):
        return {"focus": "unsupported", "applied": {}, "touched": [], "mentioned": [],
                "ask": None,
                "unsupported": {"said": unsupported, "reason": UNSUPPORTED[unsupported],
                                "offers": [{"label": "多播一小时值不值", "text": "多播一小时，值不值？"},
                                           {"label": "折扣再让三个点", "text": "优惠再让三个点，还能赚吗？"}]},
                "note": None, "mode": "rule"}

    if ask:
        return {"focus": ask["field"], "applied": {}, "touched": [], "mentioned": mentioned, "ask": ask,
                "unsupported": None, "note": None, "mode": "rule"}

    # —— 问的是哪一件 ——
    if "sku" in signals:
        focus = "sku"
    elif len(touched) >= 2:
        focus = "all"
    elif signals:
        ordered = [row for row in signals if row[1] is not None]
        focus = min(ordered, key=lambda row: row[1])[0] if ordered else "all"
        if focus == "capacity" and "packers" in touched:
            focus = "capacity"
    else:
        focus = "all"

    note = None
    if not touched and (vague_duration or vague_discount):
        note = ("问句里没给具体数（“一会儿”“再大一点”），先按下面的时长和折扣算；"
                "改开关或把数说清楚，结论会跟着变。")

    return {"focus": focus, "applied": applied, "touched": touched, "mentioned": mentioned, "ask": None,
            "unsupported": None, "note": note, "mode": "rule"}


def missing_inputs(store, sku_id):
    """导入店缺哪些经营字段——缺的部分是示例参数，必须在页面上说清楚。"""
    gaps = []
    row = next((item for item in store.get("products", []) if item["sku_id"] == sku_id), None)
    if not row or row.get("list_price_usd") is None:
        gaps.append("售价")
    if not row or row.get("unit_cost_usd") is None:
        gaps.append("商品成本")
    if not any(item.get("sku_id") == sku_id for item in store.get("inventory", [])):
        gaps.append("库存")
    if not any(item.get("status") == "finished" for item in store.get("live_sessions", [])):
        gaps.append("上一场直播的成交与时长")
    return gaps


EXTRACT_PROMPT = """你把店主的一句口语翻译成这场直播的参数。你不算任何数，也不下结论。
只输出一个 JSON 对象：
{"minutes_after": 整数或 null, "discount_after": 0 到 0.6 的小数或 null,
 "packers": 1|2|3 或 null, "sku": "商品编码或 null",
 "asked": ["duration"|"discount"|"capacity"|"stock"|"sku"] 中店主真正在问的那几项,
 "note": "一句中文复述你读到的打算，不出现任何金额或单量"}
规则：
- 只写店主明确说了的；没说的写 null，不要替他决定。
- "多播一小时"是在上一场时长上加 60 分钟；"播到四小时"是总时长 240。
- "优惠再让三个点"是在原折扣上加 0.03。
- "请临时工/多叫一个人打包"=3；"搭档不播去打包"=2；"就我俩"=1。
- 问的是上新、定价、投广告这类本品算不了的事，asked 就留空并写进 note。"""


def parse_with_model(planner, question, params, store):
    """模型只提参数；全部校验不过就返回 None，由本地规则兜底。"""
    import json as jsonlib
    names = {row["sku_id"]: row.get("name", row["sku_id"]) for row in store.get("products", [])}
    payload = {"question": question,
               "current": {key: params.get(key) for key in
                           ("sku", "minutes_before", "minutes_after", "discount_before", "discount_after", "packers")},
               "catalog": [{"sku": key, "name": value} for key, value in names.items()]}
    try:
        plan = planner([{"role": "system", "content": EXTRACT_PROMPT},
                        {"role": "user", "content": jsonlib.dumps(payload, ensure_ascii=False)}])
    except Exception:
        return None
    if not isinstance(plan, dict):
        return None
    applied, touched = {}, []
    minutes = plan.get("minutes_after")
    if isinstance(minutes, (int, float)) and 60 <= minutes <= 720 and int(minutes) % 15 == 0:
        applied["minutes_after"] = int(minutes)
        touched.append("minutes_after")
    discount = plan.get("discount_after")
    if isinstance(discount, (int, float)) and 0 <= discount <= 0.6:
        applied["discount_after"] = round(float(discount), 4)
        touched.append("discount_after")
    packers = plan.get("packers")
    if packers in (1, 2, 3):
        applied["packers"] = int(packers)
        touched.append("packers")
    sku = plan.get("sku")
    if isinstance(sku, str) and sku in names:
        applied["sku"] = sku
        touched.append("sku")
    if not applied:
        return None
    asked = [key for key in (plan.get("asked") or [])
             if key in ("duration", "discount", "capacity", "stock", "sku")]
    if "sku" in asked:
        focus = "sku"
    elif len(touched) >= 2:
        focus = "all"
    elif asked:
        focus = asked[0]
    else:
        focus = touched[0] if touched[0] != "minutes_after" else "duration"
    note = plan.get("note") if isinstance(plan.get("note"), str) else ""
    return {"focus": focus, "applied": applied, "touched": touched, "mentioned": [], "ask": None,
            "unsupported": None, "note": note[:160] or None, "mode": "model"}


def apply(base, intent):
    out = dict(base)
    out.update(intent.get("applied") or {})
    return out


def describe(params, touched, currency="USD"):
    """给店主核对：这次实际用的是哪四个数，哪些来自他的问句。"""
    unit = "$" if currency == "USD" else "元"
    who = {1: "就我俩", 2: "搭档去打包", 3: "请临时工"}
    return [
        {"key": "商品", "value": params.get("name") or params.get("sku") or "全店",
         "from": "sku" in touched},
        {"key": "时长", "value": f'{params["minutes_after"] / 60:.1f}'.rstrip("0").rstrip(".") + " 小时",
         "from": "minutes_after" in touched},
        {"key": "折扣", "value": f'{params["discount_after"] * 100:.0f}%',
         "from": "discount_after" in touched},
        {"key": "人手", "value": who.get(params["packers"], "人手"), "from": "packers" in touched},
    ]


def sku_ranking(store, params):
    """按「每单净贡献 × 近 8 周周销」排，告诉店主先推哪款。"""
    from .activity_threshold import unit_contribution
    orders = store.get("orders", [])
    end = store.get("history_end") or ""
    recent_from = ""
    if end:
        from datetime import date, timedelta
        recent_from = (date.fromisoformat(end) - timedelta(weeks=8)).isoformat()
    rows = []
    for product in store.get("products", []):
        price = product.get("list_price_usd")
        cost = product.get("unit_cost_usd")
        if price is None or cost is None:
            continue
        contribution, _ = unit_contribution(price, cost, params["discount_after"], params)
        units = sum(item.get("quantity", 1)
                    for order in orders
                    if (not recent_from or order.get("purchased_at", "")[:10] >= recent_from)
                    for item in order.get("items", [])
                    if item.get("sku_id") == product["sku_id"])
        weekly = units / 8
        rows.append({"sku": product["sku_id"], "name": product.get("name") or product["sku_id"],
                     "unit": round(contribution, 2), "weekly": round(weekly, 1),
                     "value": round(contribution * weekly, 0)})
    rows.sort(key=lambda row: (-row["value"], -row["unit"]))
    return {"rows": rows}


def _money(value, unit):
    return f"-{unit}{abs(value):.2f}" if value < 0 else f"{unit}{value:.2f}"


def _cards(result, params, focus, unit, ranking=None):
    thr, ref = result["threshold_per_hour"], result["reference_per_hour"]
    demand, cap = result["total_demand"], result["capacity"]
    before, after = result["unit_contribution_before"], result["unit_contribution_after"]
    delta = max(0.0, before - after)
    stock = result["stock"]
    sku_orders = params["reference_orders"] * params.get("sku_order_share", 1.0)
    hours = (params.get("minutes_after") or 0) / 60
    short = max(0.0, demand - cap)
    base = [
        {"label": "每小时要卖到", "value": f"{thr:.0f} 单",
         "note": f"回本线，比参照场{'低' if ref > thr else '高'} {abs(round(ref) - round(thr)):.0f} 单", "key": "threshold"},
        {"label": "参照场每小时", "value": f"{ref:.0f} 单", "note": "上一场 11-22", "key": "reference"},
        {"label": f"这 {hours:g} 小时能打", "value": f"{cap:.0f} 单",
         "note": f"要卖 {demand:.0f} 单，差 {short:.0f} 单" if short else f"要卖 {demand:.0f} 单，够",
         "key": "capacity", "hot": short > 0},
    ]
    if focus == "discount":
        flat = result.get("flat_threshold_per_hour")
        return [
            {"label": "每单少赚", "value": f"{unit}{delta:.2f}",
             "note": f"折扣 {params['discount_before']:.0%} → {params['discount_after']:.0%}", "key": "margin"},
            {"label": "门槛被抬到", "value": f"{thr:.0f} 单/小时",
             "note": f"折扣不变时只要 {flat:.0f} 单" if flat else "按折后贡献算", "key": "threshold"},
            {"label": "原有订单共少赚", "value": f"{unit}{result['baseline_loss']:.0f}",
             "note": f"{params['reference_orders']} 单 × {unit}{delta:.2f}", "key": "loss"},
        ]
    if focus == "capacity":
        gap = max(0.0, demand - cap)
        return [
            {"label": "这段时间能打包", "value": f"{cap:.0f} 单", "note": f"要卖 {demand:.0f} 单", "key": "capacity"},
            {"label": "打包余量" if not gap else "还差多少单",
             "value": f"余 {cap - demand:.0f} 单" if not gap else f"差 {gap:.0f} 单",
             "note": "够发" if not gap else "发不出去的部分", "key": "gap"},
            {"label": "每小时要卖到", "value": f"{thr:.0f} 单", "note": f"参照场 {ref:.0f} 单", "key": "threshold"},
        ]
    if focus == "stock":
        return [
            {"label": "这场能清", "value": f"{stock['units_sold']} 件", "note": f"库存 {stock['on_hand']} 件",
             "key": "sold"},
            {"label": "清完还剩", "value": f"{stock['remaining']} 件",
             "note": f"只清 {stock['cleared_ratio'] * 100:.0f}%", "key": "remain"},
            {"label": "光靠直播", "value": f"{stock['sessions_needed']} 场" if stock["sessions_needed"] else "—",
             "note": f"按近 8 周周销还要 {stock['weeks_to_clear']} 周" if stock["weeks_to_clear"] else "没有足够销量记录",
             "key": "sessions"},
        ]
    if focus == "sku" and ranking and ranking["rows"]:
        top = ranking["rows"][0]
        return [
            {"label": "最该主推", "value": top["name"], "note": f"每单净贡献 {_money(top['unit'], unit)}",
             "key": "sku"},
            {"label": "近 8 周周销", "value": f"{top['weekly']:.0f} 件", "note": "这款自己的历史速度",
             "key": "weekly"},
            {"label": "每周贡献约", "value": f"{unit}{top['value']:.0f}", "note": "净贡献 × 周销",
             "key": "value"},
        ]
    return base


def answer(result, params, intent, ranking=None, currency="USD"):
    """一句话回答 + 三张卡；金额与判断都来自 result。"""
    unit = "$" if currency == "USD" else "元"
    focus = intent.get("focus") or "all"
    notes = []

    if not result.get("applicable", True):
        stock = params.get("inventory")
        return {"verdict": "不涉及", "lead": result["reasons"][0], "tone": "muted",
                "cards": [{"label": "这一场时长", "value": f'{params["minutes_before"] / 60:.0f} 小时',
                           "note": "没有追加时段", "key": "duration"},
                          {"label": "库存", "value": f"{stock} 件", "note": "这一场能清多少要看预估单量",
                           "key": "stock"},
                          {"label": "这一场折扣", "value": f'{params["discount_after"]:.0%}',
                           "note": "折扣本身值不值要单独比", "key": "discount"}],
                "ranking": None, "notes": notes}

    if "threshold_per_hour" not in result:
        after = result.get("unit_contribution_after", 0.0)
        net = params["price"] * (1 - params["discount_after"])
        text = (f"折后每单净价 {unit}{net:.2f}、商品成本 {unit}{params['cost']:.2f}，"
                f"扣掉平台费和履约只剩 {unit}{after:.2f}，卖得越多亏得越多。")
        if focus == "discount":
            text = (f"折扣再深就翻负了：折后每单净贡献 {unit}{after:.2f}（净价 {unit}{net:.2f}、"
                    f"成本 {unit}{params['cost']:.2f}）。这个价不该做活动，先改价或改履约。")
        return {"verdict": "卖一单亏一单", "lead": text, "tone": "no",
                "cards": [{"label": "折后净价", "value": f"{unit}{net:.2f}", "note": "折扣后每单收到",
                           "key": "net"},
                          {"label": "商品成本", "value": f"{unit}{params['cost']:.2f}", "note": "每件进货",
                           "key": "cost"},
                          {"label": "每单净贡献", "value": f"{unit}{after:.2f}", "note": "扣完平台费与履约",
                           "key": "margin"}],
                "ranking": None, "notes": notes}

    thr, ref = result["threshold_per_hour"], result["reference_per_hour"]
    sku_orders = params["reference_orders"] * params.get("sku_order_share", 1.0)
    demand, cap = result["total_demand"], result["capacity"]
    stock, late = result["stock"], result["after_sales"]
    blockers = result["blockers"]
    delta = max(0.0, result["unit_contribution_before"] - result["unit_contribution_after"])
    extra = (params["minutes_after"] - params["minutes_before"]) / 60

    if focus == "discount" and "flat_threshold_per_hour" not in result:
        from .activity_threshold import evaluate
        flat = evaluate({**params, "discount_after": params["discount_before"]})
        result["flat_threshold_per_hour"] = flat.get("threshold_per_hour")

    if focus == "duration":
        if "打包能力" in blockers:
            lead = (f"多播这 {extra:.0f} 小时，每小时卖到 {thr:.0f} 单才回本，参照场 {ref:.0f} 单够得着；"
                    f"但 {demand:.0f} 单当晚只能打 {cap:.0f} 单。")
        elif "经济门槛" in blockers:
            lead = (f"多播这 {extra:.0f} 小时，要卖到每小时 {thr:.0f} 单才回本，"
                    f"参照场只有 {ref:.0f} 单，够不到。")
        elif "库存" in blockers:
            lead = (f"多播这 {extra:.0f} 小时每小时卖 {thr:.0f} 单就回本，"
                    f"但库存只有 {stock['on_hand']} 件，盖不住要卖的 {stock['units_sold']} 件。")
        else:
            lead = (f"多播这 {extra:.0f} 小时，每小时卖到 {thr:.0f} 单就回本，参照场 {ref:.0f} 单，"
                    f"{cap:.0f} 单也接得住。")
    elif focus == "discount":
        lead = (f"折扣从 {params['discount_before']:.0%} 让到 {params['discount_after']:.0%}，"
                f"每单少赚 {unit}{delta:.2f}，这款原有 {sku_orders:.0f} 单一共少赚 "
                f"{unit}{result['baseline_loss']:.0f}，门槛被抬到每小时 {thr:.0f} 单。")
        if "打包能力" in blockers:
            lead += f"而且 {demand:.0f} 单只能打 {cap:.0f} 单。"
    elif focus == "capacity":
        gap = max(0.0, demand - cap)
        if gap:
            lead = f"这 {params['minutes_after'] / 60:.0f} 小时能打 {cap:.0f} 单，按参照场要卖 {demand:.0f} 单，差 {gap:.0f} 单。"
        elif "经济门槛" in blockers:
            lead = (f"这 {params['minutes_after'] / 60:.0f} 小时能打 {cap:.0f} 单，要卖 {demand:.0f} 单，"
                    f"打包够用；但每小时要卖 {thr:.0f} 单才回本，参照场只有 {ref:.0f} 单。")
        else:
            lead = (f"这 {params['minutes_after'] / 60:.0f} 小时能打 {cap:.0f} 单，"
                    f"要卖 {demand:.0f} 单，打包够用，还剩 {cap - demand:.0f} 单余量。")
    elif focus == "stock":
        if stock["weeks_to_clear"]:
            lead = (f"这场清 {stock['units_sold']} 件，剩 {stock['remaining']} 件，只清 "
                    f"{stock['cleared_ratio'] * 100:.0f}%；按近 8 周周销还要 {stock['weeks_to_clear']} 周，"
                    f"光靠直播要 {stock['sessions_needed']} 场。")
        else:
            lead = (f"这场清 {stock['units_sold']} 件，剩 {stock['remaining']} 件；"
                    "没有足够的近 8 周销量记录，估不出还要几周。")
        notes.append("要把剩下的清掉，得靠直播以外的渠道，或者把价和履约再压一压。")
    elif focus == "sku" and ranking and ranking["rows"]:
        top = ranking["rows"][0]
        lead = (f"四款里先推{top['name']}：每单净贡献 {_money(top['unit'], unit)}、近 8 周周销 "
                f"{top['weekly']:.0f} 件，一周约 {unit}{top['value']:.0f}。")
        losing = [row for row in ranking["rows"] if row["unit"] < 0]
        if losing:
            lead += f"{losing[0]['name']}每单是负的（{_money(losing[0]['unit'], unit)}），推它只会放大亏损。"
        notes.append("各款直播间的曝光和坑位不同，这里只按每单净贡献 × 历史周销排序。")
        if demand > cap:
            notes.append(f"不过这一场最多只能打 {cap:.0f} 单，主推款再好也受打包限制。")
        if not result["stock_ok"]:
            notes.append(f"库存只够 {stock['on_hand']} 件，撑不起按参照场估的单量。")
    else:
        lead = result["reasons"][0]
        if "打包能力" in blockers and "经济门槛" not in blockers:
            lead = (f"每小时卖到 {thr:.0f} 单回本，参照场 {ref:.0f} 单；"
                    f"但 {demand:.0f} 单当晚只能打 {cap:.0f} 单。")
        elif len(blockers) == 0:
            lead = (f"每小时卖到 {thr:.0f} 单回本，参照场 {ref:.0f} 单，{cap:.0f} 单也接得住；"
                    f"这场之后约 {round(late['late_orders'])} 单要跟，库存清掉 {stock['units_sold']} 件。")

    if focus in ("duration", "discount", "all") and late["extra_minutes"]:
        pass  # 下面「这场之后要跟的单」已经用同一组数说清，这里不再重复

    verdict = "先别做" if blockers else "可以延"
    if focus == "sku" and ranking and ranking["rows"]:
        verdict = f"主推{ranking['rows'][0]['name']}"
    if focus == "stock":
        verdict = "这一场清不完" if stock["cleared_ratio"] < 0.5 else "这一场能清掉大半"
    tone = "no" if blockers else "go"
    if focus == "sku":
        tone = "go" if ranking and ranking["rows"] and ranking["rows"][0]["unit"] > 0 else "no"
    if focus == "stock":
        tone = "no" if stock["cleared_ratio"] < 0.5 else "go"

    return {"verdict": verdict, "lead": lead, "tone": tone,
            "cards": _cards(result, params, focus, unit, ranking),
            "ranking": ranking["rows"] if (focus == "sku" and ranking) else None,
            "notes": notes}
