"""Matched-baseline competition analysis for synthetic weekly SKU data."""

from datetime import date, timedelta

PROFILE = "competition-v1"
LIMIT = "同一 SKU 的合成周度基线估计。仍可能有未观察到的变化，且结果只对应已测试的花费变化。"


def _totals(cell):
    if cell is None or cell.ledger is None or cell.campaigns is None or cell.net_orders is None:
        return None
    if any(value is None for value in cell.ledger.amounts):
        return None
    if any(row.spend is None or row.spend < 0 for row in cell.campaigns):
        return None
    sales, *costs = cell.ledger.amounts
    non_ad_cost = sum(costs)
    spend = sum(row.spend for row in cell.campaigns)
    return sales, non_ad_cost, spend, cell.net_orders


def estimate(keys, snapshot, interference):
    """Return an estimate only for the explicitly matched synthetic treatment week."""
    control = snapshot.control
    if control is None:
        return None, "no_control_data"
    if not all((control.sku, control.baseline_week, control.treatment_week)):
        return None, "control_scope_missing"
    treatment = (control.sku, control.treatment_week)
    if keys != [treatment]:
        return None, "control_scope_mismatch"
    if interference == "material" or control.interference == "material":
        return None, "material_interference"
    if interference == "unknown" or control.interference != "none_reported":
        return None, "interference_unconfirmed"
    if control.comparable is not True:
        return None, "control_not_comparable"
    if date.fromisoformat(control.treatment_week) - date.fromisoformat(control.baseline_week) != timedelta(days=7):
        return None, "control_period_mismatch"
    baseline = _totals(snapshot.cells.get((control.sku, control.baseline_week)))
    observed = _totals(snapshot.cells.get(treatment))
    if baseline is None or observed is None:
        return None, "control_coverage_incomplete"
    sales, costs, spend, orders = (after - before for after, before in zip(observed, baseline, strict=True))
    if spend <= 0:
        return None, "no_added_ad_spend"
    return {
        "contribution": sales - costs - spend,
        "net_sales_change": sales,
        "non_ad_cost_change": costs,
        "ad_spend_change": spend,
        "orders_change": orders,
    }, None


def diagnose(values, estimate_values, reason, refs, current_spend=None):
    """Turn observed patterns into checks and read-only recommendations."""
    contribution = values[2][0]
    roi = values[1][0]
    h1 = h2 = "pending"
    if estimate_values is not None:
        orders = estimate_values["orders_change"]
        delta = estimate_values["contribution"]
        if orders <= 0 and delta < 0 and roi is not None and roi > 0:
            h1 = "supported_pattern"
        elif orders > 0:
            h1 = "not_supported_in_comparison"
        if orders > 0 and delta < 0 and estimate_values["non_ad_cost_change"] > 0:
            h2 = "supported_pattern"
        elif delta >= 0:
            h2 = "not_supported_in_comparison"

    hypotheses = [
        {"id": "H1", "label": "归因收入与总销量变化不一致", "status": h1, "evidence_refs": refs},
        {"id": "H2", "label": "新增订单贡献未覆盖增量支出", "status": h2, "evidence_refs": refs},
        {"id": "H3", "label": "对照不足或有同期干扰",
         "status": "observed_limitation" if reason else "no_known_interference", "evidence_refs": refs},
    ]
    if estimate_values is not None and h2 == "not_supported_in_comparison":
        hypotheses[1]["status_text"] = (
            f"本次新增贡献已覆盖增量支出（{estimate_values['contribution']:+,}，接近打平）"
        )
    if contribution is None:
        action = ("reconcile", "先补经营账", "核对当前 SKU 的成本、退款和实际广告花费。")
    elif h2 == "supported_pattern":
        delta = estimate_values["contribution"]
        action = ("review_unit_cost", "暂缓追加，核对每单成本",
                  f"订单增加了，但多卖带来的钱扣掉新增成本和这次广告费后仍为负（{delta:+,}）。"
                  "先核对每单进货与费用，再决定要不要做保本试算。")
    elif h1 == "supported_pattern":
        action = ("pause_scaling", "暂缓追加，核对总销量",
                  "报表面板收入不低，但总订单没有比基线周多。先导出该 SKU 逐日全部订单（含自然单），"
                  "和基线周同口径对比，再判断这次花费换来了什么。")
    elif contribution < 0:
        action = ("review_unit_cost", "暂缓追加，先查经营亏损", "核对进货、费用与退款，再重算该商品的经营贡献。")
    else:
        if estimate_values is not None:
            delta = estimate_values["contribution"]
            action = ("plan_limited_test", "先准备一次限额验证",
                      f"这次投放的估计贡献为 {delta:+,}，接近打平：值得用一小笔亏得起的钱验证，而不是直接加预算。"
                      "定好可承受上限，按行动清单跑一次限额验证，用新数据决定是否继续。")
        else:
            action = ("plan_limited_test", "先准备一次限额验证",
                      "账已对齐、经营贡献不为负，但缺增量对照，下一笔钱的回报还无法估计。"
                      "定好可承受上限，按行动清单准备一次限额验证，补齐对照后再判断。")
    code, title, next_step = action
    suggestion = {"code": code, "title": title, "next_step": next_step,
                  "evidence_refs": refs, "execution": "read_only"}
    return hypotheses, suggestion, action_plan(code, estimate_values, current_spend)


def action_plan(code, estimate_values, current_spend):
    """Read-only preparation checklist; amounts come from the engine's own results."""
    if code == "plan_limited_test":
        spend = current_spend
        baseline = [
            f"对照期维持当前投放目标与素材。本次观测花费为 {spend:,} 美元，验证时另记实际消耗。"
            if spend is not None else "对照期保持当前投放设置与目标不变，先补齐实际广告花费记录。",
            "对照期不调价、不报大促、不新增达人内容；验证组只增加试算的那一笔预算。",
        ]
        if estimate_values is not None and estimate_values["orders_change"] > 0:
            per_order = (estimate_values["net_sales_change"] - estimate_values["non_ad_cost_change"]) / estimate_values["orders_change"]
            baseline.append(f"本次账本推算每新增一单广告前约留 {per_order:,.0f}，可作试算锚点（合成推算，非实测）。")
        return {
            "baseline": baseline,
            "records": [
                "逐日记录：实际广告花费（不是预算上限）、全部净订单（含自然单）、退款。",
                "逐日记录：进货成本、平台与达人费用、履约支出。",
                "逐日记录：调价、促销、缺货、达人内容等同期变化。",
            ],
            "rejudge": [
                "对照期结束、账目齐全且期间无重大同期变化时，带数据回来重算保本线与增量贡献。",
                "若扣除追加广告费后的估计增量贡献为负，暂缓再加；样本太少或期间有干扰，补足证据后再判断。",
                "观察天数与最少订单数为演示假设，正式样本量与止损规则【待 PO 确认】。",
            ],
        }
    if code == "pause_scaling":
        return {
            "baseline": ["保持当前投放设置不变，先不加预算，也不停投。"],
            "records": [
                "导出该 SKU 逐日全部订单（含自然单），与基线周同口径对比。",
                "核对基线周与本周的净订单、净收入和退款口径是否一致。",
            ],
            "rejudge": [
                "总订单与对照核对完成、口径一致后重新调查，再评估是否准备限额验证。",
            ],
        }
    if code == "review_unit_cost":
        return {
            "baseline": ["保持当前投放设置不变，先不加预算。"],
            "records": [
                "逐单核对进货成本、平台与达人费用、履约支出和退款。",
                "把核实后的成本填回账本，重算该商品的经营贡献。",
            ],
            "rejudge": [
                "成本核实、经营贡献重算后重新调查；贡献转正且账目齐全，再评估是否准备限额验证。",
            ],
        }
    return {
        "baseline": ["保持当前投放设置不变，先不加预算。"],
        "records": ["补齐缺失的成本、退款或实际广告花费记录，逐项注明来源与周期。"],
        "rejudge": ["缺失字段补齐、同一 SKU 与时间窗对账完成后重新调查。"],
    }
