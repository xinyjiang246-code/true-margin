"""飞书群机器人配置：页面里粘贴 webhook，只写本机，不进仓库。

国内版 open.feishu.cn 与海外版 open.larksuite.com 都接受；保存后立即生效，
不用重启服务。真实环境变量优先于文件，方便比赛当天临时覆盖。
"""

import json
import os
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

from .contracts import InputError
from .feishu_daily import WEBHOOK_ENV

FILE = Path.home() / ".true-margin-feishu.env"
HOSTS = ("open.feishu.cn", "open.larksuite.com")


def load():
    """把已保存的 webhook 读进环境；已有环境变量时不覆盖。"""
    if os.environ.get(WEBHOOK_ENV):
        return
    try:
        text = FILE.read_text(encoding="utf-8")
    except OSError:
        return
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        if key.strip() == WEBHOOK_ENV:
            os.environ[WEBHOOK_ENV] = value.strip().strip('"').strip("'")


def _tail(value):
    text = str(value or "")
    return f"…{text[-6:]}" if len(text) > 10 else ("已设置" if text else "")


def state():
    webhook = os.environ.get(WEBHOOK_ENV, "")
    parsed = urlparse(webhook)
    return {
        "configured": bool(webhook),
        "host": parsed.hostname or "",
        "tail": _tail(webhook),
        "file": str(FILE),
        "file_exists": FILE.exists(),
    }


def save(webhook):
    url = str(webhook or "").strip()
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname not in HOSTS:
        raise InputError("请填飞书群机器人 Webhook：https://open.feishu.cn/… 或 https://open.larksuite.com/…")
    if "/hook/" not in parsed.path:
        raise InputError("这个地址不像群机器人 Webhook，路径里应该有 /hook/。")
    FILE.write_text(
        "# TRUE MARGIN 飞书群机器人 · 由页面「设置与授权」写入，权限 600，不进仓库\n"
        f"{WEBHOOK_ENV}={url}\n", encoding="utf-8")
    os.chmod(FILE, 0o600)
    os.environ[WEBHOOK_ENV] = url
    return state()


def test():
    webhook = os.environ.get(WEBHOOK_ENV, "")
    if not webhook:
        raise InputError("还没有填飞书群机器人 Webhook。")
    body = json.dumps({"msg_type": "text",
                       "content": {"text": "TRUE MARGIN 已接上这个群：活动定稿后可以点「推送飞书」。"}},
                      ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(webhook, data=body,
                                     headers={"Content-Type": "application/json; charset=utf-8"})
    with urllib.request.urlopen(request, timeout=10) as response:
        reply = json.loads(response.read().decode("utf-8") or "{}")
    if reply.get("code") not in (0, None):
        raise RuntimeError(f"飞书返回错误：{reply.get('code')} {reply.get('msg', '')}".strip())
    return True
