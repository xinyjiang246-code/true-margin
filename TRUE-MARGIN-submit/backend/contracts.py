"""Draft input boundary for aligned TRUE MARGIN analysis data."""

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


Granularity = Literal["store", "sku", "sku_week"]
LedgerFields = ("net_sales", "product_cost", "fees", "logistics")
AmountPattern = re.compile(r"-?[0-9]{1,18}(?:\.[0-9]{1,6})?")


class InputError(ValueError):
    """Input could not be validated."""


@dataclass(frozen=True)
class Request:
    store_id: str
    granularity: Granularity
    weeks: tuple[str, ...]
    skus: tuple[str, ...]


@dataclass(frozen=True)
class Campaign:
    campaign_id: str
    source: str
    spend: Decimal | None
    attributed_revenue: Decimal | None
    attribution_basis: str


@dataclass(frozen=True)
class Ledger:
    source: str
    amounts: tuple[Decimal | None, ...]


@dataclass(frozen=True)
class Cell:
    ledger: Ledger | None
    campaigns: tuple[Campaign, ...] | None
    net_orders: int | None = None


@dataclass(frozen=True)
class Control:
    source: str
    sku: str | None
    baseline_week: str | None
    treatment_week: str | None
    comparable: bool | None
    interference: str | None


@dataclass(frozen=True)
class Snapshot:
    store_id: str
    currency: str
    timezone: str
    kind: str
    coverage_source: str
    store_skus: tuple[str, ...] | None
    additive_attribution: bool
    cells: dict[tuple[str, str], Cell]
    control: Control | None

    @property
    def control_supplied(self):
        return self.control is not None


def _object(value, name, required, optional=()):
    if not isinstance(value, dict):
        raise InputError(f"{name} must be an object")
    keys = value.keys()
    missing = set(required) - keys
    unknown = keys - set(required) - set(optional)
    if missing or unknown:
        raise InputError(f"{name}: missing={sorted(missing)}, unknown={sorted(unknown)}")
    return value


def _text(value, name):
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        raise InputError(f"{name} must be a nonempty string without outer whitespace")
    return value


def _week(value):
    label = _text(value, "week")
    try:
        parsed = date.fromisoformat(label)
    except ValueError as error:
        raise InputError("week must be a YYYY-MM-DD label") from error
    if parsed.isoformat() != label:
        raise InputError("week must be a YYYY-MM-DD label")
    return label


def _array(value, name):
    if not isinstance(value, list):
        raise InputError(f"{name} must be an array")
    return value


def _unique_labels(value, name, parse):
    labels = [parse(item) for item in _array(value, name)]
    if not labels or len(set(labels)) != len(labels):
        raise InputError(f"{name} must be nonempty and contain unique labels")
    return tuple(sorted(labels))


def _amount(value, name):
    if value is None:
        return None
    if not isinstance(value, str) or not AmountPattern.fullmatch(value):
        raise InputError(f"{name} must be null or a decimal string (18 integer, 6 fractional digits max)")
    return Decimal(value)


def _campaigns(value):
    if value is None:
        return None
    campaigns = {}
    for entry in _array(value, "campaigns"):
        row = _object(entry, "campaign", ("campaign_id", "source", "spend",
                                        "attributed_revenue", "attribution_basis"))
        campaign_id = _text(row["campaign_id"], "campaign_id")
        if campaign_id in campaigns:
            raise InputError(f"duplicate campaign_id in SKU × Week: {campaign_id}")
        campaigns[campaign_id] = Campaign(
            campaign_id, _text(row["source"], "campaign.source"),
            _amount(row["spend"], "spend"),
            _amount(row["attributed_revenue"], "attributed_revenue"),
            _text(row["attribution_basis"], "attribution_basis"),
        )
    return tuple(campaigns[key] for key in sorted(campaigns))


def _ledger(value):
    if value is None:
        return None
    row = _object(value, "ledger", ("source",), LedgerFields)
    return Ledger(_text(row["source"], "ledger.source"),
                  tuple(_amount(row.get(field), field) for field in LedgerFields))


def parse_input(payload) -> tuple[Request, Snapshot]:
    envelope = _object(payload, "input", ("request", "snapshot"), ("provenance",))
    raw_request = _object(envelope["request"], "request",
                          ("store_id", "granularity", "weeks"), ("skus",))
    raw = _object(envelope["snapshot"], "snapshot",
                  ("store_id", "currency", "timezone", "kind", "coverage_source",
                   "store_skus", "additive_attribution", "cells"), ("control",))

    granularity = raw_request["granularity"]
    if granularity not in ("store", "sku", "sku_week"):
        raise InputError("granularity must be store, sku, or sku_week")
    weeks = _unique_labels(raw_request["weeks"], "weeks", _week)
    if granularity == "store" and "skus" in raw_request:
        raise InputError("store granularity uses the full store SKU scope")
    skus = () if granularity == "store" else _unique_labels(
        raw_request.get("skus"), "skus", lambda item: _text(item, "sku")
    )
    store_id = _text(raw["store_id"], "snapshot.store_id")
    if raw_request["store_id"] != store_id:
        raise InputError("request.store_id must match snapshot.store_id")
    currency = _text(raw["currency"], "currency")
    if not re.fullmatch(r"[A-Z]{3}", currency):
        raise InputError("currency must be a three-letter uppercase code")
    timezone = _text(raw["timezone"], "timezone")
    try:
        ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError) as error:
        raise InputError("timezone must be an available IANA time zone") from error
    if raw["kind"] not in ("synthetic", "business"):
        raise InputError("snapshot.kind must be synthetic or business")
    if type(raw["additive_attribution"]) is not bool:
        raise InputError("additive_attribution must be a boolean")
    store_skus = raw["store_skus"]
    if store_skus is not None:
        store_skus = _unique_labels(store_skus, "store_skus", lambda item: _text(item, "sku"))

    cells = {}
    for entry in _array(raw["cells"], "cells"):
        row = _object(entry, "cell", ("sku", "week"), ("ledger", "campaigns", "net_orders"))
        key = (_text(row["sku"], "sku"), _week(row["week"]))
        if key in cells:
            raise InputError(f"duplicate SKU × Week: {key}")
        if store_skus is not None and key[0] not in store_skus:
            raise InputError(f"cell SKU is absent from the declared store scope: {key[0]}")
        orders = row.get("net_orders")
        if orders is not None and (type(orders) is not int or orders < 0):
            raise InputError("net_orders must be a nonnegative integer or null")
        cells[key] = Cell(_ledger(row.get("ledger")), _campaigns(row.get("campaigns")), orders)

    control = raw.get("control")
    if control is not None:
        _object(control, "control", ("source",),
                ("sku", "baseline_week", "treatment_week", "comparable", "interference"))
        comparable = control.get("comparable")
        interference = control.get("interference")
        if comparable is not None and type(comparable) is not bool:
            raise InputError("control.comparable must be a boolean")
        if interference not in (None, "none_reported", "material", "unknown"):
            raise InputError("invalid control.interference")
        control = Control(
            _text(control["source"], "control.source"),
            _text(control["sku"], "control.sku") if "sku" in control else None,
            _week(control["baseline_week"]) if "baseline_week" in control else None,
            _week(control["treatment_week"]) if "treatment_week" in control else None,
            comparable, interference,
        )
    return Request(store_id, granularity, weeks, skus), Snapshot(
        store_id, currency, timezone, raw["kind"], _text(raw["coverage_source"], "coverage_source"),
        store_skus, raw["additive_attribution"], cells, control,
    )
