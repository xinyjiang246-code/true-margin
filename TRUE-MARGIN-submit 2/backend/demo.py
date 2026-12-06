"""Create isolated copies of the synthetic scenarios used in both demo modes."""

import json
import re
from copy import deepcopy
from pathlib import Path

from .contracts import InputError
from .engine import analyze

SCENARIO_PATH = Path(__file__).resolve().parents[1] / "tests/fixtures/competition_scenarios.json"
ANSWERS = ("none_reported", "material", "unknown")
USD_AMOUNT = re.compile(r"[0-9]{1,18}(?:\.[0-9]{1,2})?")
LEDGER_EDIT_FIELDS = ("net_sales", "product_cost", "fees", "logistics")
CAMPAIGN_EDIT_FIELDS = ("spend", "attributed_revenue")
WEEK_LABEL = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


def load_scenarios():
    return json.loads(SCENARIO_PATH.read_text(encoding="utf-8"))


def prepare_snapshot(scenarios, scenario, product_cost=None, edits=None):
    if not isinstance(scenario, str) or scenario not in scenarios:
        raise InputError("请选择合成样本 A、B 或 C。")
    payload = deepcopy(scenarios[scenario])
    if product_cost is not None:
        if scenario != "B":
            raise InputError("本周进货成本编辑仅适用于样本 B。")
        if not isinstance(product_cost, str) or not USD_AMOUNT.fullmatch(product_cost):
            raise InputError("进货成本请输入非负美元金额，最多两位小数。")
        request = payload["request"]
        cell = next(row for row in payload["snapshot"]["cells"]
                    if row["sku"] in request["skus"] and row["week"] in request["weeks"])
        cell["ledger"]["product_cost"] = product_cost
    if edits is not None:
        apply_edits(payload, edits)
    return payload


def apply_edits(payload, edits):
    """Apply validated per-week edits to the synthetic copy only."""
    if not isinstance(edits, dict):
        raise InputError("账目编辑须为按周组织的对象。")
    cells = payload["snapshot"]["cells"]
    for week, fields in edits.items():
        if not isinstance(week, str) or not WEEK_LABEL.fullmatch(week):
            raise InputError("编辑的周标签须为 YYYY-MM-DD。")
        cell = next((row for row in cells if row["week"] == week), None)
        if cell is None:
            raise InputError(f"样本中没有 {week} 的账页，无法编辑。")
        if not isinstance(fields, dict) or not fields:
            raise InputError("每周编辑须为非空字段对象。")
        for name, value in fields.items():
            if name == "net_orders":
                if type(value) is not int or value < 0:
                    raise InputError("净订单须为非负整数。")
                cell["net_orders"] = value
            elif name in LEDGER_EDIT_FIELDS:
                _edit_amount(value, name)
                ledger = cell.get("ledger")
                if ledger is None:
                    ledger = {"source": "synthetic:edited-ledger"}
                    cell["ledger"] = ledger
                ledger[name] = value
            elif name in CAMPAIGN_EDIT_FIELDS:
                _edit_amount(value, name)
                campaigns = cell.get("campaigns") or []
                if not campaigns:
                    raise InputError("该周没有广告行；请先在样本中登记广告活动，再编辑花费或归因收入。")
                campaigns[0][name] = value
            else:
                raise InputError(f"不支持编辑字段：{name}。")


def _edit_amount(value, name):
    if not isinstance(value, str) or not USD_AMOUNT.fullmatch(value):
        raise InputError(f"{name} 请输入非负美元金额，最多两位小数。")


def run_request(scenarios, request):
    if not isinstance(request, dict):
        raise InputError("请求须提供样本、成本、澄清答案与工具失败开关。")
    required = {"scenario", "product_cost", "interference", "simulate_failure"}
    keys = set(request)
    if not required <= keys or keys - required - {"edits"}:
        raise InputError("请求须提供样本、成本、澄清答案与工具失败开关，可选账目编辑。")
    if request["interference"] not in ANSWERS or type(request["simulate_failure"]) is not bool:
        raise InputError("请确认同期变化；工具失败开关须为布尔值。")
    payload = prepare_snapshot(scenarios, request["scenario"], request["product_cost"], request.get("edits"))
    report = analyze(payload, competition_preview=True, interference=request["interference"],
                     simulate_failure=request["simulate_failure"])
    report["provenance"] = scenarios[request["scenario"]].get("provenance")
    return report
