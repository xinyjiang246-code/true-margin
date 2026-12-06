"""平台授权码接入：TikTok Shop 与抖店（抖音电商）开放平台。

真实授权需要应用资质（App Key / App Secret）和平台备案的回调地址。本机没有
这些凭证时，自动落到本地模拟授权页：链路（state → 跳转 → 回调 → 换 token →
落盘）全部真实执行，只是不访问外网，并在结果里标明 mode="mock"。

不要在页面或日志里回显完整 token，只显示尾号。
"""
import json
import os
import secrets
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent.parent
STATE_FILE = ROOT / "data" / "oauth-state.json"
TOKEN_FILE = ROOT / "data" / "oauth-token.json"
CRED_FILE = ROOT / "data" / "shop-credentials.json"
STATE_TTL = 600

PROVIDERS = {
    "tiktok": {
        "name": "TikTok Shop 美国站",
        "authorize": "https://auth.tiktok-shops.com/oauth/authorize",
        "token": "https://auth.tiktok-shops.com/api/v2/token/get",
        "env": ("TTS_APP_KEY", "TTS_APP_SECRET"),
        "scope": "seller.authorization",
        "note": "需要在 TikTok Shop Partner Center 建应用，回调地址要备案。",
    },
    "douyin": {
        "name": "抖音电商（抖店）",
        "authorize": "https://open.jinritemai.com/oauth/authorize",
        "token": "https://openapi-fxg.jinritemai.com/token/create",
        "env": ("DOUYIN_APP_KEY", "DOUYIN_APP_SECRET"),
        "scope": "",
        "note": "需要在抖店开放平台建应用，接口按 app_key/app_secret 加签。",
    },
}


def _read(path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


def _write(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2))
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def _apply_env(provider, record):
    """把本机保存的凭证放进环境变量，供 configured()/authorize_url()/exchange() 直接用。"""
    for env, key in zip(PROVIDERS[provider]["env"], ("app_key", "app_secret")):
        value = (record or {}).get(key)
        if value:
            os.environ[env] = value


def load_credentials():
    """启动时把落盘凭证装回环境变量。命令行显式给的 env 优先。"""
    saved = _read(CRED_FILE)
    for provider, record in saved.items():
        if provider not in PROVIDERS:
            continue
        for env, key in zip(PROVIDERS[provider]["env"], ("app_key", "app_secret")):
            value = (record or {}).get(key)
            if value and not os.environ.get(env):
                os.environ[env] = value


def save_credentials(provider, app_key, app_secret, secret_text, shop):
    """粘贴式接入：存 App Key/Secret，再用授权码换 token；或直接收 access_token。

    返回 {"mode": "pasted"|"live"|"configured", "token": {...}|None}。
    """
    if provider not in PROVIDERS:
        raise ValueError("不支持这个平台。")
    saved = _read(CRED_FILE)
    record = dict(saved.get(provider) or {})
    for key, value in (("app_key", app_key), ("app_secret", app_secret), ("shop", shop)):
        if value and str(value).strip():
            record[key] = str(value).strip()
    if app_key or app_secret:
        saved[provider] = record
        _write(CRED_FILE, saved)
        _apply_env(provider, record)

    text = str(secret_text or "").strip()
    if text and len(text) >= 24 and not text.startswith("code-"):
        # 过去的是一串 token：直接落盘，标成「粘贴接入」，可以马上拉单。
        token = save_token({"provider": provider, "access_token": text,
                            "refresh_token": None, "expires_at": None,
                            "shop_id": record.get("shop", "")}, "pasted")
        return {"mode": "pasted", "token": token}
    if text:
        if not configured(provider):
            raise ValueError("用授权码换 token 需要先填 App Key 和 App Secret。")
        token = exchange(provider, text, "")
        if record.get("shop"):
            token["shop_id"] = record["shop"]
        token = save_token(token, "live")
        return {"mode": "live", "token": token}
    if configured(provider):
        return {"mode": "configured", "token": None}
    raise ValueError("还差一步：填授权码或 access_token，才能完成接入。")


def configured(provider):
    return all(os.environ.get(key) for key in PROVIDERS[provider]["env"])


def describe():
    saved = _read(TOKEN_FILE)
    return [
        {
            "key": key,
            "name": item["name"],
            "configured": configured(key),
            "note": item["note"],
            "connected": saved.get("provider") == key,
        }
        for key, item in PROVIDERS.items()
    ]


def new_state(provider):
    states = {k: v for k, v in _read(STATE_FILE).items() if v.get("at", 0) > time.time() - STATE_TTL}
    token = secrets.token_urlsafe(24)
    states[token] = {"provider": provider, "at": time.time()}
    _write(STATE_FILE, states)
    return token


def consume_state(token):
    states = _read(STATE_FILE)
    entry = states.pop(token or "", None)
    if entry:
        _write(STATE_FILE, states)
    if not entry or entry.get("at", 0) <= time.time() - STATE_TTL:
        return None
    return entry["provider"]


def authorize_url(provider, redirect_uri, state):
    item = PROVIDERS[provider]
    if provider == "tiktok":
        query = {"app_key": os.environ["TTS_APP_KEY"], "state": state, "redirect_uri": redirect_uri}
    else:
        query = {"app_id": os.environ["DOUYIN_APP_KEY"], "response_type": "code",
                 "state": state, "redirect_uri": redirect_uri}
    return item["authorize"] + "?" + urlencode(query)


def exchange(provider, code, redirect_uri):
    """用授权码换 token。真实 provider 走 HTTPS，失败时抛 ValueError 交给页面展示。"""
    item = PROVIDERS[provider]
    key, secret = (os.environ[name] for name in item["env"])
    if provider == "tiktok":
        query = {"app_key": key, "app_secret": secret, "auth_code": code, "grant_type": "authorized_code"}
    else:
        query = {"app_key": key, "app_secret": secret, "code": code, "grant_type": "authorization_self"}
    request = Request(item["token"] + "?" + urlencode(query), method="POST")
    try:
        with urlopen(request, timeout=20) as response:
            payload = json.load(response)
    except HTTPError as error:
        raise ValueError(f"平台返回 HTTP {error.code}，请核对应用授权与回调地址备案。") from None
    except (URLError, TimeoutError, ValueError):
        raise ValueError("平台请求失败，请检查网络、凭证与回调地址。") from None
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict) or not data.get("access_token"):
        message = payload.get("message") if isinstance(payload, dict) else None
        raise ValueError(f"平台没有返回 access_token：{message or '响应缺少字段'}")
    return {
        "provider": provider,
        "access_token": data["access_token"],
        "refresh_token": data.get("refresh_token"),
        "expires_at": data.get("access_token_expire_in"),
        "shop_id": str(data.get("shop_id") or data.get("shop_cipher") or ""),
    }


def mock_token(provider):
    return {
        "provider": provider,
        "access_token": "mock-" + secrets.token_hex(16),
        "refresh_token": "mock-refresh-" + secrets.token_hex(8),
        "expires_at": int(time.time()) + 7 * 86400,
        "shop_id": "mock-shop-001",
    }


def save_token(token, mode):
    token = dict(token, mode=mode, granted_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
    _write(TOKEN_FILE, token)
    return token


def load_token():
    return _read(TOKEN_FILE)


def revoke():
    try:
        TOKEN_FILE.unlink()
    except OSError:
        pass


def status():
    token = load_token()
    saved = _read(CRED_FILE)
    credentials = [{"key": key, "name": PROVIDERS[key]["name"],
                    "app_key": (saved.get(key) or {}).get("app_key", ""),
                    "shop": (saved.get(key) or {}).get("shop", ""),
                    "has_secret": bool((saved.get(key) or {}).get("app_secret"))}
                   for key in PROVIDERS]
    if not token.get("access_token"):
        return {"connected": False, "providers": describe(), "credentials": credentials}
    tail = token["access_token"][-6:]
    expires = token.get("expires_at")
    return {
        "connected": True,
        "provider": token.get("provider"),
        "provider_name": PROVIDERS.get(token.get("provider"), {}).get("name", ""),
        "mode": token.get("mode", "live"),
        "shop_id": token.get("shop_id", ""),
        "token_tail": tail,
        "granted_at": token.get("granted_at"),
        "expires_at": expires,
        "expired": bool(isinstance(expires, (int, float)) and expires < time.time()),
        "providers": describe(),
        "credentials": credentials,
    }


PAGE = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>连接店铺</title><style>
:root{--ink:#14181f;--sub:#6b7280;--line:#e3e6eb;--accent:#1f6feb;--warn:#b45309}
body{margin:0;background:#f6f7f9;font:14px/1.7 -apple-system,"PingFang SC",sans-serif;color:var(--ink)}
.wrap{max-width:760px;margin:0 auto;padding:48px 20px 80px}
h1{font:600 24px/1.4 "Songti SC",serif;margin:0 0 6px}
p.lead{color:var(--sub);margin:0 0 28px}
.card{background:#fff;border:1px solid var(--line);border-radius:10px;padding:20px 22px;margin-bottom:14px}
.row{display:flex;justify-content:space-between;align-items:flex-start;gap:16px;padding:14px 0;border-top:1px dashed var(--line)}
.row:first-of-type{border-top:0;padding-top:0}
.name{font-weight:600}
.meta{color:var(--sub);font-size:12px;margin-top:2px}
a.btn,button.btn{display:inline-block;padding:7px 14px;border-radius:7px;border:1px solid var(--accent);
background:var(--accent);color:#fff;text-decoration:none;font-size:13px;cursor:pointer;font-family:inherit}
a.btn.ghost,button.btn.ghost{background:#fff;color:var(--accent)}
.tag{display:inline-block;font-size:11px;padding:1px 7px;border-radius:4px;margin-left:6px;vertical-align:1px}
.tag.mock{background:#fff7e6;color:var(--warn);border:1px solid #f3d19e}
.tag.ok{background:#eaf5ee;color:#1a7f45;border:1px solid #c3e2cd}
.state{font-size:13px;color:var(--sub)}
.kv{display:grid;grid-template-columns:120px 1fr;gap:6px 12px;font-size:13px;margin:12px 0 0}
.kv b{font-weight:500;color:var(--sub)}
.note{background:#f0f4ff;border-left:3px solid var(--accent);padding:10px 14px;font-size:13px;color:#33415c;border-radius:0 6px 6px 0}
</style></head><body><div class="wrap">__BODY__</div></body></html>"""


def _render(body):
    return PAGE.replace("__BODY__", body)


def page():
    state = status()
    rows = []
    for item in state["providers"]:
        if state["connected"] and state.get("provider") == item["key"]:
            action = '<button class="btn ghost" onclick="fetch(\'/api/oauth/revoke\',{method:\'POST\'}).then(()=>location.reload())">断开</button>'
            flag = '<span class="tag ok">已连接</span>'
        else:
            action = f'<a class="btn" href="/oauth/start?provider={item["key"]}">去授权</a>'
            flag = '' if item["configured"] else '<span class="tag mock">本机无凭证 · 模拟授权</span>'
        if state["connected"] and state.get("provider") == item["key"]:
            state_text = "令牌已保存在本机，拉订单会复用它；过期后重新授权即可。"
        elif item["configured"]:
            state_text = "应用凭证已配置，将跳转平台真实授权页。"
        else:
            state_text = "未配置 App Key/Secret，将走本地模拟授权页，链路真实、不访问外网。"
        rows.append(f"""<div class="row"><div><div class="name">{item['name']}{flag}</div>
<div class="meta">{item['note']}</div><div class="state">{state_text}</div></div><div>{action}</div></div>""")

    if state["connected"]:
        mode = '<span class="tag mock">模拟授权</span>' if state["mode"] == "mock" else '<span class="tag ok">真实授权</span>'
        head = f"""<div class="card"><h1>店铺已连接 {mode}</h1>
<p class="lead">下面的凭证保存在本机 <code>data/oauth-token.json</code>，权限 600，页面只显示尾号。</p>
<div class="kv"><b>平台</b><span>{state['provider_name']}</span>
<b>店铺</b><span>{state['shop_id'] or '—'}</span>
<b>Token</b><span>…{state['token_tail']}</span>
<b>授权时间</b><span>{state['granted_at']}</span>
<b>状态</b><span>{'已过期，需刷新' if state['expired'] else '有效'}</span></div></div>"""
    else:
        head = """<div class="card"><h1>连接店铺</h1>
<p class="lead">授权码模式：点「去授权」跳到平台，同意后带 code 回到本机，换 token 后落盘。之后拉订单只用这个 token。</p></div>"""

    body = head + """<div class="card">""" + "".join(rows) + """</div>
<div class="note">真实接入还差两步：在平台建应用拿到 App Key/Secret，并把回调地址备案为
<code>http://127.0.0.1:8800/oauth/callback</code>（或你的正式域名）。凭证只放环境变量，不进代码库。</div>
<p style="margin-top:22px"><a href="/investigation" style="color:#6b7280;font-size:13px">← 回到调查页</a></p>"""
    return _render(body)


def mock_page(provider, state):
    name = PROVIDERS[provider]["name"]
    return _render(f"""<div class="card"><h1>模拟授权页 <span class="tag mock">非真实平台</span></h1>
<p class="lead">本机没有 {name} 的应用凭证，所以用这一页代替平台的授权界面。点同意后走的是和真实授权完全相同的回调与换 token 流程。</p>
<div class="note">界面上的店铺、令牌都是本地生成的，不能用于访问任何真实店铺。配置 {"/".join(PROVIDERS[provider]["env"])} 后，这里会自动换成平台真实授权页。</div>
<p style="margin-top:20px"><a class="btn" href="/oauth/callback?code=mock-{secrets.token_hex(8)}&state={state}">同意并返回</a>
<a class="btn ghost" href="/connect" style="margin-left:8px">取消</a></p></div>""")


def result_page(ok, message, token=None):
    if ok:
        mode = '<span class="tag mock">模拟授权</span>' if token.get("mode") == "mock" else '<span class="tag ok">真实授权</span>'
        body = f"""<div class="card"><h1>授权完成 {mode}</h1>
<p class="lead">{message}</p>
<div class="kv"><b>Token</b><span>…{token['access_token'][-6:]}</span>
<b>保存位置</b><span>data/oauth-token.json（权限 600）</span></div>
<p style="margin-top:20px"><a class="btn" href="/connect">查看连接状态</a></p></div>"""
    else:
        body = f"""<div class="card"><h1>授权没有完成</h1>
<p class="lead">{message}</p>
<p style="margin-top:20px"><a class="btn" href="/connect">返回重试</a></p></div>"""
    return _render(body)


load_credentials()
