"""声明式插件：只读 JSON，不执行插件里的任何代码。

一个插件就是一份带白名单字段的 JSON，声明四类东西之一：
- profile：店铺口径（打包产能、临时工价、退损、证据门槛）
- rule：规则参数（证据强度四项权重、结案/申诉分数线）
- source：数据来源（CSV 列名别名，换一套表头也能导）
- action：动作出口（飞书卡片标题前缀、webhook 环境变量名）

加载失败不致命：坏文件被跳过并附原因，页面能看到「哪份没读进来、为什么」。
"""

import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "plugins"
KINDS = ("profile", "rule", "source", "action")
ALLOWED_KEYS = {"id", "kind", "title", "version", "note", "data"}
# 口径里允许覆盖的活动参数：都是「店不一样、数就不一样」的费率与产能。
ACTIVITY_KNOBS = ("pack_per_hour", "temp_hourly", "ad_spend_delta", "fixed_cost_per_hour",
                  "return_rate", "return_handling", "commission_rate")
# 声明式插件不该出现这些键：出现就说明有人想让它执行东西。
FORBIDDEN = ("exec", "eval", "script", "shell", "cmd", "command", "handler", "import", "require")
MAX_BYTES = 64 * 1024
MAX_DEPTH = 5


class PluginError(ValueError):
    pass


def _walk(value, depth=0):
    if depth > MAX_DEPTH:
        raise PluginError("嵌套太深（最多 5 层）。")
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise PluginError("键必须是字符串。")
            low = key.lower()
            if any(word in low for word in FORBIDDEN):
                raise PluginError(f"不允许出现键「{key}」：插件只能声明数据，不能声明可执行内容。")
            _walk(item, depth + 1)
    elif isinstance(value, list):
        for item in value:
            _walk(item, depth + 1)
    elif isinstance(value, float):
        if not math.isfinite(value):
            raise PluginError("数值必须是有限数。")
    elif value is None or isinstance(value, (str, int, bool)):
        return
    else:
        raise PluginError("值只能是字符串、数字、布尔或它们的列表/对象。")


def _validate(path, raw):
    if not isinstance(raw, dict):
        raise PluginError("顶层必须是 JSON 对象。")
    extra = set(raw) - ALLOWED_KEYS
    if extra:
        raise PluginError(f"不认识的字段：{'、'.join(sorted(extra))}。")
    kind = raw.get("kind")
    if kind not in KINDS:
        raise PluginError(f"kind 必须是 {'/'.join(KINDS)} 之一。")
    pid = raw.get("id")
    if not isinstance(pid, str) or not pid or len(pid) > 40:
        raise PluginError("id 必须是 1–40 个字符。")
    if any(ch not in "abcdefghijklmnopqrstuvwxyz0123456789-" for ch in pid):
        raise PluginError("id 只能用小写字母、数字和连字符。")
    title = raw.get("title")
    if not isinstance(title, str) or not title or len(title) > 80:
        raise PluginError("title 必须是 1–80 个字符。")
    if not isinstance(raw.get("data"), dict):
        raise PluginError("data 必须是对象。")
    _walk(raw)
    return {"id": pid, "kind": kind, "title": title,
            "version": str(raw.get("version") or ""),
            "note": str(raw.get("note") or ""),
            "data": raw["data"], "file": str(path)}


def load(root=None):
    """读全部插件。坏文件进 rejected，不影响其它插件。"""
    base = Path(root or ROOT)
    items, rejected = [], []
    if not base.exists():
        return {"items": [], "rejected": [{"file": str(base), "reason": "插件目录不存在。"}]}
    for path in sorted(base.rglob("*")):
        if not path.is_file() or path.name.startswith("."):
            continue
        rel = str(path.relative_to(base))
        if path.suffix.lower() != ".json":
            if path.suffix.lower() in (".py", ".js", ".sh", ".ts"):
                rejected.append({"file": rel, "reason": "插件只接受 JSON 声明；可执行文件不加载。"})
            continue
        try:
            if path.stat().st_size > MAX_BYTES:
                raise PluginError("文件超过 64KB。")
            raw = json.loads(path.read_text(encoding="utf-8"))
            items.append(_validate(rel, raw))
        except (OSError, ValueError) as error:
            rejected.append({"file": rel, "reason": str(error)})
    seen = {}
    for item in items:
        key = (item["kind"], item["id"])
        if key in seen:
            rejected.append({"file": item["file"], "reason": f"与 {seen[key]} 重复，后加载的这份已忽略。"})
            item["ignored"] = True
        else:
            seen[key] = item["file"]
    items = [item for item in items if not item.get("ignored")]
    return {"items": items, "rejected": rejected}


def of_kind(bundle, kind):
    return [item for item in bundle["items"] if item["kind"] == kind]


def profile(bundle, wanted=None):
    profiles = of_kind(bundle, "profile")
    if not profiles:
        return None
    if wanted:
        for item in profiles:
            if item["id"] == wanted:
                return item
    for item in profiles:
        if item["id"] == "default":
            return item
    return profiles[0]


def activity_overrides(shop):
    """口径包里能影响活动计算的参数，其余键一律不生效。"""
    if not shop:
        return {}
    data = (shop.get("data") or {}).get("activity") or {}
    out = {}
    for key in ACTIVITY_KNOBS:
        value = data.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
            out[key] = float(value)
    return out


def evidence_config(bundle, shop=None):
    """证据强度：默认四项等权，规则插件可改权重，口径包可改分数线。"""
    weights = {"complete": 40, "origin": 20, "window": 20, "consistency": 20}
    close_at, claim_at = 50, 80
    for rule in of_kind(bundle, "rule"):
        if rule["id"] != "evidence":
            continue
        data = rule["data"]
        raw = data.get("weights") or {}
        for key in weights:
            value = raw.get(key)
            if isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value <= 100:
                weights[key] = float(value)
        for key, name in (("close_at", "close_at"), ("claim_at", "claim_at")):
            value = data.get(name)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                if key == "close_at":
                    close_at = float(value)
                else:
                    claim_at = float(value)
    if shop:
        data = (shop.get("data") or {}).get("evidence") or {}
        for key in ("close_at", "claim_at"):
            value = data.get(key)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                if key == "close_at":
                    close_at = float(value)
                else:
                    claim_at = float(value)
    total = sum(weights.values()) or 1.0
    return {"weights": weights, "total": total,
            "close_at": close_at, "claim_at": claim_at}


def column_aliases(bundle):
    """数据来源插件：字段 → 可接受的表头写法。默认那份就是现在的模板列名。"""
    for item in of_kind(bundle, "source"):
        data = item["data"]
        mapping = data.get("columns")
        if isinstance(mapping, dict) and mapping:
            return {str(key): [str(alias) for alias in (value if isinstance(value, list) else [value])]
                    for key, value in mapping.items()}
    return {}


def summary(bundle):
    return {
        "items": [{"id": item["id"], "kind": item["kind"], "title": item["title"],
                   "version": item["version"], "file": item["file"]} for item in bundle["items"]],
        "rejected": bundle["rejected"],
    }


# ---- 当前生效的口径：环境变量优先，其次 data/active-profile.json，最后 default ----

import os

PROFILE_FILE = Path(os.environ.get("TRUE_MARGIN_PROFILE_FILE")
                    or Path(__file__).resolve().parent.parent / "data" / "active-profile.json")


def active_id():
    env = os.environ.get("TRUE_MARGIN_PROFILE")
    if env:
        return env.strip()
    try:
        raw = json.loads(PROFILE_FILE.read_text(encoding="utf-8"))
        value = raw.get("id") if isinstance(raw, dict) else None
        if isinstance(value, str) and value.strip():
            return value.strip()
    except (OSError, ValueError):
        pass
    return "default"


def set_active(pid):
    PROFILE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = PROFILE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps({"id": pid}, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, PROFILE_FILE)
