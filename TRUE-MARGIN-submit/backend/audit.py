"""写操作留痕：谁、什么时候、改了哪一单、改前改后。

结案、补凭证、撤销结案、导入、改口径都记一行 JSONL；页面「运行记录」里按时间倒序看。
只记业务动作，不记登录态、不记密钥。审计文件不进提交包，也不参与计算。
"""

import json
import os
from datetime import datetime
from pathlib import Path

PATH = Path(os.environ.get("TRUE_MARGIN_AUDIT")
            or Path(__file__).resolve().parent.parent / "data" / "audit.jsonl")
MAX_READ = 200
ACTIONS = {
    "supplement": "补凭证",
    "close": "结案",
    "reopen": "撤销结案",
    "import": "导入订单表",
    "profile": "换店铺口径",
    "config": "改模型配置",
}


def record(action, actor, target="", detail=None, source=""):
    line = {
        "at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "action": action,
        "action_label": ACTIONS.get(action, action),
        "actor": (actor or "").strip()[:40] or "本机操作人",
        "target": str(target or "")[:80],
        "source": source,
        "detail": detail or {},
    }
    try:
        PATH.parent.mkdir(parents=True, exist_ok=True)
        with PATH.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(line, ensure_ascii=False) + "\n")
    except OSError:
        return False
    return True


def recent(limit=20):
    try:
        lines = PATH.read_text(encoding="utf-8").splitlines()[-MAX_READ:]
    except OSError:
        return []
    out = []
    for line in reversed(lines):
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            out.append(row)
        if len(out) >= limit:
            break
    return out


def diff(before, after):
    """结案/补凭证的前后差：只记单号与凭证种类，不记整份状态。"""
    added_closed = [item for item in after.get("closed", []) if item not in before.get("closed", [])]
    before_keys = {(item.get("order_id"), item.get("kind")) for item in before.get("receipts", [])}
    added_receipts = [{"order_id": item.get("order_id"), "kind": item.get("kind")}
                      for item in after.get("receipts", [])
                      if (item.get("order_id"), item.get("kind")) not in before_keys]
    return {"closed_added": added_closed, "receipts_added": added_receipts}
