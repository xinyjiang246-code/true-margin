"""结案与已登记凭证的本地状态。

「结案」不能只在当前页面生效：刷新、换范围、重启服务、每天定时推送，
都要认同一份结案记录，否则「明天不再出现」就是空话。
这里只存两个列表，写在 data/case-state.json，原子替换，读不到就当空。
"""

import json
import os
from pathlib import Path

# 走查与集成测试用 TRUE_MARGIN_STATE 指到临时文件，免得和店主本机的结案记录互相覆盖。
STATE_PATH = Path(os.environ.get("TRUE_MARGIN_STATE")
                  or Path(__file__).resolve().parent.parent / "data" / "case-state.json")
FIELDS = ("order_id", "kind", "observed_at", "source", "origin")


def load():
    try:
        raw = json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"closed": [], "receipts": []}
    if not isinstance(raw, dict):
        return {"closed": [], "receipts": []}
    closed = [item for item in raw.get("closed", []) if isinstance(item, str)]
    receipts = [item for item in raw.get("receipts", []) if isinstance(item, dict)]
    return {"closed": closed, "receipts": receipts}


def save(state):
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, STATE_PATH)


def merge(state, receipts=(), closed=()):
    known = {(item.get("order_id"), item.get("kind")) for item in state["receipts"]}
    merged = list(state["receipts"])
    for item in receipts or ():
        if not isinstance(item, dict):
            continue
        key = (item.get("order_id"), item.get("kind"))
        if key in known:
            continue
        known.add(key)
        merged.append({field: item.get(field) for field in FIELDS})
    return {"closed": list(dict.fromkeys([*state["closed"], *(closed or ())])),
            "receipts": merged}
