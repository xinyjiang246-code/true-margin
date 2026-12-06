"""这一场在时间轴上的位置：今天、还有几天、前后有没有大促、上一场是什么时候。

只从店铺数据和传入的「今天」推出来，不编平台日历。缺字段就留 None，
页面显示「待确认」，不拿演示值冒充实情。
"""
from datetime import date, timedelta

EVENT_STATE = {"planned": "未开始", "finished": "已结束", "running": "进行中"}


def _d(value):
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def build(store, today=None):
    """today 可注入，测试用；默认取本机日期。"""
    today = today or date.today()
    sessions = store.get("live_sessions") or []
    planned = next((row for row in sessions if row.get("status") == "planned"), {})
    finished = [row for row in sessions if row.get("status") == "finished"]
    finished.sort(key=lambda row: str(row.get("starts_at") or ""))
    last = finished[-1] if finished else {}

    session_date = _d(planned.get("starts_at"))
    days_to = (session_date - today).days if session_date else None

    events = []
    for row in store.get("activity_calendar") or []:
        start, end = _d(row.get("starts_on")), _d(row.get("ends_on") or row.get("starts_on"))
        if not start:
            continue
        if end and end >= today:
            state = "进行中" if start <= today else "未开始"
        else:
            state = EVENT_STATE.get(row.get("status"), "已结束")
        events.append({
            "id": row.get("activity_id"),
            "name": str(row.get("name") or "").split("（")[0].split("(")[0].strip(),
            "start": start.isoformat(),
            "end": (end or start).isoformat(),
            "state": state,
            "days_to": (start - today).days,
            "covers_session": bool(session_date and start <= session_date <= (end or start)),
        })

    upcoming = sorted((row for row in events if row["days_to"] >= 0), key=lambda row: row["days_to"])
    next_event = upcoming[0] if upcoming else None
    # 本场是不是踩在某个活动窗口里：踩在里面才算「大促场」，否则是日常场。
    inside = next((row for row in events if row["covers_session"]), None)

    last_date = _d(last.get("starts_at"))
    return {
        "today": today.isoformat(),
        "weekday": "周" + "一二三四五六日"[today.weekday()],
        "session_date": session_date.isoformat() if session_date else None,
        "session_time": str(planned.get("starts_at") or "")[11:16] or None,
        "days_to_session": days_to,
        "phase": (None if days_to is None else
                  ("就是今天" if days_to == 0 else
                   (f"还有 {days_to} 天" if days_to > 0 else f"已过 {-days_to} 天"))),
        "kind": ("大促场" if inside else ("日常场" if session_date else None)),
        "event": {"id": inside["id"], "name": inside["name"]} if inside else None,
        "next_event": next_event,
        "events": events[-4:],
        "last_session": {
            "date": last_date.isoformat() if last_date else None,
            "days_ago": (today - last_date).days if last_date else None,
            "orders": last.get("orders"),
            "minutes": last.get("minutes"),
        } if last else None,
        "data_until": store.get("history_end"),
    }
