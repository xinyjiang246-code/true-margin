"""Verify the configured model end to end before recording or submitting.

Run: python3 -B -m scripts.model_selfcheck
Reads ~/.true-margin.env (or the real environment). Sends three real requests:
  1. JSON clarification turn, the shape /api/investigation/clarify consumes
  2. one tool-calling turn against the real investigation TOOLS schema
  3. a full investigate_store run in live mode on the demo store
Nothing is written to data/ except one case-state merge, and the demo store is read-only.
"""

import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

os.environ.setdefault("TRUE_MARGIN_STORE", str(Path(__file__).resolve().parents[1] / "data" / "simulated-store.json"))

from backend.clarify import resolve
from backend.olist_store import load_store
from backend.store_investigation import TOOLS, investigate_store
from backend.workspace_agent import call_model, call_tool_model, model_config


def main():
    config = model_config()
    if config is None:
        print("FAIL 模型未配置：需要 TRUE_MARGIN_MODEL_ENDPOINT / _MODEL / _KEY，或 ~/.true-margin.env。")
        return 1
    endpoint, model, _ = config
    print(f"config  endpoint={endpoint}  model={model}  key=***{len(_) and 'set'}")
    store = load_store()
    question = "这些晚到单我该找谁核对什么？"
    ok = True

    began = time.time()
    try:
        plan = resolve(store, {"question": question, "sku": "HM-02", "start": store["history_start"],
                               "end": store["history_end"]}, lambda messages: call_model(
            config, messages, investigation_mode=True))
        print(f"clarify {plan['status']}  {time.time() - began:.1f}s  -> {plan.get('message', '')[:80]}")
        if plan["status"] == "proposal":
            print(f"        scope={plan['scope']}")
    except Exception as error:  # noqa: BLE001 - selfcheck reports any failure verbatim
        ok = False
        print(f"clarify FAIL  {error}")

    began = time.time()
    try:
        probe = [{"role": "system", "content": "Call exactly one tool, then stop."},
                 {"role": "user", "content": "先读这笔订单 E1 的时间线。"}]
        reply = call_tool_model(config, probe, TOOLS)
        names = [call["name"] for call in reply["tool_calls"]]
        print(f"tools   {time.time() - began:.1f}s  -> tool_calls={names} content={reply['content'][:60]!r}")
        if not names:
            ok = False
            print("tools   FAIL 模型没有返回工具调用")
    except Exception as error:  # noqa: BLE001
        ok = False
        print(f"tools   FAIL  {error}")

    began = time.time()
    try:
        report = investigate_store(store, {"sku": "HM-02", "start": store["history_start"],
                                           "end": store["history_end"], "question": question,
                                           "lens": "who"},
                                   lambda messages: call_tool_model(config, messages, TOOLS))
        calls = [(step["tool"], step["ok"]) for step in report.get("steps", [])]
        print(f"live    {time.time() - began:.1f}s  status={report['status']}  steps={calls}")
        print(f"        diagnosis={str(report.get('diagnosis'))[:110]}")
        if report.get("unverified_figures"):
            print(f"        unverified_figures={report['unverified_figures']}")
        if report["status"] != "ready_for_review":
            ok = False
    except Exception as error:  # noqa: BLE001
        ok = False
        print(f"live    FAIL  {error}")

    began = time.time()
    try:
        from backend.activity_intent import parse as parse_activity, parse_with_model
        from backend.activity_threshold import scenario
        base = scenario(store, {"sku": "HM-02"})
        seen = parse_with_model(lambda messages: call_model(config, messages, investigation_mode=True),
                                "大号收纳盒压了些库存，多播一小时、优惠再让三个点，再多叫个人打包，值不值？",
                                base, store)
        print(f"intent  {time.time() - began:.1f}s  mode={seen and seen.get('mode')}  "
              f"applied={seen and seen.get('applied')}  note={str(seen and seen.get('note'))[:60]}")
        if not seen or seen["applied"].get("packers") != 3 or "minutes_after" not in seen["applied"]:
            ok = False
            print("intent  FAIL 没把「多播一小时/多叫个人」读全；看 note 与 applied")
        rules = parse_activity("多播一小时，值不值？", base, store)
        print(f"        rule同题 focus={rules['focus']} applied={rules['applied']}")
    except Exception as error:  # noqa: BLE001
        ok = False
        print(f"intent  FAIL  {error}")

    print("RESULT", "PASS 可以录真实模型" if ok else "FAIL 先修上面第一条报错")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
