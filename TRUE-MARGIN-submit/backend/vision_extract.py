"""凭证图片 / PDF 识别：视觉模型只抄原文，不判断晚到、不给结论。

商家手上的凭证三种形态都有：后台截图、PDF 面单、手机拍的签收单。纯 OCR 拿得到
字、拿不到字段，照片还会掉字，所以这里用视觉模型按固定 schema 摘录：

    {"order_id": "...", "events": [{"time": "YYYY-MM-DD HH:MM", "text": "原文"}], "carrier": "..."}

摘录结果回填到「物流轨迹原文」输入框，仍要商家自己核对、再点提取首扫。模型看不到
订单表，也不替人结案；姓名、电话、地址在提示词里就被要求剔除。
"""
import base64
import json
import os
import subprocess
import tempfile
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from .contracts import InputError
from .workspace_agent import model_config

FILE = Path.home() / ".true-margin.env"
KEYS = ("TRUE_MARGIN_VISION_ENDPOINT", "TRUE_MARGIN_VISION_MODEL", "TRUE_MARGIN_VISION_KEY")
MAX_BYTES = 6 * 1024 * 1024

PROMPT = """你在帮商家把一张物流凭证的原文抄下来。只摘录，不判断，不补全。
只输出一个 JSON 对象，不要解释：
{"order_id":"凭证上的完整订单号，没有就空字符串",
 "events":[{"time":"YYYY-MM-DD HH:MM","text":"该行原文事件"}],
 "carrier":"承运商名称，没有就空字符串"}
规则：
1. 逐字摘录事件，时间按凭证写的换算成 YYYY-MM-DD HH:MM，换算不了就留空字符串。
2. 看不清、被遮挡的字段留空，绝对不要猜，不要编造单号或时间。
3. 丢掉收件人姓名、电话、街道地址，只留城市级信息。
4. 不要给晚到与否的结论，不要写建议。"""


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


def config():
    """视觉模型配置。没单独填 endpoint/key 时，沿用主模型的接口和密钥。"""
    values = _file_values()
    main = model_config()
    endpoint = os.environ.get("TRUE_MARGIN_VISION_ENDPOINT") or values.get("TRUE_MARGIN_VISION_ENDPOINT") or (main[0] if main else "")
    key = os.environ.get("TRUE_MARGIN_VISION_KEY") or values.get("TRUE_MARGIN_VISION_KEY") or (main[2] if main else "")
    model = os.environ.get("TRUE_MARGIN_VISION_MODEL") or values.get("TRUE_MARGIN_VISION_MODEL") or ""
    if not model or not key or urlparse(endpoint).scheme != "https":
        return None
    return (endpoint, model, key)


def state():
    values = _file_values()
    found = config()
    return {
        "configured": bool(found),
        "model": found[1] if found else (values.get("TRUE_MARGIN_VISION_MODEL") or ""),
        "host": urlparse(found[0]).hostname if found else "",
        "key_tail": _tail(values.get("TRUE_MARGIN_VISION_KEY")),
        "fallback": not bool(values.get("TRUE_MARGIN_VISION_MODEL")),
        "file": str(FILE),
    }


def save(endpoint, model, key=None):
    endpoint = str(endpoint or "").strip()
    model = str(model or "").strip()
    if endpoint and urlparse(endpoint).scheme != "https":
        raise InputError("接口地址要 https:// 开头，例如 https://ark.cn-beijing.volces.com/api/v3/chat/completions。")
    if not model:
        raise InputError("请填视觉模型名，例如 doubao-vision-pro 或 gpt-4o-mini。")
    current = _file_values()
    if key:
        current["TRUE_MARGIN_VISION_KEY"] = str(key).strip()
    if endpoint:
        current["TRUE_MARGIN_VISION_ENDPOINT"] = endpoint
    current["TRUE_MARGIN_VISION_MODEL"] = model
    FILE.parent.mkdir(parents=True, exist_ok=True)
    lines = ["# TRUE MARGIN 模型配置 · 由页面「设置与授权」写入，权限 600，不进仓库", ""]
    for name in ("TRUE_MARGIN_MODEL_ENDPOINT", "TRUE_MARGIN_MODEL", "TRUE_MARGIN_MODEL_KEY",
                 "TRUE_MARGIN_MODEL_THINKING") + KEYS:
        if current.get(name):
            lines.append(f"{name}={current[name]}")
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, FILE)
    for name in ("TRUE_MARGIN_MODEL_ENDPOINT", "TRUE_MARGIN_MODEL", "TRUE_MARGIN_MODEL_KEY",
                 "TRUE_MARGIN_MODEL_THINKING") + KEYS:
        if current.get(name):
            os.environ[name] = current[name]
    return state()


def to_png(data, filename):
    """PDF 先转成第一页 PNG（macOS sips）；图片原样通过。"""
    lowered = str(filename or "").lower()
    if not (lowered.endswith(".pdf") or data[:4] == b"%PDF"):
        return data
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder) / "in.pdf"
        target = Path(folder) / "out.png"
        source.write_bytes(data)
        try:
            subprocess.run(["sips", "-s", "format", "png", "-Z", "2200", str(source), "--out", str(target)],
                           check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
            return target.read_bytes()
        except (subprocess.SubprocessError, OSError):
            raise InputError("这份 PDF 转不成图片，请截一页图再传。") from None


def _ask(png, found):
    endpoint, model, key = found
    encoded = base64.b64encode(png).decode()
    payload = {
        "model": model, "temperature": 0, "max_tokens": 900,
        "messages": [{"role": "user", "content": [
            {"type": "text", "text": PROMPT},
            {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{encoded}"}},
        ]}],
    }
    request = Request(endpoint, data=json.dumps(payload).encode(),
                      headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    try:
        with urlopen(request, timeout=45) as response:
            content = json.loads(response.read(1024 * 1024))["choices"][0]["message"]["content"]
    except HTTPError as error:
        reason = {401: "视觉模型鉴权失败，请检查密钥。", 402: "账户余额不足。",
                  429: "调用太频繁，稍等再试。", 404: "这个模型名在该接口下不存在。"}
        raise InputError(reason.get(error.code, f"视觉模型返回 HTTP {error.code}。")) from error
    except (URLError, TimeoutError, OSError):
        raise InputError("连不上视觉模型，检查网络或接口地址。") from None
    except (ValueError, KeyError, IndexError, TypeError):
        raise InputError("视觉模型没按约定返回，换一张更清楚的图再试。") from None
    return _parse(content)


def _parse(content):
    text = str(content or "").strip()
    if text.startswith("```"):
        text = text.split("```")[1] if "```" in text[3:] else text.strip("`")
        text = text.removeprefix("json").strip()
    try:
        return json.loads(text)
    except ValueError:
        raise InputError("模型返回的不是 JSON，这次不采信。可以改用粘贴原文。") from None


def extract(data, filename):
    """返回 {order_id, events, carrier, raw_text}；raw_text 直接回填输入框。"""
    if not data:
        raise InputError("文件是空的。")
    if len(data) > MAX_BYTES:
        raise InputError("图片太大（上限 6MB），压一下再传。")
    found = config()
    if not found:
        raise InputError("还没配视觉模型。到「设置与授权 · 视觉模型」填接口和模型名，或改用粘贴原文。")
    parsed = _ask(to_png(data, filename), found)
    if not isinstance(parsed, dict):
        raise InputError("模型返回格式不对，这次不采信。")
    order_id = str(parsed.get("order_id") or "").strip()
    carrier = str(parsed.get("carrier") or "").strip()
    events = []
    for item in parsed.get("events") or []:
        if not isinstance(item, dict):
            continue
        when = str(item.get("time") or "").strip()
        what = str(item.get("text") or "").strip()
        if what:
            events.append({"time": when, "text": what})
    if not events and not order_id:
        raise InputError("这张图里没读出事件或单号，换清楚一点的图，或改用粘贴。")
    lines = []
    if order_id:
        lines.append(f"订单号：{order_id}")
    if carrier:
        lines.append(f"承运商：{carrier}")
    for item in events:
        lines.append(f"{item['time']} {item['text']}".strip())
    return {"order_id": order_id, "events": events, "carrier": carrier, "raw_text": "\n".join(lines)}
