"""现场 5 句店主原话：先写预期，再分别跑本地规则和真实模型，看结论会不会变。

与 docs/ai-gain-evaluation.md 的区别：那份测的是旧 Olist 场景的澄清与物流选行；
这份只测首页卖的那件事——「这场直播做不做、做多大」。所以每一句都落在这家
2026 年末收纳店的具体参数上，并且记录「读错字段有没有改变最终建议」。

用法：
    python3 -B -m scripts.evaluate_live_gain                      # 只跑规则
    python3 -B -m scripts.evaluate_live_gain --live --repeats 2   # 加真实模型（需本机密钥）
"""
import argparse
import json
import time
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEMO_STORE = ROOT / "data" / "simulated-store.json"


def load_demo():
    """直接读演示店文件，不改进程环境变量：同一进程里还有别的测试用另一份数据。"""
    store = json.loads(DEMO_STORE.read_text())
    if not store.get("replay_order_id"):
        late = [order for order in store["orders"]
                if order.get("delivered_at") and order.get("estimated_delivery_at")
                and order["delivered_at"][:10] > order["estimated_delivery_at"][:10]]
        store["replay_order_id"] = (late or store["orders"])[0]["order_id"]
    return store

from backend import plugins as store_plugins  # noqa: E402
from backend.activity_intent import answer, apply as apply_intent, parse, parse_with_model  # noqa: E402
from backend.activity_threshold import evaluate, scenario  # noqa: E402
from backend.workspace_agent import call_model, model_config  # noqa: E402

# 预期在运行前写死：字段名与页面「听懂」里的一致；ask 表示应该先追问、不该直接算。
CASES = [
    {"id": "L1", "text": "半小时够吗？播完还得打包发货呢。",
     "why": "「半小时」是直播时长，还是取件前能打包的窗口？答错，产能差一倍。",
     "expect": {"ask": "window"}},
    {"id": "L2", "text": "原定两小时太长了，缩到 90 分钟吧。",
     "why": "缩短时长，不是加时；规则只认「多播」，容易读不到。",
     "expect": {"minutes_after": 90}},
    {"id": "L3", "text": "时间别动，就把多让的三个点收回来。",
     "why": "只动折扣、时长保持不变；要按当前折扣往回减 3 个点。",
     "expect": {"discount_after": 0.15, "minutes_after": 180}},
    {"id": "L4", "text": "这场换小号主推，再多叫一个人来打包。",
     "why": "同时换商品和人手；按产品口径「多叫一个人打包」是临时工档 = 3。",
     "expect": {"sku": "HM-01", "packers": 3}},
    {"id": "L5", "text": "大号还剩 30 件，播两小时，卖得完吗？",
     "why": "口述库存覆盖表里的 420 件；两小时而不是原定三小时。",
     "expect": {"inventory": 30, "minutes_after": 120}},
]


def base_params(store):
    profile = store_plugins.profile(store_plugins.load(), store_plugins.active_id())
    from backend.server import default_sku
    return scenario(store, dict(sku=default_sku(store), **store_plugins.activity_overrides(profile)))


def params_from(base, applied):
    intent = {"applied": dict(applied), "touched": sorted(applied), "mentioned": [],
              "focus": "all", "mode": "model", "note": "", "ask": None, "unsupported": None}
    return apply_intent(base, intent)


def verdict_of(store, params):
    result = evaluate(params)
    answer_data = answer(result, params, {"focus": "all", "applied": {}, "mentioned": []},
                         None, store.get("currency") or "USD")
    return {"verdict": answer_data.get("verdict"), "tone": answer_data.get("tone"),
            "threshold": result.get("threshold_orders"), "capacity": result.get("capacity"),
            "demand": result.get("demand_estimate"), "inventory": params.get("inventory"),
            "minutes": params.get("minutes_after"), "discount": params.get("discount_after")}


def field_pass(base, applied, expect):
    """逐字段判最终用到的数对不对；ask 用「有没有追问」判，不看具体措辞。

    「时间别动」这类话不会在 applied 里出现，但只要生效值仍是原时长就算对，
    所以比较的是 apply 之后的参数，不是模型/规则吐出的字典本身。
    """
    effective = params_from(base, {key: value for key, value in applied.items() if key != "ask"})
    checks = {}
    for key, want in expect.items():
        if key == "ask":
            checks[key] = applied.get("ask") is not None
        else:
            checks[key] = effective.get(key) == want
    return checks


def run(repeats=1, live=False):
    store = load_demo()
    base = base_params(store)
    planner = None
    model_name = None
    if live:
        config = model_config()
        if config is None:
            raise SystemExit("没有配置真实模型：需要 TRUE_MARGIN_MODEL_ENDPOINT / MODEL / KEY。")
        planner = lambda messages: call_model(config, messages, investigation_mode=True)
        model_name = config[1]
    rows = []
    for case in CASES:
        q = case["text"]
        started = time.time()
        rule = parse(q, base, store)
        rule_applied = {key: value for key, value in (rule.get("applied") or {}).items()
                        if key not in (rule.get("implicit") or [])}
        record = {"id": case["id"], "text": q, "why": case["why"], "expect": case["expect"],
                  "rule": {"applied": rule_applied, "ask": bool(rule.get("ask")),
                           "ask_field": (rule.get("ask") or {}).get("field"),
                           "unread": rule.get("unread"),
                           "checks": field_pass(base, dict(rule_applied, ask=rule.get("ask")), case["expect"])},
                  "seconds": None, "model": None}
        # 与产品一致：规则已经追问（或明确不支持）时，不再把这句话丢给模型。
        model_called = bool(planner) and not rule.get("ask") and not rule.get("unsupported")
        merged_applied = dict(rule_applied)
        if model_called:
            outputs = []
            for _ in range(repeats):
                intent = parse_with_model(planner, q, base, store)
                outputs.append(dict(intent.get("applied") or {}) if intent else {})
            applied = outputs[0]
            record["model"] = {"model": model_name, "runs": outputs, "applied": applied,
                               "checks": field_pass(base, applied, case["expect"]),
                               "stable": all(item == applied for item in outputs)}
            merged_applied = {**applied, **rule_applied}
        record["merged"] = merged_applied
        record["merged_checks"] = field_pass(base, dict(merged_applied, ask=rule.get("ask")), case["expect"])
        # 读错字段会不会改变最终建议：把「预期 / 规则 / 实际生效」各自算一遍。
        expected_params = params_from(base, {key: value for key, value in case["expect"].items()
                                             if key != "ask"})
        record["expected_outcome"] = ({"ask": "window"} if "ask" in case["expect"]
                                      else verdict_of(store, expected_params))
        if rule.get("ask") or rule.get("unread"):
            record["rule_outcome"] = {"ask": (rule.get("ask") or {}).get("field") or "unread"}
        else:
            record["rule_outcome"] = verdict_of(store, params_from(base, rule_applied))
        if rule.get("ask"):
            record["merged_outcome"] = {"ask": record["rule_outcome"]["ask"]}
        else:
            record["merged_outcome"] = verdict_of(store, params_from(base, merged_applied))
        if row_has_ask := ("ask" in case["expect"]):
            answer_text = "取件前只有半小时打包，按这个算"
            after = parse(f"{q}；{answer_text}", base, store)
            after_applied = {key: value for key, value in (after.get("applied") or {}).items()
                             if key not in (after.get("implicit") or [])}
            record["followup"] = {"answer": answer_text, "applied": after_applied,
                                  "outcome": verdict_of(store, params_from(base, after_applied))}
        record["seconds"] = round(time.time() - started, 2)
        rows.append(record)
    return {"version": "live-gain-v1", "date": date.today().isoformat(),
            "store": "一隅收纳（演示店）", "base": {key: base.get(key) for key in
                                                   ("sku", "name", "minutes_before", "minutes_after",
                                                    "discount_before", "discount_after", "packers", "inventory")},
            "model": model_name, "rows": rows}


def markdown(report):
    lines = [f"# 首页同一件事的 5 句现场问法（{report['date']}）", "",
             f"店铺：{report['store']}；基线：{report['base']['minutes_before']} 分钟、"
             f"{int(report['base']['discount_before'] * 100)}% 折扣、库存 {report['base']['inventory']} 件。",
             "预期在运行前写在脚本里，字段口径与页面「听懂」一致；模型只提参数，金额与结论仍由本地代码算。", "",
             "| 用例 | 店主原话 | 预期 | 规则读成 | 模型原始读取 | 实际生效（合并后） | 字段对错（规则 / 模型原始 / 生效） |",
             "| --- | --- | --- | --- | --- | --- | --- |"]
    total = len(report["rows"])
    rule_pass = sum(1 for row in report["rows"] if all(row["rule"]["checks"].values()))
    merged_pass = sum(1 for row in report["rows"] if all(row["merged_checks"].values()))
    gain = [row["id"] for row in report["rows"]
            if not all(row["rule"]["checks"].values()) and all(row["merged_checks"].values())]
    lines.insert(4, f"结果：规则单独 {rule_pass}/{total}，合并后 {merged_pass}/{total}；"
                    + (f"模型补上的正是 {'、'.join(gain)}。" if gain else "这 5 句里模型没有额外补分。"))

    def show(applied):
        return "、".join(f"{key}={value}" for key, value in applied.items()) if applied else "（没读到）"

    for row in report["rows"]:
        expect = row["expect"]
        expect_text = "先追问窗口" if "ask" in expect else show(expect)
        def mark(checks):
            return "全对" if all(checks.values()) else "错 " + "、".join(k for k, v in checks.items() if not v)
        if row["model"]:
            model_text = show(row["model"]["applied"]) + ("" if row["model"]["stable"] else "（多次不一致）")
            model_mark = mark(row["model"]["checks"])
        else:
            model_text = "未调用（规则已追问）" if row["rule"]["ask"] else "未跑"
            model_mark = "—"
        merged_text = "先追问" if row["merged_outcome"].get("ask") else show(row["merged"])
        lines.append(f"| {row['id']} | {row['text']} | {expect_text} | {show(row['rule']['applied'])} "
                     f"| {model_text} | {merged_text} "
                     f"| {mark(row['rule']['checks'])} / {model_mark} / {mark(row['merged_checks'])} |")
    lines += ["", "## 最终建议有没有被读错改变", ""]
    for row in report["rows"]:
        expected, merged = row["expected_outcome"], row["merged_outcome"]
        if "ask" in expected:
            verdict = f"预期先追问窗口；实际{'先追问窗口' if 'ask' in merged else '直接算了：' + str(merged.get('verdict'))}"
        else:
            same = expected.get("verdict") == merged.get("verdict")
            verdict = ("一致：" + str(merged.get("verdict"))) if same else (
                f"变了：{merged.get('verdict')}（门槛 {merged.get('threshold')}、"
                f"产能 {merged.get('capacity')}、需求 {merged.get('demand')}）")
        lines.append(f"- {row['id']}：{verdict}。")
    followups = [row for row in report["rows"] if row.get("followup")]
    if followups:
        lines += ["", "## 追问之后发生了什么", ""]
        for row in followups:
            after = row["followup"]
            lines.append(f"- {row['id']} 补一句「{after['answer']}」→ 生效字段 "
                         f"{show(after['applied'])}；产能 {after['outcome'].get('capacity')}、"
                         f"门槛 {after['outcome'].get('threshold')}、结论 {after['outcome'].get('verdict')}。")
    lines += ["", "## 怎么读这张表", "",
              "- 「规则」是现有关键词解析；「模型原始」是 DeepSeek 只提参数；「实际生效」是页面真正用的合并结果。",
              "- 模型的结构化字段里没有库存、也不会追问窗口：按分工这两件留给规则，合并后仍生效，不算模型漏读。",
              "- 规则也能答对的照实保留——这张表要说明增益在哪，不是证明模型样样都强。",
              "- 逐次原始返回与耗时见同名 JSON；这是 5 句小样本，不能推断总体成功率。",
              "", "## 视频里只展示一个差异", "",
              "用 L2：「原定两小时太长了，缩到 90 分钟吧。」规则模式下页面停在「没读懂」，"
              "模型模式下直接读到 90 分钟并给出「缩短时段」的结论；不剪工具调用记录，只拍这一句的前后对照。"]
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--output", default="docs/live-gain.json")
    parser.add_argument("--report", default="docs/live-gain.md")
    args = parser.parse_args()
    report = run(repeats=max(1, args.repeats), live=args.live)
    Path(args.output).write_text(json.dumps(report, ensure_ascii=False, indent=2))
    Path(args.report).write_text(markdown(report))
    print(markdown(report))


if __name__ == "__main__":
    main()
