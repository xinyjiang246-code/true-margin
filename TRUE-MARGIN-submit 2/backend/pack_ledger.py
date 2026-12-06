"""打包分钟账本：售前产能与售后积压共用同一本账。

一场直播能接多少单，不看直播多久，看取件前还剩多少可打包的「人·分钟」。
积压订单先占掉这部分分钟，剩下的才是这场能接的量。页面、执行单和
计划里所有「最多能接」都从这本账出，避免各页各算一套。
"""


def build(params, result):
    per_hour = float(params.get("pack_per_hour") or 12)
    minutes_per_order = 60.0 / per_hour if per_hour else 0.0
    packers = int(params.get("packers") or 1)
    window = float(result.get("capacity_window_minutes") or params.get("minutes_after") or 0)
    backlog = int(result.get("backlog_orders") or 0)
    stated = result.get("capacity_raw") if params.get("pack_capacity") else None
    gross_orders = float(result.get("capacity_raw") or 0)
    demand = float(result.get("demand_estimate") or 0)

    gross_minutes = gross_orders * minutes_per_order
    backlog_minutes = backlog * minutes_per_order
    free_minutes = max(0.0, gross_minutes - backlog_minutes)
    free_orders = max(0.0, gross_orders - backlog)
    demand_minutes = demand * minutes_per_order
    gap_orders = max(0.0, demand - free_orders)
    gap_minutes = max(0.0, demand_minutes - free_minutes)

    return {
        "basis": "stated" if stated else "rate",
        "packers": packers,
        "per_hour": per_hour,
        "minutes_per_order": round(minutes_per_order, 1),
        "window_minutes": round(window),
        "gross_orders": round(gross_orders),
        "gross_minutes": round(gross_minutes),
        "backlog_orders": backlog,
        "backlog_minutes": round(backlog_minutes),
        "free_orders": round(free_orders),
        "free_minutes": round(free_minutes),
        "demand_orders": round(demand),
        "demand_minutes": round(demand_minutes),
        "gap_orders": round(gap_orders),
        "gap_minutes": round(gap_minutes),
    }
