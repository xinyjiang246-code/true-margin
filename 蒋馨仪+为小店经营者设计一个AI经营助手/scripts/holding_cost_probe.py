"""压仓持有成本对照：只出数，不改默认口径。

默认口径（holding = 0）下「这场直播做不做」只算单场利润，420 件压仓货压在仓库里
的仓储费、资金占用、滞销折价一分不计，于是任何"多卖一点"的收益都被低估。
这个脚本把持有成本按「每件每月多少钱 × 按几个月折」折成每件价值，扫几档看门槛掉到哪，
供决定是否写进正式口径包时引用。默认参数不动：`--apply` 不加，就只是打印。

用法：
    python3 -B -m scripts.holding_cost_probe                # 打印对照表
    python3 -B -m scripts.holding_cost_probe --markdown     # 输出 markdown 表
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.activity_threshold import evaluate, scenario  # noqa: E402

RATES = (0.0, 0.3, 0.6, 0.9)          # 美元 / 件 · 月
MONTHS = 3                            # 默认按一个季度清完


def load_store():
    return json.loads((ROOT / "data" / "simulated-store.json").read_text(encoding="utf-8"))


def run(store, *, rate, months=MONTHS, **controls):
    base = scenario(store, dict(controls))
    params = dict(base, holding_cost_per_unit_month=rate, holding_months=months)
    result = evaluate(params)
    return result, params


def verdict(result):
    return {"go": "可以做", "caution": "要改条件", "no_go": "先别做"}.get(
        result.get("recommendation"), result.get("recommendation") or "-")


def row(rate, months, result):
    return {
        "rate": rate,
        "months": months,
        "per_unit": result.get("holding_value_per_unit"),
        "break_even": result.get("break_even_total"),
        "threshold": result.get("threshold_per_hour"),
        "capacity": result.get("capacity"),
        "estimate": result.get("planned_orders"),
        "blockers": result.get("blockers") or [],
        "verdict": verdict(result),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--markdown", action="store_true")
    ap.add_argument("--months", type=float, default=MONTHS)
    args = ap.parse_args()
    store = load_store()

    scenes = [
        ("默认：1 人 / 让 3 点 / 3 小时", {"minutes_after": 180, "discount_after": 0.18, "packers": 1}),
        ("只收回折扣（让 15%）", {"minutes_after": 180, "discount_after": 0.15, "packers": 1}),
        ("加人到 3 个", {"minutes_after": 180, "discount_after": 0.18, "packers": 3}),
        ("收回折扣 + 3 人", {"minutes_after": 180, "discount_after": 0.15, "packers": 3}),
    ]

    out = []
    for label, controls in scenes:
        rows = []
        for rate in RATES:
            result, _ = run(store, rate=rate, months=args.months, **controls)
            rows.append(row(rate, args.months, result))
        out.append((label, rows))

    if args.markdown:
        print(f"| 场景 | 每件持有价值 | 保本单量 | 门槛 单/时 | 产能 | 卡点 | 结论 |")
        print("| --- | --- | --- | --- | --- | --- | --- |")
        for label, rows in out:
            for r in rows:
                tag = "（默认口径）" if r["rate"] == 0 else ""
                print(f"| {label}{tag} | +{r['per_unit']:.2f} 美元 | {r['break_even']} | "
                      f"{r['threshold']} | {r['capacity']} | {'、'.join(r['blockers']) or '—'} | {r['verdict']} |")
        return

    for label, rows in out:
        print(f"\n{label}")
        print(f"  {'$/件·月':>8} {'每件价值':>9} {'保本单':>7} {'门槛/时':>8} {'产能':>6}  卡点 / 结论")
        for r in rows:
            print(f"  {r['rate']:>8.1f} {r['per_unit']:>9.2f} {r['break_even']:>7} "
                  f"{r['threshold']:>8} {r['capacity']:>6}  "
                  f"{'、'.join(r['blockers']) or '—'} / {r['verdict']}")


if __name__ == "__main__":
    main()
