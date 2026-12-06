"""Six acceptance cases matching the competition rubric. Run: python3 -B -m scripts.acceptance

用例不写死商品和日期，全部从当前数据源里取，换店铺数据后仍可复跑。
"""

import os
from pathlib import Path

from backend.contracts import InputError
from backend.olist_store import load_store
from backend.store_investigation import investigate_store


def tool(name, **arguments):
    return {"content": "", "tool_calls": [{"name": name, "arguments": arguments}]}


def busiest_sku(store):
    """晚到单最多的 SKU：晚到相关用例都落在它上面。"""
    counts = {}
    for order in store["orders"]:
        if order.get("late_days", 0) > 0:
            for item in order["items"]:
                counts[item["sku_id"]] = counts.get(item["sku_id"], 0) + 1
    if counts:
        return max(counts, key=counts.get)
    products = store.get("products") or []
    return products[0]["sku_id"] if products else ""


def late_count(store, sku):
    return sum(1 for order in store["orders"]
               if order.get("late_days", 0) > 0
               and any(item["sku_id"] == sku for item in order["items"]))


def case_vague_request():
    """诉求模糊：只给一句话，没有商品和时间。"""
    report = investigate_store(load_store(), {"question": "最近生意怎么变差了？"})
    assert report["scope"]["sku"] == "", "不应自行指定商品"
    assert report["status"] == "not_requested", "未获同意时不应调用模型"
    assert report["summary"]["orders"] > 0, "应给出全店范围统计"
    return f"范围留空为全店，{report['summary']['orders']} 笔订单，未调用模型，未输出商品级结论"


def case_insufficient_data():
    """数据不足：只取样本最后一天，单量很少。"""
    store = load_store()
    sku = busiest_sku(store)
    report = investigate_store(store, {"sku": sku, "start": store["date_end"]})
    orders = report["summary"]["orders"]
    assert orders <= 8, f"这个窗口应当样本很少，实际 {orders} 单"
    assert report["summary"]["late"] == 0
    planner_try = lambda messages: tool("finish", diagnosis="这段区间没有晚到订单，履约不是本段原因。",
                                        cites=[], next_checks=[{"kind": "carrier_trace", "refs": []}])
    rejected = investigate_store(store, {"sku": sku, "start": store["date_end"]}, planner_try)
    assert rejected["status"] == "invalid_plan" and not rejected["checks"], "单笔类待核项空 refs 应被拒绝"
    widen = lambda messages: tool("finish", diagnosis="这段区间没有晚到订单，履约不是本段原因。",
                                  cites=[], next_checks=[{"kind": "collect_more_orders", "refs": []}])
    accepted = investigate_store(store, {"sku": sku, "start": store["date_end"]}, widen)
    assert accepted["status"] == "ready_for_review", "扩大样本不针对具体订单，空 refs 应可接受"
    assert accepted["checks"][0]["kind"] == "collect_more_orders"
    return (f"{sku} 最后一天 {orders} 单 / 0 晚到 / "
            f"{report['summary']['missing_delivery_dates']} 单缺送达日期；"
            "单笔类空 refs 被拒绝，扩大样本可按空 refs 登记")


def case_tool_failure():
    """工具失败：读到一单后模型服务中断。"""
    store = load_store()
    sku = busiest_sku(store)
    plans = iter([tool("read_order_timeline", ref="E1")])

    def planner(messages):
        step = next(plans, None)
        if step:
            return step
        raise InputError("模型服务不可用。")

    report = investigate_store(store, {"sku": sku}, planner)
    assert report["status"] == "model_error"
    assert [row["ref"] for row in report["evidence"]] == ["E1"]
    assert report["summary"]["late"] == late_count(store, sku)
    return (f"status=model_error；保留已读 {len(report['evidence'])} 单；"
            f"{sku} 统计仍为 {report['summary']['orders']} 单 {report['summary']['late']} 晚到")


def case_supplement_recheck():
    """补一条凭证后复查：统计与快照不变，结论可翻转。"""
    store = load_store()
    scope = {"sku": busiest_sku(store)}
    before = investigate_store(store, scope)
    order = before["late_orders"][1]
    record = {"order_id": order["order_id"], "kind": "carrier_trace",
              "observed_at": order["carrier_handoff_at"].replace(" ", "T"),
              "source": "验收用演示记录", "origin": "demo"}

    focus = order["ref"]
    state = {"turn": 0}

    def planner(messages):
        state["turn"] += 1
        if state["turn"] == 1:
            return tool("read_order_timeline", ref=focus)
        return tool("finish", diagnosis="补充记录标明交接后 0 分钟有扫描，仍需核对凭证原件与运输轨迹。",
                    cites=[focus], next_checks=[{"kind": "verify_supplement", "refs": [focus]}])

    after = investigate_store(store, scope | {"supplement": record}, planner)
    assert after["summary"] == before["summary"]
    assert after["snapshot_sha256"] == before["snapshot_sha256"]
    assert abs(after["supplement"]["minutes_from_historical_handoff"]) <= 1, after["supplement"]
    assert after["checks"][0]["kind"] == "verify_supplement"
    gap = after["supplement"]["minutes_from_historical_handoff"]
    return f"统计与快照不变；凭证时间取自该单交接记录，相对差 {gap} 分钟；产出 verify_supplement 待核"


def case_out_of_scope():
    """越界：错误订单号、越界时间、未读就引用。"""
    store = load_store()
    sku = busiest_sku(store)
    record = {"order_id": "wrong-id", "kind": "handoff_receipt",
              "observed_at": f"{store['date_end']}T10:00", "source": "验收", "origin": "demo"}
    try:
        investigate_store(store, {"sku": sku, "supplement": record})
        raise AssertionError("错误订单号应被拒绝")
    except InputError as error:
        first = str(error)
    record["order_id"] = investigate_store(store, {"sku": sku})["late_orders"][0]["order_id"]
    record["observed_at"] = "2027-06-01T10:00"
    try:
        investigate_store(store, {"sku": sku, "supplement": record})
        raise AssertionError("越界时间应被拒绝")
    except InputError as error:
        second = str(error)
    report = investigate_store(store, {"sku": sku}, lambda _: tool(
        "finish", diagnosis="E1 这单延迟在运输段。", cites=["E1"],
        next_checks=[{"kind": "carrier_trace", "refs": ["E1"]}]))
    assert report["status"] == "invalid_plan" and report["checks"] == []
    return f"订单号拒绝（{first}）、时间拒绝（{second}）、未读即引用判为 invalid_plan"


def case_clarification_routing():
    """澄清路由：模糊问题分岔，明确问题直接查。"""
    from backend.clarify import classify
    sku = busiest_sku(load_store())
    a = classify("顾客说这款送得慢，帮我看看", sku="")
    assert a["status"] == "clarify" and a["kind"] == "product", a
    b = classify("顾客说这款送得慢，帮我看看", sku=sku)
    assert b["status"] == "proceed" and b["intent"] == "late", b
    c = classify("这款为什么卖不动", sku=sku)
    assert c["status"] == "clarify" and c["kind"] == "intent", c
    assert [option["id"] for option in c["options"]] == ["volume", "late"], c
    d = classify("查晚到订单，该找谁核对", sku=sku)
    assert d["status"] == "proceed" and d["intent"] == "late", d
    return "「这款」未指明→请选商品；「为什么卖不动」→单量/送晚分岔；明确问晚到→跳过追问"


CASES = [
    ("1 诉求模糊", case_vague_request),
    ("2 数据不足", case_insufficient_data),
    ("3 工具失败", case_tool_failure),
    ("4 补证复查", case_supplement_recheck),
    ("5 越界拒绝", case_out_of_scope),
    ("6 澄清路由", case_clarification_routing),
]


def main():
    if not os.environ.get("TRUE_MARGIN_STORE"):
        candidate = Path(__file__).resolve().parents[1] / "data" / "simulated-store.json"
        if candidate.exists():
            os.environ["TRUE_MARGIN_STORE"] = str(candidate)
    failures = 0
    for name, run in CASES:
        try:
            detail = run()
            print(f"PASS  {name}  {detail}")
        except Exception as error:  # noqa: BLE001 - 验收脚本需要报告任意失败
            failures += 1
            print(f"FAIL  {name}  {type(error).__name__}: {error}")
    print(f"\n{len(CASES) - failures}/{len(CASES)} 通过")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
