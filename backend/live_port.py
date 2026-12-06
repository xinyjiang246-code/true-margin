"""真实店铺排期接入口岸：平台接口还没有，契约先钉住。

现在能进来三种排期：
- 本机生成：按店铺场次 + 活动日历推的（没有外部数据时的底稿）；
- 手动：店主在页面上改的；
- 外部：平台排期接口 / 平台导出的场次表推进来的（本模块负责接）。

真实接入还没打通（TikTok Shop 没有公开的「直播场次」读取接口，需要应用资质和
具体接口授权），所以这里只做三件事，不假装联网：
1. 把「进来一行排期要有什么字段」写成契约，接入方照着填；
2. 提供一个校验 + 落盘的入口，未来任何取数程序把 rows 交给 attach() 即可；
3. 让页面能显示当前排期到底是本机推的，还是外部接进来的。

外部数据只写到 data/live-port.json，不进提交包，也不回写平台。
"""
import json
import os
from datetime import date
from pathlib import Path

from .contracts import InputError

FILE = Path(__file__).resolve().parents[1] / "data" / "live-port.json"

# 接入方可以按平台的字段名交，这里统一成页面用的字段；不认识的字段直接拒绝，
# 免得「看着接上了、其实一个字没读进来」。
ALIASES = {
    "date": "date", "starts_at": "date", "start_time": "date", "live_date": "date",
    "purpose": "purpose", "title": "purpose", "live_title": "purpose", "note": "purpose",
    "minutes": "minutes", "duration_minutes": "minutes", "duration": "minutes",
    "discount": "discount", "discount_rate": "discount",
    "status": "status",
}

FIELDS = [
    {"key": "date", "type": "YYYY-MM-DD", "required": True, "note": "开播日期"},
    {"key": "purpose", "type": "文字 ≤40 字", "required": True, "note": "这一场要干什么"},
    {"key": "minutes", "type": "30–600", "required": True, "note": "单场时长（分钟）"},
    {"key": "discount", "type": "0–0.99", "required": True, "note": "折扣率，0.15 表示让 15%"},
    {"key": "status", "type": "待播 / 已播 / 今天", "required": False, "note": "不填按日期推"},
]

CONTRACT = {
    "endpoint": "POST /api/investigation/schedule  {action: 'attach', source, provider, rows}",
    "mode": "push",
    "fields": FIELDS,
    "aliases": {key: value for key, value in ALIASES.items() if key != value},
    "limits": "一次最多 31 场；日期必须是 YYYY-MM-DD；同一数据源重复接入以最后一次为准。",
    "blocked": "平台排期接口未配置：需要应用资质与场次读取权限，本机没有凭证，接不进来真实场次。",
}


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


def _normalize(rows):
    if not isinstance(rows, list):
        raise InputError("外部排期要是一个列表。")
    out = []
    for raw in rows:
        if not isinstance(raw, dict):
            raise InputError("外部排期的每一场要是对象。")
        row, unknown = {}, []
        for key, value in raw.items():
            name = ALIASES.get(str(key))
            if name is None:
                unknown.append(str(key))
                continue
            row[name] = value
        if unknown:
            raise InputError(f"外部排期里有不认识的字段：{'、'.join(sorted(set(unknown)))}。"
                             f"可用的字段：{'、'.join(sorted(set(ALIASES.values())))}。")
        out.append(row)
    return out


def attach(source, rows, provider="external"):
    """外部取数程序把场次交给这里：校验、归一、落盘，和手改版分开存。"""
    from .live_schedule import _clean  # 复用同一套校验，避免两处口径漂移

    clean = _clean(_normalize(rows))
    today = date.today().isoformat()
    for row in clean:
        row["origin"] = "外部"
        # 平台多半不交「今天/已播/待播」，这里按日期补，免得整张表都写待播。
        if row.get("status") not in ("今天", "已播"):
            row["status"] = "今天" if row["date"] == today else ("已播" if row["date"] < today else "待播")
    payload = _read()
    payload[source or "sample"] = {
        "provider": str(provider or "external")[:40],
        "rows": clean,
        "updated_at": date.today().isoformat(),
    }
    _write(payload)
    return status(source)


def detach(source):
    payload = _read()
    payload.pop(source or "sample", None)
    _write(payload)
    return status(source)


def rows(source):
    record = _read().get(source or "sample") or {}
    return record.get("rows") or []


def status(source="sample"):
    record = _read().get(source or "sample") or {}
    attached = bool(record.get("rows"))
    return {
        "mode": "external" if attached else "local",
        "provider": record.get("provider") or "",
        "rows": len(record.get("rows") or []),
        "updated_at": record.get("updated_at") or "",
        "contract": CONTRACT,
    }
