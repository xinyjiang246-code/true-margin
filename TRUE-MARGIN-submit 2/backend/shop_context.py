"""这一家店、这一场活动：首页常驻的当班上下文。

只从店铺数据里读，不引入任何外部假设。缺字段就留 None，前端显示「待确认」，
不拿演示默认值冒充这家店。
"""

MARKET = {"US": "TikTok Shop 美区"}
TIMEZONE = {"US": "America/Los_Angeles"}


def _short_date(value):
    text = str(value or "")[:10]
    if len(text) != 10:
        return text
    month, day = int(text[5:7]), int(text[8:10])
    return f"{month} 月 {day} 日"


def _clean_activity(name):
    return str(name or "").split("（")[0].split("(")[0].strip()


def context(store):
    sessions = store.get("live_sessions") or []
    planned = next((row for row in sessions if row.get("status") == "planned"), {})
    finished = next((row for row in sessions if row.get("status") == "finished"), {})
    calendar = store.get("activity_calendar") or []
    activity = next((row for row in calendar if row.get("status") == "planned"), {})
    country = store.get("country") or ""
    planned_date = str(planned.get("starts_at") or activity.get("starts_on") or "")[:10]
    name = _clean_activity(activity.get("name")) or "本场直播"
    label = f"{_short_date(planned_date)}{name}" if planned_date else name
    return {
        "name": store.get("name") or "未命名店铺",
        "seller_id": store.get("seller_id"),
        "country": country,
        "market": MARKET.get(country, "TikTok Shop"),
        "currency": store.get("currency") or "USD",
        "timezone": TIMEZONE.get(country),
        "data_until": store.get("history_end"),
        "data_from": store.get("history_start"),
        "session": {
            "id": planned.get("session_id"),
            "date": planned_date or None,
            "starts_at": planned.get("starts_at"),
            "minutes": planned.get("minutes"),
            "discount": planned.get("discount"),
            "label": label,
            "status": planned.get("status") or ("planned" if planned_date else None),
        },
        "activity": {"id": activity.get("activity_id"), "name": name,
                     "starts_on": activity.get("starts_on"), "ends_on": activity.get("ends_on")},
        "reference": {
            "id": finished.get("session_id"), "date": str(finished.get("starts_at") or "")[:10],
            "orders": finished.get("orders"), "minutes": finished.get("minutes"),
            "note": "独立的模拟场次汇总，和普通订单没有逐单对应关系",
        },
    }


def planned_session_date(store):
    return (context(store).get("session") or {}).get("date")
