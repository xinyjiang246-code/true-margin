"""把店主的一句话翻成这一场直播的参数，并按他问的那件事回答。

分工只有两件：理解问句（本地规则，可复现、可测试），以及把已算好的结果写成一句人话。
金额、门槛、产能、库存全部仍由 activity_threshold 确定性计算。
听不清就问一句，不硬猜；问的东西算不了就直说，不假装。
"""

import re

CN = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
      "六": 6, "七": 7, "八": 8, "九": 9, "十": 10, "半": 0.5}

DURATION_ADD = re.compile(
    r"(?:多播|再播|多播上|延长|加播|再多播|加时|多播个|播多|再多一点|拉长)\s*"
    r"([0-9一二两三四五六七八九十半.]+)\s*个?\s*(?:小时|钟头|钟)")
DURATION_TOTAL = re.compile(
    r"(?:播到|播满|直播到|做到|延到|直播|播|拉长到|拉到|加到)\s*"
    r"([0-9一二两三四五六七八九十半.]+)\s*个?\s*(?:小时|钟头|钟)")
DISCOUNT_POINTS = re.compile(
    r"(?:再让|再多让|再降|再便宜|再松|让|降|优惠)\s*"
    r"([0-9一二两三四五六七八九十.]+)\s*个?\s*(?:点|百分点)")
DISCOUNT_PERCENT = re.compile(
    r"(?:折扣|优惠|做到|打到|降到)\s*(?:收回到|收到|回到|改到|调到|到)?\s*([0-9]{1,2})\s*%")
DISCOUNT_ZHE = re.compile(r"([0-9一二两三四五六七八九十.]+)\s*折")
# 把让出去的收回来 = 折扣变小；和「再让」方向相反，必须先判。
TAKE_BACK = re.compile(r"收回|少让|减让|收窄|不优惠|别让")
TAKE_BACK_POINTS = re.compile(
    r"(?:收回|少让|减让|收窄|往回收)\s*([0-9一二两三四五六七八九十.]+)\s*个?\s*(?:点|百分点)")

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
    "发券": "发券要看老客回购率和核销率，订单表里没有这两列",
    "发个券": "发券要看老客回购率和核销率，订单表里没有这两列",
    "优惠券": "优惠券要看老客回购率和核销率，订单表里没有这两列",
    "满减": "满减要和平台活动价、竞品价一起看，这些不在本品数据里",
    "促销": "促销要看核销与复购，订单表里没有这两列",
    "预算": "预算要看投放归因，这些字段不在本品数据里",
}
WINDOW_WORDS = ("空档", "时间窗", "取件", "半小时", "半个小时", "30 分钟", "三十分钟")
BACKLOG = re.compile(r"(?:还欠|还差|还有|积压|欠着|压着|待发)\s*([0-9一二两三四五六七八九十]+)\s*单")
# 「取件前总共能打 40 单」是房东自己给的产能上限，优先于每小时 12 单的默认费率。
PACK_CAPACITY = re.compile(r"(?:总共)?能打\s*([0-9一二两三四五六七八九十]+)\s*单")
# 店主口述的库存：「压了 0 件」「还剩 120 件」。与表里不一致时按他说的算，并在页面上标明来源。
STOCK_CLAIM = re.compile(r"(?:压了|压着|库存|积压|还剩|剩了|剩|还有)\s*([0-9一二两三四五六七八九十]+)\s*(?:件|个)")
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
    if "minutes_after" in touched or any(word in q for word in ("多播", "再播", "延长", "加播", "播久", "播长", "加时")):
        signals.append(("duration", _earliest(q, ("多播", "再播", "延长", "加播", "播久", "播长", "加时", "小时"))))

    points = None
    # 记下这版计划原本的折扣：「收回」是相对它说的，光说「上一场 15% → 16%」会听成让得更深。
    plan_discount = params.get("discount_after")
    discount_back = False
    # 「收回三个点」「少让两个点」是从这一版往回收，方向是减；先于「再让」判断，否则会加成。
    match = TAKE_BACK_POINTS.search(q)
    if match:
        cut = _num(match.group(1))
        if cut and 0 < cut <= 30:
            applied["discount_after"] = round(max(0.0, params["discount_after"] - cut / 100), 4)
            touched.append("discount_after")
            discount_back = True
    if "discount_after" not in applied:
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
                    if re.search("收回|收到|回到|改到|调到", q):
                        discount_back = True
    # 只说「收回优惠」不给数：回到上一场的折扣，别沿用计划里默认加深的那三个点。
    if "discount_after" not in applied and TAKE_BACK.search(q) \
            and any(word in q for word in ("优惠", "折扣", "让利", "价格")):
        applied["discount_after"] = params["discount_before"]
        touched.append("discount_after")
        discount_back = True
    # 店主明说「优惠不变」：按上一场的折扣算，别拿计划里默认加深的三个点当他的决定。
    if "discount_after" not in applied and "不变" in q \
            and any(word in q for word in ("优惠", "折扣", "价格")):
        applied["discount_after"] = params["discount_before"]
        touched.append("discount_after")

    if "discount_after" in touched or any(word in q for word in ("折扣", "优惠", "便宜", "让利")):
        signals.append(("discount", _earliest(q, ("折扣", "优惠", "便宜", "让利", "让", "折"))))

    packers = _packers(q)
    if packers is not None:
        applied["packers"] = packers
        touched.append("packers")

    # 开播前已经压着、还没交承运商的单：占的是同一个打包窗口，必须从产能里扣。
    backlog_match = BACKLOG.search(q)
    backlog = _num(backlog_match.group(1)) if backlog_match else None
    if backlog and 0 < backlog <= 500:
        applied["backlog_orders"] = int(backlog)
    cap_match = PACK_CAPACITY.search(q)
    cap = _num(cap_match.group(1)) if cap_match else None
    if cap and 0 < cap <= 2000:
        applied["pack_capacity"] = int(cap)

    stock_match = STOCK_CLAIM.search(q)
    stock_claim = _num(stock_match.group(1)) if stock_match else None
    if stock_claim is not None and 0 <= stock_claim <= 100000:
        applied["inventory"] = int(stock_claim)
        touched.append("inventory")

    # 只加深折扣、不加时：按原时长算，才是在回答「折扣本身值不值」。
    # 这是隐式兜底不是店主说出口的数：标记 implicit，服务端合并时不得盖掉模型的显式读取。
    implicit = []
    # 「再让两个点」是在上一场的时长上单独看折扣，所以兜底回原时长；
    # 「收回优惠」是把这一版改稳，时长照他现在这版（3 小时）不动，不能顺手缩回 2 小时。
    if applied.get("discount_after") is not None and "minutes_after" not in applied \
            and not TAKE_BACK.search(q):
        applied["minutes_after"] = params["minutes_before"]
        implicit.append("minutes_after")

    # 「半小时的空档」到底是多播时间，还是取件前能打包的时间？答错，产能差一倍。
    resolved_window = any(word in q for word in ("取件", "打包窗口", "发货窗口"))
    window_ambiguous = (any(word in q for word in WINDOW_WORDS)
                        and any(word in q for word in ("打包", "发货", "欠", "待发", "取件"))
                        and not resolved_window
                        and "多播" not in q and "延长" not in q and "加播" not in q)
    if window_ambiguous and "minutes_after" not in touched:
        return {"focus": "window", "applied": dict(applied), "touched": touched, "mentioned": [],
                "ask": {"field": "window",
                        "question": "这半小时是你能多播的时间，还是下一次取件前还能打包的时间？",
                        "options": [{"label": "能多播半小时", "text": "能多播半小时，按这个算"},
                                    {"label": "取件前只有半小时打包",
                                     "text": "取件前只有半小时打包，按这个算"}]},
                "unsupported": None, "note": None, "mode": "rule"}

    # 明确说是取件/打包窗口（不是直播时长）：产能按这个窗口算，不改直播时长。
    if resolved_window and any(word in q for word in ("半小时", "半个小时", "30 分钟", "三十分钟")):
        applied["fulfil_minutes"] = 30
        # 窗口确认成「打包」后，加场还缺一个时长：接着问，不替店主按 3 小时试算。
        if "minutes_after" not in applied:
            return {"focus": "duration", "applied": dict(applied), "touched": ["fulfil_minutes"],
                    "mentioned": [], "ask": {"field": "duration",
                        "question": "取件前只有半小时打包。那今晚打算多播多久？",
                        "options": [{"label": "多播 1 小时", "text": "多播一小时，按这个算"},
                                    {"label": "只按原时长播", "text": "就按原时长播，不加时"}]},
                    "unsupported": None, "note": None, "mode": "rule"}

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

    # 一句都没读出来：不能装作读懂了。明确说没读懂，并给出能算的几类问法。
    unread = None
    if q and not applied and not touched and not signals and not ask and not unsupported:
        unread = {"said": q[:80],
                  "why": "这句里没有我能读成参数的词",
                  "offers": [{"label": "多播一小时值不值", "text": "多播一小时，值不值？"},
                             {"label": "折扣再让三个点", "text": "优惠再让三个点，还能赚吗？"},
                             {"label": "主推哪一款", "text": "主推哪一款？"}]}

    return {"focus": focus, "applied": applied, "touched": touched, "mentioned": mentioned, "ask": None,
            "unsupported": None, "note": note, "mode": "rule", "unread": unread, "implicit": implicit,
            "plan_discount": plan_discount, "discount_back": discount_back}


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


VERIFY_PROMPT = """你复核另一个模型从店主原话里读出的直播参数。这一步只核对，不重新提问、不给建议。
对照原话逐项检查时长、折扣、人手、商品；读对的保留，读错的改对。
换算口径："多播/再加一小时"=上一场 +60；"播到四小时"=240；"再让 X 个点"=原折扣 + X/100；店主没说的写 null。
只输出一个 JSON：{"minutes_after": 整数或 null, "discount_after": 0 到 0.6 的小数或 null,
 "packers": 1|2|3 或 null, "sku": "商品编码或 null", "asked": [...], "note": "一句中文复述，不含金额和单量"}
不要解释过程。"""


def _accept(plan, names):
    """把模型给的 JSON 收敛成能进计算的字段；任何一项不合法就丢掉。"""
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
    return applied, touched


def parse_with_model(planner, question, params, store, verifier=None):
    """模型只提参数；全部校验不过就返回 None，由本地规则兜底。

    verifier 给第二个模型做复核：抽取型模型读草稿，推理型模型对着原话纠错。
    复核模型直接做抽取会长时间自我论证、把 token 烧空，只做核对才稳定。
    """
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
    if verifier is not None:
        try:
            checked = verifier([{"role": "system", "content": VERIFY_PROMPT},
                                {"role": "user", "content": jsonlib.dumps(dict(payload, draft=plan),
                                                                          ensure_ascii=False)}])
        except Exception:
            checked = None
        # 复核模型没接住就保留草稿，不回退成规则——草稿也是模型读的。
        if isinstance(checked, dict) and _accept(checked, names)[0]:
            plan = checked
    applied, touched = _accept(plan, names)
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
        *([{"key": "库存", "value": f"{params['inventory']} 件（你说的）", "from": True}]
          if "inventory" in touched else []),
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


def _short_note(result, whole=False):
    """保本量与「按历史折算能卖多少」的差。

    106 − 94 = 12 才是一句话能对上的差；break_even_extra（43）只是追加时段那一小时要多卖的量，
    拿它当整场差额，页面就会出现「106 比 94 多 43」这种算不出来的话。
    """
    need = result.get("break_even_total") or 0
    planned = result.get("planned_orders")
    base = result.get("reference_orders") or 0
    if planned is None:
        return f"整场保本，追加时段门槛 {result.get('break_even_extra')} 单"
    gap = int(-(-(need - planned) // 1))
    head = "整场保本" if whole else ""
    if gap > 0:
        body = f"按历史折算这版约 {planned:.0f} 单，差 {gap} 单"
    else:
        body = f"按历史折算这版约 {planned:.0f} 单，够得着"
    return f"{head}；{body}" if head else body


def _money(value, unit):
    return f"-{unit}{abs(value):.2f}" if value < 0 else f"{unit}{value:.2f}"


def _margin_note(demand, break_even_total):
    """贴着保本就直说：多出来的量落在历史波动里，这一版经不起抖。"""
    margin = int(round(demand)) - int(break_even_total)
    if margin < 0:
        return ""
    if margin <= max(3, break_even_total * 0.1):
        return f"只多 {margin} 单，历史波动就足以吃掉；这是贴着保本的一版。"
    return ""


def _cards(result, params, focus, unit, ranking=None):
    thr, ref = result.get("threshold_per_hour"), result["reference_per_hour"]
    demand, cap = result["demand_estimate"], result["capacity"]
    before, after = result["unit_contribution_before"], result["unit_contribution_after"]
    delta = max(0.0, before - after)
    stock = result["stock"]
    window = result.get("capacity_window_minutes") or params.get("minutes_after") or 0
    backlog = result.get("backlog_orders") or 0

    plan_d = params.get("plan_discount")
    back_from_plan = (plan_d is not None and plan_d - params["discount_after"] > 1e-9
                      and params.get("discount_back"))

    if focus == "discount" and params["discount_after"] <= params["discount_before"] + 1e-9:
        # 收回让利：和上一场持平，或者比上一场更紧。别摆「每单少赚 $0.00」这种空账。
        tighter = params["discount_before"] - params["discount_after"]
        if tighter < 1e-9:
            if plan_d is not None and plan_d - params["discount_after"] > 1e-9:
                note = (f"比计划的 {plan_d:.0%} 少让 {(plan_d - params['discount_after']) * 100:.0f} 个点"
                        f"，和上一场持平")
            else:
                note = "和上一场持平，没有额外让利"
        elif plan_d is not None and plan_d > params["discount_after"] + 1e-9:
            note = (f"比计划的 {plan_d:.0%} 少让 {(plan_d - params['discount_after']) * 100:.0f} 个点"
                    f"，比上一场还紧 {tighter * 100:.0f} 个点")
        else:
            note = f"比上一场少让 {tighter * 100:.0f} 个点"
        gain = after - before
        return [
            {"label": "这场折扣", "value": f"{params['discount_after']:.0%}", "note": note, "key": "margin"},
            {"label": "整场保本要卖", "value": f"{result.get('break_even_total') or result['threshold_orders']:.0f} 单",
             "note": f"按折后每单 {unit}{after:.2f} 算", "key": "threshold"},
            {"label": "每单净贡献", "value": f"{unit}{after:.2f}",
             "note": (f"比上一场多 {unit}{gain:.2f}" if gain > 0.005
                      else ("和上一场一样" if gain > -0.005 else f"比上一场少 {unit}{-gain:.2f}")),
             "key": "loss"},
        ]
    if focus == "discount" and result.get("mode") == "discount_only":
        growth = (result["break_even_extra"] / demand * 100) if demand else 0
        return [
            {"label": "主推款每单少赚", "value": f"{unit}{delta:.2f}",
             "note": f"折扣 {params['discount_before']:.0%} → {params['discount_after']:.0%}", "key": "margin"},
            {"label": "这场要多卖", "value": f"{result['break_even_extra']} 单",
             "note": f"才补回少赚的 {unit}{result['baseline_loss']:.0f}（+{growth:.0f}%）", "key": "growth", "hot": True},
            {"label": "参照场整场", "value": f"{result['reference_orders']:.0f} 单",
             "note": "整场都卖不出更多，除非有额外流量", "key": "reference"},
        ]
    if focus == "discount":
        flat = result.get("flat_threshold_per_hour")
        note = (f"计划 {plan_d:.0%} → {params['discount_after']:.0%}（上一场 {params['discount_before']:.0%}）"
                if back_from_plan else
                f"折扣 {params['discount_before']:.0%} → {params['discount_after']:.0%}")
        if back_from_plan:
            # 收回来的折扣把门槛压低，别写成「被抬到」；对照点也不是「折扣不变」，而是计划那版。
            threshold_card = {"label": "门槛降到", "value": f"{thr:.0f} 单/小时",
                              "note": f"比计划的 {plan_d:.0%} 低；上一场 {flat:.0f} 单/小时" if flat else
                                      f"比计划的 {plan_d:.0%} 低",
                              "key": "threshold"}
        else:
            threshold_card = {"label": "门槛被抬到", "value": f"{thr:.0f} 单/小时",
                              "note": f"折扣不变时只要 {flat:.0f} 单" if flat else "按折后贡献算",
                              "key": "threshold"}
        return [
            {"label": "主推款每单少赚", "value": f"{unit}{delta:.2f}", "note": note, "key": "margin"},
            threshold_card,
            {"label": "原有订单共少赚", "value": f"{unit}{result['baseline_loss']:.0f}",
             "note": (f"{params['reference_orders']:.0f} 单 × {unit}{delta:.2f}（相对上一场）"
                      if back_from_plan else
                      f"{params['reference_orders']:.0f} 单 × {unit}{delta:.2f}"), "key": "loss"},
        ]
    if focus == "capacity":
        gap = max(0.0, demand - cap)
        return [
            {"label": "这个窗口能打", "value": f"{cap:.0f} 单",
             "note": f"{window:.0f} 分钟" + (f"，已扣积压 {backlog} 单" if backlog else ""),
             "key": "capacity"},
            {"label": "按历史折算要发", "value": f"{demand:.0f} 单",
             "note": f"差 {gap:.0f} 单" if gap else "够发", "key": "demand", "hot": gap > 0},
            {"label": "整场保本下限", "value": f"{result['break_even_total']} 单",
             "note": _short_note(result), "key": "threshold"},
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
    return [
        {"label": "至少要卖", "value": f"{result['break_even_total']} 单",
         "note": _short_note(result, whole=True), "key": "threshold"},
        {"label": "最多能接", "value": f"{cap:.0f} 单",
         "note": (f"取件前能打 {result['capacity_raw']:.0f} 单" + (f"，已扣积压 {backlog} 单" if backlog else ""))
                 if params.get("pack_capacity")
                 else (f"{window:.0f} 分钟打包窗口" + (f"，已扣积压 {backlog} 单" if backlog else "")),
         "key": "capacity", "hot": demand > cap},
        {"label": "预计能卖", "value": f"{demand:.0f} 单",
         "note": _demand_note(result), "key": "demand"},
    ]


def _demand_note(result):
    """预计能卖的依据：几场参照、八成落在哪。样本不够就直说。"""
    band = result.get("reference_band")
    if not band:
        return "只有一场参照，未验证"
    return (f"{band['count']} 场中位 {band['p50']:.1f} 单/小时，按这版时长折算；"
            f"八成 {band['p10']:.1f}–{band['p90']:.1f}")


def answer(result, params, intent, ranking=None, currency="USD"):
    """一句话回答 + 三张卡；金额与判断都来自 result。

    三个数必须各说各的：保本下限（至少要卖）、产能上限（最多能接）、
    参照场折算（预计能卖，未验证）。不再把「门槛 + 参照场」写成预计成交。
    """
    unit = "$" if currency == "USD" else "元"
    from .activity_threshold import unit_contribution as _unit_contribution
    unit_contribution = _unit_contribution
    focus = intent.get("focus") or "all"
    notes = []
    mode = result.get("mode")
    # 「收回」的说法要对着计划里的折扣讲，否则读起来像让得更深了。
    params = {**params, "plan_discount": intent.get("plan_discount", params.get("plan_discount")),
              "discount_back": intent.get("discount_back", params.get("discount_back"))}
    demand, cap = result["demand_estimate"], result["capacity"]
    break_even_total = result.get("break_even_total")
    extra = result.get("break_even_extra") or 0
    window = result.get("capacity_window_minutes") or params.get("minutes_after") or 0
    backlog = result.get("backlog_orders") or 0

    if mode == "shrink":
        shrink_cards = [
            {"label": "这版时长", "value": f"{params['minutes_after'] / 60:g} 小时",
             "note": f"原方案 {params['minutes_before'] / 60:g} 小时", "key": "duration"},
            {"label": "窗口最多接", "value": f"{cap:.0f} 单",
             "note": f"{window:.0f} 分钟打包",
             "key": "capacity", "hot": demand > cap},
            {"label": "按历史折算能卖", "value": f"{demand:.0f} 单",
             "note": _demand_note(result), "key": "demand"},
        ]
        lead = result["reasons"][0]
        if demand > cap:
            lead += f"按历史折算这版约 {demand:.0f} 单，窗口只接得住 {cap:.0f} 单，差 {demand - cap:.0f} 单。"
        else:
            lead += f"按历史折算这版约 {demand:.0f} 单，窗口接得住 {cap:.0f} 单。"
        return {"verdict": "缩短时段", "lead": lead, "tone": "muted",
                "cards": shrink_cards, "ranking": None, "notes": notes}

    if mode == "no_change":
        return {"verdict": "这就是原方案", "lead": result["reasons"][0], "tone": "muted",
                "cards": [{"label": "这一场时长", "value": f'{params["minutes_before"] / 60:.0f} 小时',
                           "note": "没有追加时段", "key": "duration"},
                          {"label": "这一场折扣", "value": f'{params["discount_after"]:.0%}',
                           "note": "和上一场一样", "key": "discount"},
                          {"label": "要比较什么", "value": "加时或加深折扣",
                           "note": "改一个再算，才知道值不值", "key": "ask"}],
                "ranking": None, "notes": notes}

    if result.get("negative_margin") or "threshold_per_hour" not in result \
            or (result.get("threshold_per_hour") is None and mode != "discount_only"):
        after = result.get("unit_contribution_after", 0.0)
        net = params["price"] * (1 - params["discount_after"])
        tail = (f"每单要倒贴 {unit}{abs(after):.2f}" if after < 0 else f"只剩 {unit}{after:.2f}")
        text = (f"折后每单净价 {unit}{net:.2f}、商品成本 {unit}{params['cost']:.2f}，"
                f"扣掉平台费和履约{tail}，卖得越多亏得越多。")
        return {"verdict": "卖一单亏一单", "lead": text, "tone": "no",
                "cards": [{"label": "折后净价", "value": f"{unit}{net:.2f}", "note": "折扣后每单收到",
                           "key": "net"},
                          {"label": "商品成本", "value": f"{unit}{params['cost']:.2f}", "note": "每件进货",
                           "key": "cost"},
                          {"label": "每单净贡献", "value": f"{unit}{after:.2f}", "note": "扣完平台费与履约",
                           "key": "margin"}],
                "ranking": None, "notes": notes}

    thr, ref = result.get("threshold_per_hour"), result["reference_per_hour"]
    sku_orders = params["reference_orders"] * params.get("sku_order_share", 1.0)
    stock, late = result["stock"], result["after_sales"]
    blockers = result["blockers"]
    delta = max(0.0, result["unit_contribution_before"] - result["unit_contribution_after"])

    if focus == "discount" and mode == "discount_only":
        growth = (extra / demand * 100) if demand else 0
        lead = (f"折扣从 {params['discount_before']:.0%} 让到 {params['discount_after']:.0%}，"
                f"每单少赚 {unit}{delta:.2f}，原有 {sku_orders:.0f} 单共少赚 {unit}{result['baseline_loss']:.0f}；"
                f"要靠这场多卖 {extra} 单（+{growth:.0f}%）才补回来，参照场整场只有 {demand:.0f} 单，没有这个增长证据。")
        return {"verdict": "只打折不值", "lead": lead, "tone": "no",
                "cards": _cards(result, params, "discount", unit, ranking),
                "ranking": None, "notes": notes}

    if focus == "discount" and "flat_threshold_per_hour" not in result:
        from .activity_threshold import evaluate
        flat = evaluate({**params, "discount_after": params["discount_before"]})
        result["flat_threshold_per_hour"] = flat.get("threshold_per_hour")

    if focus == "duration":
        extra_hours = (params['minutes_after'] - params['minutes_before']) / 60
        lead = (f"多播这 {extra_hours:g} 小时，"
                f"整场至少要卖 {break_even_total} 单（参照场实测 "
                f"{result['reference_orders']:.0f} 单 + 追加门槛 {extra} 单）才回本；"
                f"按历史折算这版约 {demand:.0f} 单")
        if thr is None:
            # 问的是「多播」，但这一版实际没加时（只改了折扣）：不能拿空门槛去格式化。
            lead = (f"这次没加时长，折扣从 {params['discount_before']:.0%} 让到 "
                    f"{params['discount_after']:.0%}；整场保本下限 {break_even_total} 单，"
                    f"要靠多卖 {extra} 单才补回少赚的部分。")
        elif "接满也不够" in blockers:
            # 已经说了「接满也够不到」，就别再接一句「发不完」：同一件事说两遍。
            lead += (f"，换算成每小时 {thr:.0f} 单（参照场 {ref:.0f} 单）；"
                     f"就算窗口整场接满 {cap:.0f} 单，也够不到 {break_even_total} 单。")
        elif "经济门槛" in blockers:
            lead += f"，换算成每小时 {thr:.0f} 单，参照场只有 {ref:.0f} 单，够不到。"
        else:
            lead += f"，每小时 {thr:.0f} 单，参照场 {ref:.0f} 单，有空间。"
            lead += _margin_note(demand, break_even_total)
        if thr is not None and demand > cap and "接满也不够" not in blockers:
            lead += f"而且这个打包窗口最多接 {cap:.0f} 单，按历史折算 {demand:.0f} 单发不完。"
    elif focus == "discount":
        plan_d = params.get("plan_discount")
        back_from_plan = (plan_d is not None and plan_d - params["discount_after"] > 1e-9
                          and params.get("discount_back"))
        if params["discount_after"] <= params["discount_before"] + 1e-9:
            # 收回让利：可能是回到上一场，也可能比上一场还紧。不能写成「让到同一个数」。
            deeper = params["discount_before"] - params["discount_after"]
            if back_from_plan:
                plan_unit = unit_contribution(params["price"], params["cost"], plan_d, params)[0]
                gain = result["unit_contribution_after"] - plan_unit
                lead = (f"折扣从这版计划的 {plan_d:.0%} 收回到 {params['discount_after']:.0%}"
                        f"（比计划少让 {(plan_d - params['discount_after']) * 100:.0f} 个点，"
                        f"每单多赚 {unit}{gain:.2f}）；上一场是 {params['discount_before']:.0%}，"
                        f"整场保本下限降到 {break_even_total} 单。")
            else:
                tail = ("和上一场持平" if deeper < 1e-9
                        else f"比上一场还少让 {deeper * 100:.0f} 个百分点")
                lead = (f"折扣收回到 {params['discount_after']:.0%}，{tail}：这版不再额外让利，"
                        f"每单净贡献 {unit}{result['unit_contribution_after']:.2f}；"
                        f"整场保本下限 {break_even_total} 单。")
        elif back_from_plan:
            # 「少让两个点」：相对计划是收，相对上一场仍是让。两个参照系都说出来，别只用一边。
            lead = (f"折扣从这版计划的 {plan_d:.0%} 收到 {params['discount_after']:.0%}"
                    f"（收回 {(plan_d - params['discount_after']) * 100:.0f} 个点）；不过上一场只有 "
                    f"{params['discount_before']:.0%}，这版仍比上一场多让 "
                    f"{(params['discount_after'] - params['discount_before']) * 100:.0f} 个点、"
                    f"每单少赚 {unit}{delta:.2f}；整场保本下限 {break_even_total} 单。")
        else:
            lead = (f"折扣从 {params['discount_before']:.0%} 让到 {params['discount_after']:.0%}，"
                    f"每单少赚 {unit}{delta:.2f}，这款原有 {sku_orders:.0f} 单一共少赚 "
                    f"{unit}{result['baseline_loss']:.0f}，整场保本下限被抬到 {break_even_total} 单。")
        if "打包能力" in blockers:
            lead += f"而且这个窗口最多接 {cap:.0f} 单。"
    elif focus == "capacity":
        gap = max(0.0, demand - cap)
        backlog_note = f"，已扣开播前积压 {backlog} 单" if backlog else ""
        lead = (f"{window:.0f} 分钟的打包窗口里，{params.get('packers') or 1} 人最多接 {cap:.0f} 单"
                f"{backlog_note}。")
        if gap:
            lead += f"按历史折算要发 {demand:.0f} 单，差 {gap:.0f} 单。"
            # 两个数各说各的：手不够是发不出去，保本是卖不够，别让读者自己去拼。
            short = break_even_total - cap
            if short > 0:
                lead += f"就算窗口接满 {cap:.0f} 单，离保本 {break_even_total} 单还差 {short:.0f} 单。"
        elif "经济门槛" in blockers:
            lead += (f"打包够用；但整场至少要卖 {break_even_total} 单才回本，"
                     f"每小时 {thr:.0f} 单，参照场只有 {ref:.0f} 单。")
        else:
            lead += f"按历史折算要发 {demand:.0f} 单，打包够用。"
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
            notes.append(f"不过这个打包窗口最多接 {cap:.0f} 单，主推款再好也受打包限制。")
        if not result["stock_ok"]:
            notes.append(f"库存只够 {stock['on_hand']} 件，撑不起按参照场估的单量。")
    else:
        lead = (f"整场至少要卖 {break_even_total} 单（参照场实测 "
                f"{result['reference_orders']:.0f} 单 + 追加门槛 {extra} 单）才回本；"
                f"按历史折算这版约 {demand:.0f} 单。")
        # 三种卡点不能共用一句：发得完却被门槛挡住时，写「发不完」是自打脸。
        if demand > cap:
            lead += f"这个打包窗口最多接 {cap:.0f} 单，这版发不完。"
        elif "接满也不够" in blockers:
            lead += f"就算窗口接满 {cap:.0f} 单，也够不到 {break_even_total} 单。"
        elif "经济门槛" in blockers and thr is not None:
            lead += (f"还差 {max(0, break_even_total - int(demand))} 单才到保本：追加时段每小时要 "
                     f"{thr:.1f} 单，参照场只有 {ref:.1f} 单。")
        elif blockers:
            lead += f"这个窗口能接 {cap:.0f} 单，够发。"
        else:
            lead += (f"这个窗口能接 {cap:.0f} 单，接得住；这场之后约 "
                     f"{round(late['late_orders'])} 单要跟，库存清掉 {stock['units_sold']} 件。")
            lead += _margin_note(demand, break_even_total)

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
