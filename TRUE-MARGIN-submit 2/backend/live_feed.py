"""让用户在页面上自己填排期接口：地址、方法、鉴权，点「测试」看前几场，点「接入」就上表。

为什么走服务端转发而不是页面直连：
- 页面 CSP 只允许连自己（connect-src 'self'），第三方域名直连会被浏览器拦掉；
- token 放浏览器里等于写在页面上，放服务端文件（600）才不裸奔；
- 平台返回的字段五花八门，服务端统一归一后再交给 live_port 校验，页面只认一张表。

边界：只支持 http/https，12 秒超时，最多读 512KB；拉回来是只读展示，
不写回平台，也不替用户做任何授权动作。
"""
import json
import os
from datetime import date
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from . import live_port
from .contracts import InputError

FILE = Path(__file__).resolve().parents[1] / "data" / "live-feed.json"
LIMIT = 512 * 1024
TIMEOUT = 12
LIST_KEYS = ("rows", "items", "sessions", "list", "data")


def _read():
    try:
        return json.loads(FILE.read_text())
    except (OSError, ValueError):
        return {}


def _write(payload):
    FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2))
    os.chmod(tmp, 0o600)
    os.replace(tmp, FILE)


def _clean_url(url):
    value = str(url or "").strip()
    parsed = urlparse(value)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise InputError("接口地址要填完整的 http:// 或 https:// 地址。")
    if parsed.hostname in ("169.254.169.254", "metadata.google.internal"):
        raise InputError("这个地址是云厂商的元数据服务，不能当排期接口。")
    return value


def _mask(token):
    token = str(token or "")
    return f"…{token[-4:]}" if token else ""


def save(source, url, method="GET", header="", token="", actor=""):
    source = source or "sample"
    config = {
        "url": _clean_url(url),
        "method": ("POST" if str(method).upper() == "POST" else "GET"),
        "header": str(header or "").strip()[:64],
        "token": str(token or "").strip()[:1024],
        "updated_at": date.today().isoformat(),
        "actor": str(actor or "")[:40],
    }
    if config["token"] and not config["header"]:
        config["header"] = "Authorization"
    if config["header"] and config["token"] and config["header"].lower() == "authorization" \
            and not config["token"].lower().startswith(("bearer ", "basic ")):
        config["token"] = "Bearer " + config["token"]
    payload = _read()
    payload[source] = config
    _write(payload)
    return status(source)


def clear(source):
    """断开接口：配置删掉，已经接进来的排期也撤掉，表回到按店铺生成。"""
    payload = _read()
    payload.pop(source or "sample", None)
    _write(payload)
    live_port.detach(source)
    return status(source)


def config(source="sample"):
    return _read().get(source or "sample") or {}


def status(source="sample"):
    saved = config(source)
    return {
        "configured": bool(saved.get("url")),
        "url": saved.get("url") or "",
        "method": saved.get("method") or "GET",
        "header": saved.get("header") or "",
        "token_tail": _mask(saved.get("token")),
        "updated_at": saved.get("updated_at") or "",
        "file": str(FILE),
    }


def _rows_from_payload(payload):
    """平台返回可能是数组，也可能包一层 data / items / rows；只认列表，不猜键名。"""
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        for key in LIST_KEYS:
            value = payload.get(key)
            if isinstance(value, list):
                return value
            if key == "data" and isinstance(value, dict):
                for inner in LIST_KEYS:
                    if isinstance(value.get(inner), list):
                        return value[inner]
    raise InputError("接口返回里没找到场次列表。要数组，或 data / items / rows / sessions 里的数组。")


def fetch(source="sample", pull=True):
    saved = config(source)
    if not saved.get("url"):
        raise InputError("还没配排期接口。先填地址，点「测试拉取」看看能不能读到。")
    headers = {"Accept": "application/json"}
    if saved.get("header") and saved.get("token"):
        headers[saved["header"]] = saved["token"]
    request = Request(saved["url"], headers=headers,
                      method="POST" if saved.get("method") == "POST" else "GET",
                      data=b"{}" if saved.get("method") == "POST" else None)
    try:
        with urlopen(request, timeout=TIMEOUT) as response:
            raw = response.read(LIMIT + 1)
    except HTTPError as error:
        raise InputError(f"接口返回 HTTP {error.code}。先确认地址和鉴权头对不对。") from None
    except (URLError, TimeoutError):
        raise InputError("接口连不上：检查地址、网络，或这个接口是否需要白名单。") from None
    if len(raw) > LIMIT:
        raise InputError("接口返回超过 512KB，不像一份排期表，先缩小范围。")
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise InputError("接口返回的不是 JSON，先把格式改成 JSON 数组。") from None
    rows = _rows_from_payload(payload)
    preview = [{"date": str(row.get("date") or row.get("starts_at") or "")[:10],
                "purpose": str(row.get("purpose") or row.get("live_title") or row.get("title") or "")[:40],
                "minutes": row.get("minutes") or row.get("duration_minutes"),
                "discount": row.get("discount") if row.get("discount") is not None else row.get("discount_rate")}
               for row in rows[:3] if isinstance(row, dict)]
    host = urlparse(saved["url"]).hostname or "外部接口"
    if not pull:
        return {"ok": True, "count": len(rows), "preview": preview, "provider": host, "attached": False}
    live_port.attach(source, rows, host)
    return {"ok": True, "count": len(rows), "preview": preview, "provider": host, "attached": True}
