"""生成「一隅收纳」模拟店的经营记录。

口径来源见 research/2026-activity-parameters.md：
- 客单价、日单量、折扣深度按美区家居类目公开区间设定，属合成参数；
- 退货率用「按单」口径，不把 NRF 的线上退货金额占比（19.3%）当逐单概率；
- 晚到率参考平台履约门槛的量级，不是平台公布的门店实测值。

固定随机种子，任何人重跑得到同一份数据。输出 data/simulated-store.json。
"""
import json
import random
from datetime import date, datetime, timedelta
from pathlib import Path

SEED = 20261205
START = date(2026, 6, 18)
END = date(2026, 12, 5)
OUT = Path(__file__).resolve().parent.parent / "data" / "simulated-store.json"

SKUS = [
    {"sku_id": "HM-01", "name": "折叠收纳盒·小号", "price": 24.0, "cost": 8.6,
     "weight": 0.38, "cbm": 0.012, "mix": 0.30},
    {"sku_id": "HM-02", "name": "折叠收纳盒·大号", "price": 38.0, "cost": 14.2,
     "weight": 0.52, "cbm": 0.028, "mix": 0.34},
    {"sku_id": "HM-03", "name": "抽屉分隔板", "price": 18.0, "cost": 5.9,
     "weight": 0.22, "cbm": 0.004, "mix": 0.24},
    {"sku_id": "HM-04", "name": "理线夹", "price": 12.0, "cost": 3.2,
     "weight": 0.08, "cbm": 0.001, "mix": 0.12},
]
DAILY_BASE = 6.0          # 3–15 单/日区间
FREIGHT = 4.99
FREE_OVER = 35.0
RETURN_RATE = 0.09        # 按单口径的合成假设，家居收纳通常低于服饰
LATE_BASE = 0.035
LATE_PEAK = 0.062
MISSING_DELIVERY = 0.015

# 季节强度：起点 6/18 只是半年观察窗口，不宣称美区有 618 大促；
# 6/18–6/24 设为店铺自办「夏季整理周」。
def season(day):
    if day.month == 6 and day.day <= 24:
        return 1.25
    if day.month in (6, 7, 8):
        return 0.85
    if day.month == 9:
        return 0.95
    if day.month == 10:
        return 1.05
    if day.month == 11 and day.day <= 10:
        return 1.15
    if day.month == 11:
        return 1.90
    return 1.35


WEEKDAY = {0: 0.95, 1: 0.95, 2: 1.00, 3: 1.05, 4: 1.10, 5: 1.15, 6: 1.10}
LIVE_DAY = date(2026, 11, 22)
HOURS = [7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23]
HOUR_W = [2, 3, 4, 4, 4, 4, 4, 4, 4, 4, 5, 6, 8, 11, 13, 12, 7]


def poisson(rng, lam):
    import math
    limit, k, p = math.exp(-lam), 0, 1.0
    while True:
        p *= rng.random()
        if p <= limit:
            return k
        k += 1


def pick_sku(rng):
    roll, acc = rng.random(), 0.0
    for sku in SKUS:
        acc += sku["mix"]
        if roll <= acc:
            return sku
    return SKUS[-1]


def build():
    rng = random.Random(SEED)
    orders, day = [], START
    serial = 0
    while day <= END:
        lam = DAILY_BASE * season(day) * WEEKDAY[day.weekday()]
        count = poisson(rng, lam)
        if day == LIVE_DAY:
            count += 38
        for _ in range(count):
            serial += 1
            hour = rng.choices(HOURS, weights=HOUR_W)[0]
            purchased = datetime(day.year, day.month, day.day, hour, rng.randrange(60), rng.randrange(60))
            lines, total = [], 0.0
            for idx in range(rng.choices([1, 2, 3], weights=[70, 22, 8])[0]):
                sku = pick_sku(rng)
                qty = 1 if rng.random() < 0.88 else 2
                amount = round(sku["price"] * qty, 2)
                total += amount
                lines.append({
                    "line_item_id": str(len(lines) + 1),
                    "sku_id": sku["sku_id"],
                    "quantity": qty,
                    "item_price_usd": f"{amount:.2f}",
                    "freight_value_usd": "0.00",
                })
            freight = 0.0 if total >= FREE_OVER else FREIGHT
            share = round(freight / len(lines), 2) if lines else 0.0
            for line in lines:
                line["freight_value_usd"] = f"{share:.2f}"
            approved = purchased + timedelta(minutes=rng.randint(5, 40))
            handoff = approved + timedelta(days=rng.randint(1, 3), hours=rng.randint(2, 9))
            # 承诺送达按「处理 1–3 天 + 承运 2–5 天 + 缓冲」给，正常路径必然准点
            promised = purchased + timedelta(days=rng.randint(7, 11))
            late_p = LATE_PEAK if day.month in (11, 12) else LATE_BASE
            late = rng.random() < late_p
            if late:
                delivered = promised + timedelta(days=rng.randint(1, 25), hours=rng.randint(0, 20))
            else:
                delivered = handoff + timedelta(days=rng.randint(1, 4), hours=rng.randint(0, 20))
                delivered = min(delivered, promised - timedelta(hours=rng.randint(1, 30)))
            missing = rng.random() < MISSING_DELIVERY
            returned = rng.random() < RETURN_RATE
            order = {
                "order_id": f"SIM{serial:06d}",
                "purchased_at": purchased.strftime("%Y-%m-%d %H:%M:%S"),
                "approved_at": approved.strftime("%Y-%m-%d %H:%M:%S"),
                "carrier_handoff_at": handoff.strftime("%Y-%m-%d %H:%M:%S"),
                "delivered_at": None if missing else delivered.strftime("%Y-%m-%d %H:%M:%S"),
                "estimated_delivery_at": promised.strftime("%Y-%m-%d %H:%M:%S"),
                "historical_status": "returned" if returned else "delivered",
                "late_days": max(0, (delivered.date() - promised.date()).days) if (late and not missing) else 0,
                "items": lines,
                "payment_usd": f"{total + freight:.2f}",
                "payment_entries": 1,
            }
            if rng.random() < 0.62 and not missing:
                score = 5
                if late:
                    score = rng.choices([1, 2, 3, 4, 5], weights=[35, 25, 20, 15, 5])[0]
                elif returned:
                    score = rng.choices([1, 2, 3, 4, 5], weights=[20, 25, 25, 20, 10])[0]
                else:
                    score = rng.choices([1, 2, 3, 4, 5], weights=[3, 4, 8, 30, 55])[0]
                order["reviews"] = [{
                    "review_id": f"RV{serial:06d}",
                    "score": score,
                    "answered_at": (delivered + timedelta(days=rng.randint(1, 12))).strftime("%Y-%m-%d %H:%M:%S"),
                    "has_text": rng.random() < 0.35,
                }]
            else:
                order["reviews"] = []
            orders.append(order)
        day += timedelta(days=1)
    return orders


def store(orders):
    return {
        "name": "一隅收纳 · 模拟店",
        "country": "US",
        "currency": "USD",
        "source_url": "synthetic://yiyu-storage",
        "source_license": "合成数据，仅用于演示，不代表任何真实店铺",
        "seller_id": "SIM-SHOP-001",
        "date_start": START.isoformat(),
        "date_end": END.isoformat(),
        "history_start": orders[0]["purchased_at"][:10],
        "history_end": orders[-1]["purchased_at"][:10],
        "products": [{"sku_id": s["sku_id"], "source_product_id": s["sku_id"],
                      "category": "家居收纳", "name": s["name"],
                      "list_price_usd": s["price"], "unit_cost_usd": s["cost"]} for s in SKUS],
        "orders": orders,
        "inventory": [
            {"sku_id": s["sku_id"], "on_hand": 420 if s["sku_id"] == "HM-02" else 210,
             "in_transit": 0, "restock_days": 12}
            for s in SKUS
        ],
        "live_sessions": [
            {"session_id": "LIVE-2026-11-22", "starts_at": "2026-11-22 20:00:00", "minutes": 120,
             "status": "finished", "views": 12800, "orders": 63, "returns": 5,
             "gmv_usd": 2214.00, "discount": 0.15, "ad_spend_usd": 180.00},
            {"session_id": "LIVE-2026-12-12", "starts_at": "2026-12-12 20:00:00", "minutes": 180,
             "status": "planned", "views": None, "orders": None, "returns": None,
             "gmv_usd": None, "discount": 0.18, "ad_spend_usd": 240.00},
        ],
        "activity_calendar": [
            {"activity_id": "SUMMER-2026", "name": "夏季整理周（店铺自办）",
             "starts_on": "2026-06-18", "ends_on": "2026-06-24", "status": "finished"},
            {"activity_id": "BFCM-2026", "name": "平台黑五网一", "starts_on": "2026-11-11",
             "ends_on": "2026-11-30", "status": "finished",
             "source": "TikTok Shop 官方公告 2026-10-20"},
            {"activity_id": "YEAREND-LIVE", "name": "年末自播（店铺自办）",
             "starts_on": "2026-12-12", "ends_on": "2026-12-12", "status": "planned"},
        ],
    }


def audit(data):
    orders = data["orders"]
    paid = [float(o["payment_usd"]) for o in orders]
    late = [o for o in orders if o["late_days"] > 0]
    missing = [o for o in orders if not o["delivered_at"]]
    returned = [o for o in orders if o["historical_status"] == "returned"]
    by_day = {}
    for o in orders:
        by_day[o["purchased_at"][:10]] = by_day.get(o["purchased_at"][:10], 0) + 1
    return {
        "orders": len(orders),
        "aov": round(sum(paid) / len(paid), 2),
        "aov_min": min(paid), "aov_max": max(paid),
        "late": len(late), "late_rate": round(len(late) / len(orders), 4),
        "late_days_max": max((o["late_days"] for o in late), default=0),
        "missing_delivery": len(missing),
        "return_rate": round(len(returned) / len(orders), 4),
        "max_orders_in_a_day": max(by_day.values()),
        "busiest_day": max(by_day, key=by_day.get),
        "over_200_share": round(sum(p > 200 for p in paid) / len(paid), 4),
    }


def main():
    data = store(build())
    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=1))
    report = audit(data)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print("written", OUT, OUT.stat().st_size, "bytes")


if __name__ == "__main__":
    main()
