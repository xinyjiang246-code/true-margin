"""直播排期：按店铺场次 + 活动日历生成一张可改的日程。

三种来源，页面上分开标：
- 店铺场次：数据里真实存在的场次（已播/待播），不能编。
- 生成：按「今天 → 本场」和活动窗口推出来的示例，日常场与活动场目的不同。
- 手动：店主改过或加过的，按数据源分别存本机，换数据源各自独立。

换店铺（演示 / 导入 / 接入）时 build() 重新按那份数据生成，排期自动跟着变。
"""
import json
import os
from datetime import date, timedelta
from pathlib import Path

from . import schedule as store_schedule
from .contracts import InputError

FILE = Path(__file__).resolve().parents[1] / "data" / "live-schedule.json"
MAX_ROWS = 31

# 没有活动窗口时，按星期给一个不重复的目的，避免整周都写「日常直播」。
WEEKDAY_PURPOSE = {
    0: "清库存（压货款轮着播）",
    1: "日常维持（保住评分和权重）",
    2: "折扣测试（小步试价）",
    3: "日常维持（保住评分和权重）",
    4: "上新预热（下一场先铺）",
    5: "周末场（流量高，主推款）",
    6: "周末场（流量高，主推款）",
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


def _weekday(day):
    return "周" + "一二三四五六日"[day.weekday()]


def generated(store, today=None):
    """从今天排到本场，加上上一场做参照。"""
    ctx = store_schedule.build(store, today)
    start = date.fromisoformat(ctx["today"])
    end = date.fromisoformat(ctx["session_date"]) if ctx["session_date"] else start + timedelta(days=6)
    planned = next((row for row in store.get("live_sessions") or [] if row.get("status") == "planned"), {})
    session_minutes = int(planned.get("minutes") or 120)
    session_discount = float(planned.get("discount") or 0.15)
    windows = ctx.get("events") or []
    rows = []
    if ctx.get("last_session") and ctx["last_session"].get("date"):
        rows.append({
            "date": ctx["last_session"]["date"],
            "weekday": _weekday(date.fromisoformat(ctx["last_session"]["date"])),
            "purpose": "常规场（已播，本场参照）",
            "minutes": int(ctx["last_session"].get("minutes") or 120),
            "discount": 0.15,
            "status": "已播",
            "origin": "店铺场次",
        })
    day = start
    while day <= end and len(rows) < MAX_ROWS:
        iso = day.isoformat()
        is_session = iso == ctx.get("session_date")
        inside = next((row for row in windows if row["start"] <= iso <= row["end"]), None)
        soon = next(((row, (date.fromisoformat(row["start"]) - day).days) for row in windows
                     if 0 < (date.fromisoformat(row["start"]) - day).days <= 2), None)
        if is_session:
            name = (ctx.get("event") or {}).get("name") or "本场"
            purpose = f"{name}开播（主推 + 清货）"
        elif inside and iso != inside["start"]:
            purpose = f"{inside['name']}预热（攒观看，不硬冲）"
        elif inside:
            purpose = f"{inside['name']}首日（先试节奏）"
        elif soon:
            purpose = f"{soon[0]['name']}前 {soon[1]} 天：预热（攒观看，不硬冲）"
        else:
            purpose = WEEKDAY_PURPOSE[day.weekday()]
        rows.append({
            "date": iso,
            "weekday": _weekday(day),
            "purpose": purpose,
            "minutes": session_minutes if is_session else 120,
            "discount": session_discount if is_session else 0.15,
            "status": "今天" if iso == ctx["today"] else ("待播" if iso > ctx["today"] else "已过"),
            "origin": "店铺场次" if is_session else "生成",
        })
        day += timedelta(days=1)
    return rows


def _clean(rows):
    if not isinstance(rows, list):
        raise InputError("排期要是一个列表。")
    if len(rows) > MAX_ROWS:
        raise InputError(f"一次最多排 {MAX_ROWS} 场。")
    out = []
    for row in rows:
        if not isinstance(row, dict):
            raise InputError("每一场要是对象。")
        day = str(row.get("date") or "")[:10]
        try:
            date.fromisoformat(day)
        except ValueError:
            raise InputError("排期日期要用 YYYY-MM-DD。") from None
        purpose = str(row.get("purpose") or "").strip()[:40]
        if not purpose:
            raise InputError("每一场都要写一句目的，空着等于没排。")
        try:
            minutes = int(row.get("minutes") or 0)
            discount = float(row.get("discount") or 0)
        except (TypeError, ValueError):
            raise InputError("时长和折扣要填数字。") from None
        if not 30 <= minutes <= 600:
            raise InputError("单场时长要在 30–600 分钟之间。")
        if not 0 <= discount < 1:
            raise InputError("折扣要在 0–99% 之间。")
        out.append({"date": day, "weekday": _weekday(date.fromisoformat(day)), "purpose": purpose,
                    "minutes": minutes, "discount": round(discount, 4),
                    "status": str(row.get("status") or "待播")[:6], "origin": "手动"})
    return sorted(out, key=lambda item: item["date"])


def build(store, source="sample", today=None):
    from . import live_port  # 延迟导入：接入口岸反过来要用这里的校验，顶层互相 import 会成环

    port = live_port.status(source)
    saved = _read().get(source) or {}
    if saved.get("rows"):
        return {"source": source, "manual": True, "external": port["mode"] == "external",
                "today": (today or date.today()).isoformat(), "rows": saved["rows"], "port": port,
                "note": "这份是你改过的排期，存在本机；点「按店铺重新生成」会覆盖回按数据推的那版。"}
    external = live_port.rows(source)
    if external:
        return {"source": source, "manual": False, "external": True,
                "today": (today or date.today()).isoformat(), "rows": external, "port": port,
                "note": f"这份排期来自外部接入（{port['provider'] or '外部'}），共 {len(external)} 场；"
                        "平台数据变了要重新接一次，手改仍以本机这份为准。"}
    rows = generated(store, today)
    return {"source": source, "manual": False, "external": False,
            "today": (today or date.today()).isoformat(), "rows": rows, "port": port,
            "note": "按店铺场次和活动日历推的排期：日常场、预热场、大促场目的不同。可以直接改，改完存本机。"}


def save(source, rows):
    clean = _clean(rows)
    payload = _read()
    payload[source] = {"rows": clean, "updated_at": date.today().isoformat()}
    _write(payload)
    return {"source": source, "manual": True, "rows": clean}


def reset(source):
    payload = _read()
    payload.pop(source, None)
    _write(payload)
    return {"source": source, "manual": False}
