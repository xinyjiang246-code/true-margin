"""Deterministic local analysis with an explicitly synthetic calculation profile."""

import hashlib
import json
from copy import deepcopy
from decimal import Context, Decimal, ROUND_HALF_EVEN, localcontext
from itertools import product

from . import competition
from .contracts import Cell, InputError, LedgerFields, Request, Snapshot, parse_input

SCHEMA_VERSION = "1"
ENGINE_VERSION = "phase-1.2"
SYNTHETIC_PROFILE = "synthetic-v1"
ZERO = Decimal(0)
METRICS = (
    "platform_attributed_revenue",
    "platform_roas",
    "actual_operating_contribution",
    "estimated_incremental_contribution",
)


def _canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _groups(request: Request, snapshot: Snapshot):
    if request.granularity == "store":
        yield {}, list(product(snapshot.store_skus or (), request.weeks))
    elif request.granularity == "sku":
        for sku in request.skus:
            yield {"sku": sku}, [(sku, week) for week in request.weeks]
    else:
        for sku, week in product(request.skus, request.weeks):
            yield {"sku": sku, "week": week}, [(sku, week)]


def _sum_complete(values):
    values = list(values)
    if any(value is None for value in values):
        return None
    return sum(values, ZERO)


def _add_evidence(evidence, *, kind, status, source, key, reason=None, missing_fields=()):
    evidence_id = f"e{len(evidence) + 1}"
    evidence.append({
        "id": evidence_id, "kind": kind, "status": status, "source": source,
        "key": key, "reason": reason, "missing_fields": list(missing_fields),
    })
    return evidence_id


def _collect(keys, snapshot, evidence):
    ledgers, campaigns, ledger_refs, ad_refs = [], [], [], []
    covered_ledger = covered_ads = 0
    for sku, week in keys:
        cell = snapshot.cells.get((sku, week), Cell(None, None))
        key = {"sku": sku, "week": week}
        if cell.ledger is None:
            ledger_refs.append(_add_evidence(
                evidence, kind="ledger", status="insufficient", source=snapshot.coverage_source,
                key=key, reason="ledger_missing",
            ))
        else:
            covered_ledger += 1
            missing = [
                field for field, value in zip(LedgerFields, cell.ledger.amounts, strict=True)
                if value is None
            ]
            ledger_refs.append(_add_evidence(
                evidence, kind="ledger", status="incomplete" if missing else "observed",
                source=cell.ledger.source, key=key, missing_fields=missing,
            ))
        ledgers.append(cell.ledger)
        campaigns.append(cell.campaigns)
        covered_ads += cell.campaigns is not None
        ad_refs.append(_add_evidence(
            evidence, kind="campaign_coverage",
            status="observed" if cell.campaigns is not None else "insufficient",
            source=snapshot.coverage_source, key=key,
            reason="campaigns_missing" if cell.campaigns is None else None,
        ))
        for campaign in cell.campaigns or ():
            missing = [field for field in ("spend", "attributed_revenue") if getattr(campaign, field) is None]
            ad_refs.append(_add_evidence(
                evidence, kind="campaign", status="incomplete" if missing else "observed",
                source=campaign.source, key={**key, "campaign_id": campaign.campaign_id},
                missing_fields=missing,
            ))
    return ledgers, campaigns, ledger_refs, ad_refs, {
        "expected_cells": len(keys) or None,
        "ledger_cells_present": covered_ledger,
        "campaign_cells_present": covered_ads,
    }


def _calculate(ledgers, campaign_groups, additive_attribution):
    """Only used to verify arithmetic against synthetic fixtures."""
    campaign_rows = [row for group in campaign_groups if group is not None for row in group]
    ads_complete = all(group is not None for group in campaign_groups)
    spend = _sum_complete(row.spend for row in campaign_rows) if ads_complete else None
    revenue = _sum_complete(row.attributed_revenue for row in campaign_rows) if ads_complete else None
    bases = {row.attribution_basis for row in campaign_rows}
    incompatible = len(bases) > 1 or (len(campaign_rows) > 1 and not additive_attribution)
    ledger_value = _sum_complete(
        None if ledger is None or any(value is None for value in ledger.amounts)
        else ledger.amounts[0] - sum(ledger.amounts[1:], ZERO)
        for ledger in ledgers
    )

    revenue_reason = None
    if incompatible:
        revenue, revenue_reason = None, "incompatible_attribution"
    elif revenue is None:
        revenue_reason = "attributed_revenue_missing"

    roas, roas_reason = None, revenue_reason
    if roas_reason is None:
        if spend is None:
            roas_reason = "ad_spend_missing"
        elif spend == ZERO:
            roas_reason = "zero_denominator"
        else:
            roas = (revenue / spend).quantize(Decimal("0.000001"))

    contribution, contribution_reason = None, None
    if ledger_value is None or spend is None:
        contribution_reason = "ledger_amount_missing" if ledger_value is None else "ad_spend_missing"
    else:
        contribution = ledger_value - spend
    return ((revenue, revenue_reason), (roas, roas_reason), (contribution, contribution_reason))


def _group_result(labels, keys, snapshot, evidence, profile, interference):
    ledgers, campaigns, ledger_refs, ad_refs, coverage = _collect(keys, snapshot, evidence)
    scope_refs = []
    if not labels:
        scope_refs.append(_add_evidence(
            evidence, kind="store_scope", status="observed" if keys else "insufficient",
            source=snapshot.coverage_source, key={"store_id": snapshot.store_id},
            reason=None if keys else "store_scope_unknown",
        ))
    if not keys or profile is None:
        reason = "store_scope_unknown" if not keys else "definition_unconfirmed"
        values = ((None, reason),) * 3
    else:
        with localcontext(Context(prec=64, rounding=ROUND_HALF_EVEN)):
            values = _calculate(ledgers, campaigns, snapshot.additive_attribution)
        if profile == competition.PROFILE and any(
            row.attribution_basis != "product-gmv-max-standard"
            for campaign_group in campaigns if campaign_group is not None for row in campaign_group
        ):
            values = ((None, "incompatible_attribution"), (None, "incompatible_attribution"), values[2])

    estimate_values = None
    control = snapshot.control
    control_reason = "control_design_unconfirmed" if control else "no_control_data"
    comparison_refs = []
    if profile == competition.PROFILE:
        with localcontext(Context(prec=64, rounding=ROUND_HALF_EVEN)):
            estimate_values, control_reason = competition.estimate(keys, snapshot, interference)
        if control and control.sku and control.baseline_week and keys == [(control.sku, control.treatment_week)]:
            _, _, base_ledger, base_ads, _ = _collect([(control.sku, control.baseline_week)], snapshot, evidence)
            comparison_refs = ledger_refs + ad_refs + base_ledger + base_ads
    comparison_key = dict(labels)
    if control and control.baseline_week:
        comparison_key["baseline_week"] = control.baseline_week
    control_ref = _add_evidence(
        evidence, kind="control", status="comparison_available" if estimate_values else "insufficient",
        source=control.source if control else None, key=comparison_key, reason=control_reason,
    ) if profile == competition.PROFILE else evidence[0]["id"]
    if profile == competition.PROFILE:
        evidence[-1]["comparison"] = {
            "baseline_week": control.baseline_week if control else None,
            "treatment_week": control.treatment_week if control else None,
            "reported_interference": interference,
            "reported_net_orders": [
                snapshot.cells[key].net_orders if key in snapshot.cells else None
                for key in [(control.sku, control.baseline_week), (control.sku, control.treatment_week)]
            ] if control else None,
            "limitations": competition.LIMIT,
        }
    comparison_refs.append(control_ref)
    estimate_value = estimate_values["contribution"] if estimate_values else None
    all_values = (*values, (estimate_value, control_reason))
    refs = (ad_refs, ad_refs, ledger_refs + ad_refs, comparison_refs)
    metrics = {}
    for metric, (value, reason), metric_refs in zip(METRICS, all_values, refs, strict=True):
        metrics[metric] = {
            "value": format(value, "f") if value is not None else None,
            "unit": "ratio" if metric == "platform_roas" else snapshot.currency,
            "reason": reason,
            "evidence_refs": scope_refs + metric_refs if metric != METRICS[-1] else metric_refs,
        }

    diagnostic_refs = list(dict.fromkeys(scope_refs + ledger_refs + ad_refs + comparison_refs))
    diagnosis = {
        "status": "comparison_estimate" if estimate_values is not None else (
            "descriptive" if any(value is not None for value, _ in values) else "undetermined"
        ),
        "evidence_refs": diagnostic_refs,
        "incrementality": {"status": "estimated" if estimate_values else "undetermined", "reason": control_reason},
    }
    action_plan = None
    if profile == competition.PROFILE:
        with localcontext(Context(prec=64, rounding=ROUND_HALF_EVEN)):
            current_spend = _sum_complete(
                row.spend for group in campaigns if group is not None for row in group
            ) if all(group is not None for group in campaigns) else None
            hypotheses, suggestion, action_plan = competition.diagnose(
                values, estimate_values, control_reason, diagnostic_refs, current_spend)
        diagnosis["hypotheses"] = hypotheses
        diagnosis["incrementality"]["comparison"] = {
            key: format(value, "f") if isinstance(value, Decimal) else str(value)
            for key, value in estimate_values.items()
        } if estimate_values is not None else None
    else:
        suggestion = None
    return {
        "group": labels, "coverage": coverage, "metrics": metrics,
        "diagnosis": diagnosis,
        "suggestion": suggestion,
        "action_plan": action_plan,
    }


def cell_summaries(snapshot):
    """Deterministic per-week raw totals for display; missing amounts stay null."""
    summaries = []
    for (sku, week), cell in sorted(snapshot.cells.items()):
        ledger = cell.ledger
        amounts = ledger.amounts if ledger is not None else (None,) * len(LedgerFields)
        complete = ledger is not None and all(value is not None for value in amounts)
        non_ad = sum(amounts[1:], ZERO) if complete else None
        rows = cell.campaigns
        spend = _sum_complete(row.spend for row in rows) if rows is not None else None
        revenue = _sum_complete(row.attributed_revenue for row in rows) if rows is not None else None
        summaries.append({
            "sku": sku, "week": week, "net_orders": cell.net_orders,
            "net_sales": format(amounts[0], "f") if amounts[0] is not None else None,
            "product_cost": format(amounts[1], "f") if amounts[1] is not None else None,
            "fees": format(amounts[2], "f") if amounts[2] is not None else None,
            "logistics": format(amounts[3], "f") if amounts[3] is not None else None,
            "non_ad_cost": format(non_ad, "f") if non_ad is not None else None,
            "ad_spend": format(spend, "f") if spend is not None else None,
            "attributed_revenue": format(revenue, "f") if revenue is not None else None,
        })
    return summaries


def analyze(payload, *, synthetic_preview=False, competition_preview=False, interference=None, simulate_failure=False):
    """Return a serializable analysis. Invalid input raises InputError."""
    request, snapshot = parse_input(payload)
    if (synthetic_preview or competition_preview) and snapshot.kind != "synthetic":
        raise InputError("synthetic preview requires a synthetic snapshot")
    if (interference is not None or simulate_failure) and not competition_preview:
        raise InputError("clarification and simulation require competition preview")
    if interference not in (None, "none_reported", "material", "unknown"):
        raise InputError("invalid clarification interference")
    profile = competition.PROFILE if competition_preview else SYNTHETIC_PROFILE if synthetic_preview else None
    snapshot_ref = "sha256:" + hashlib.sha256(_canonical(payload["snapshot"]).encode()).hexdigest()
    evidence = []
    # Keep the legacy single reference at the start of the result for older callers.
    if not competition_preview:
        control = snapshot.control
        _add_evidence(
            evidence, kind="control", status="insufficient", source=control.source if control else None,
            key={"store_id": snapshot.store_id, "weeks": list(request.weeks)},
            reason="control_design_unconfirmed" if control else "no_control_data",
        )
    scope = {
        "store_id": request.store_id, "granularity": request.granularity,
        "weeks": list(request.weeks),
        "skus": snapshot.store_skus if request.granularity == "store" else request.skus,
        "currency": snapshot.currency, "timezone": snapshot.timezone,
    }
    if scope["skus"] is not None:
        scope["skus"] = list(scope["skus"])
    groups = [
        _group_result(labels, keys, snapshot, evidence, profile, interference)
        for labels, keys in _groups(request, snapshot)
    ] if not simulate_failure else []
    parameters = {**scope, "synthetic_preview": synthetic_preview}
    if competition_preview:
        parameters.update({
            "competition_preview": True,
            "interference": interference,
            "simulate_failure": simulate_failure,
            "snapshot_inputs": deepcopy({
                "cells": payload["snapshot"]["cells"], "control": payload["snapshot"].get("control"),
            }),
        })
    return {
        "schema_version": SCHEMA_VERSION,
        "tool": {
            "name": "analyze", "status": "failed" if simulate_failure else "succeeded",
            "parameters": parameters,
            "result_ref": None if simulate_failure else "#/groups",
            "error": {"code": "simulated_tool_failure", "message": "模拟数据工具读取失败"} if simulate_failure else None,
        },
        "scope": scope,
        "cell_summaries": cell_summaries(snapshot),
        "groups": groups,
        "evidence": evidence,
        "suggestions": [
            {"group": group["group"], **group["suggestion"]} for group in groups if group["suggestion"]
        ],
        "reproducibility": {
            "engine_version": ENGINE_VERSION, "formula_version": profile, "snapshot_ref": snapshot_ref,
            "source_kind": snapshot.kind, "mode": "competition_preview" if competition_preview else "synthetic_preview" if profile else "definitions_pending",
        },
    }
