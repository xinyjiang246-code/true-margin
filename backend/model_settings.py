"""模型配置：读、存、测。

密钥只落在 ~/.true-margin.env（600），页面永远只看得到尾号 4 位。
真实环境里已经 export 的同名变量优先，不会被文件覆盖。
"""

import os
import time
from pathlib import Path
from urllib.parse import urlparse

from .contracts import InputError
from .workspace_agent import call_model, model_config

FILE = Path.home() / ".true-margin.env"
KEYS = ("TRUE_MARGIN_MODEL_ENDPOINT", "TRUE_MARGIN_MODEL", "TRUE_MARGIN_MODEL_KEY", "TRUE_MARGIN_MODEL_THINKING",
        "TRUE_MARGIN_MODELS")


def choices(model="", endpoint=""):
    """可选模型清单：TRUE_MARGIN_MODELS 逗号分隔优先；没配时 DeepSeek 端点给官方两个模型。"""
    raw = os.environ.get("TRUE_MARGIN_MODELS") or _file_values().get("TRUE_MARGIN_MODELS", "")
    listed = [item.strip() for item in raw.split(",") if item.strip()]
    if not listed:
        if urlparse(endpoint).hostname == "api.deepseek.com":
            listed = ["deepseek-chat", "deepseek-reasoner"]
        elif model:
            listed = [model]
    if model and model not in listed:
        listed.insert(0, model)
    return listed


def resolve(config, wanted):
    """按本轮请求选模型：不传用配置默认；传了必须在可选清单里，否则报错不静默回退。"""
    if config is None:
        return None, None
    wanted = str(wanted or "").strip()
    if not wanted:
        return config, config[1]
    allowed = choices(config[1], config[0])
    if wanted not in allowed:
        raise InputError(f"模型不在可选清单里：{'、'.join(allowed)}。")
    return (config[0], wanted, config[2]), wanted


def _file_values():
    values = {}
    try:
        for line in FILE.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip().strip('"').strip("'")
    except OSError:
        pass
    return values


def _tail(value):
    text = str(value or "")
    return f"…{text[-4:]}" if len(text) > 8 else ("已设置" if text else "")


def state(demo=False):
    values = _file_values()
    endpoint = os.environ.get("TRUE_MARGIN_MODEL_ENDPOINT") or values.get("TRUE_MARGIN_MODEL_ENDPOINT", "")
    model = os.environ.get("TRUE_MARGIN_MODEL") or values.get("TRUE_MARGIN_MODEL", "")
    key = os.environ.get("TRUE_MARGIN_MODEL_KEY") or values.get("TRUE_MARGIN_MODEL_KEY", "")
    from_env = bool(os.environ.get("TRUE_MARGIN_MODEL_KEY")) and not values.get("TRUE_MARGIN_MODEL_KEY")
    configured = bool(endpoint and model and key and urlparse(endpoint).scheme == "https")
    return {
        "configured": configured,
        "mode": "demo" if demo else ("live" if configured else "none"),
        "endpoint": endpoint,
        "host": urlparse(endpoint).hostname or "",
        "model": model,
        "models": choices(model, endpoint),
        "key_tail": _tail(key),
        "key_from": "环境变量" if from_env else ("配置文件" if key else "未设置"),
        "file": str(FILE),
        "file_exists": FILE.exists(),
        "thinking": os.environ.get("TRUE_MARGIN_MODEL_THINKING", ""),
    }


def save(endpoint, model, key=None):
    endpoint = str(endpoint or "").strip()
    model = str(model or "").strip()
    parsed = urlparse(endpoint)
    if parsed.scheme != "https" or not parsed.hostname:
        raise InputError("接口地址必须是 https:// 开头的完整地址，例如 https://api.deepseek.com/chat/completions。")
    if not model:
        raise InputError("请填模型名，例如 deepseek-chat。")
    if key is not None:
        key = str(key).strip()
        if key and len(key) < 8:
            raise InputError("密钥太短，看起来不像一把完整的 key。")
    current = _file_values()
    if key:
        current["TRUE_MARGIN_MODEL_KEY"] = key
    elif not current.get("TRUE_MARGIN_MODEL_KEY") and not os.environ.get("TRUE_MARGIN_MODEL_KEY"):
        raise InputError("第一次配置需要填密钥。")
    current["TRUE_MARGIN_MODEL_ENDPOINT"] = endpoint
    current["TRUE_MARGIN_MODEL"] = model
    lines = ["# TRUE MARGIN 模型配置 · 由页面「设置与授权」写入，权限 600，不进仓库", ""]
    for name in KEYS:
        if current.get(name):
            lines.append(f"{name}={current[name]}")
    FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.replace(tmp, FILE)
    try:
        FILE.chmod(0o600)
    except OSError:
        pass
    for name in ("TRUE_MARGIN_MODEL_ENDPOINT", "TRUE_MARGIN_MODEL", "TRUE_MARGIN_MODEL_KEY"):
        if current.get(name):
            os.environ[name] = current[name]
    return state()


def probe(demo=False):
    """真发一次最小请求。演示模式不发网络请求，直接说明被替身接管。"""
    if demo:
        return {"ok": False, "demo": True, "ms": 0,
                "message": "当前是演示模式，模型调用被本地替身接管；要真测请在启动时去掉 --demo-model。"}
    config = model_config()
    if config is None:
        return {"ok": False, "message": "还没有可用配置：接口地址、模型名、密钥三项都要有。"}
    started = time.monotonic()
    try:
        reply = call_model(config, [{"role": "user", "content": "只回复两个字：可用"}], investigation_mode=True)
    except Exception as error:  # noqa: BLE001 - 网络/鉴权错误都要原样告诉店主
        return {"ok": False, "ms": int((time.monotonic() - started) * 1000),
                "message": f"连通失败：{type(error).__name__}：{str(error)[:160]}"}
    ms = int((time.monotonic() - started) * 1000)
    return {"ok": True, "ms": ms, "reply": str(reply)[:120],
            "message": f"连通正常，{ms} 毫秒返回。"}
