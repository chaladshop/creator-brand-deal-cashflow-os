"""Data models and strict CSV/JSON ledger loaders for brandcash (stdlib-only)."""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from typing import Any

CENT = Decimal("0.01")
VALID_LATE_FEE_MODES = frozenset({"flat", "simple_monthly", "compound_monthly", "daily_simple"})
VALID_PAYMENT_STATES = frozenset({"paid", "invoiced", "scheduled", "draft"})


def q2(value: Decimal) -> Decimal:
    """Round a Decimal to 2 decimal places using standard half-up accounting rounding."""
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def parse_decimal(raw: Any, field_name: str, default: Decimal | None = None) -> Decimal:
    if raw is None or (isinstance(raw, str) and raw.strip() == ""):
        if default is not None:
            return default
        raise ValueError(f"Missing required decimal field '{field_name}'")
    cleaned = str(raw).strip().replace("$", "").replace(",", "")
    try:
        return Decimal(cleaned)
    except InvalidOperation as exc:
        raise ValueError(f"Invalid decimal for '{field_name}': {raw!r}") from exc


def parse_optional_date(raw: Any, field_name: str) -> date | None:
    if raw is None:
        return None
    text = str(raw).strip()
    if not text or text.lower() in {"none", "null", "n/a", "perpetual", "-"}:
        return None
    try:
        return date.fromisoformat(text[:10])
    except ValueError as exc:
        raise ValueError(f"Invalid ISO date for '{field_name}': {raw!r} (expected YYYY-MM-DD)") from exc


def parse_int(raw: Any, field_name: str, default: int = 0) -> int:
    if raw is None or (isinstance(raw, str) and raw.strip() == ""):
        return default
    try:
        return int(str(raw).strip())
    except ValueError as exc:
        raise ValueError(f"Invalid integer for '{field_name}': {raw!r}") from exc


@dataclass(frozen=True)
class Deal:
    deal_id: str
    brand: str
    channel: str
    deliverable: str
    gross_usd: Decimal
    agency_fee_pct: Decimal = Decimal("0.00")
    invoice_date: date | None = None
    due_date: date | None = None
    paid_date: date | None = None
    payment_status: str = "invoiced"
    late_fee_mode: str = "compound_monthly"
    late_fee_rate: Decimal = Decimal("0.05")
    late_fee_flat_usd: Decimal = Decimal("150.00")
    grace_days: int = 5
    late_fee_cap_pct: Decimal = Decimal("0.25")
    usage_rights_scope: str = "Organic + Paid Social"
    usage_rights_end: date | None = None
    usage_rights_perpetual: bool = False
    renewal_rate_usd: Decimal | None = None
    contact_email: str = ""
    notes: str = ""

    @property
    def net_usd(self) -> Decimal:
        multiplier = Decimal("1.00") - self.agency_fee_pct
        return q2(self.gross_usd * multiplier)

    @property
    def estimated_renewal_usd(self) -> Decimal:
        if self.renewal_rate_usd is not None and self.renewal_rate_usd > 0:
            return q2(self.renewal_rate_usd)
        return q2(self.gross_usd * Decimal("0.30"))


@dataclass(frozen=True)
class LateFeeBreakdown:
    principal_usd: Decimal
    due_date: date
    as_of: date
    days_overdue: int
    grace_days: int
    billable_days: int
    mode: str
    rate: Decimal
    flat_fee_usd: Decimal
    cap_pct: Decimal
    raw_late_fee_usd: Decimal
    capped_late_fee_usd: Decimal
    cap_applied: bool
    total_due_usd: Decimal


@dataclass(frozen=True)
class DealAuditRow:
    deal_id: str
    brand: str
    channel: str
    deliverable: str
    gross_usd: Decimal
    net_usd: Decimal
    due_date: date | None
    paid_date: date | None
    computed_status: str
    days_overdue: int
    billable_overdue_days: int
    late_fee_mode: str
    late_fee_usd: Decimal
    total_receivable_usd: Decimal
    usage_rights_scope: str
    usage_rights_end: date | None
    days_until_rights_expiry: int | None
    rights_status: str
    renewal_opportunity_usd: Decimal
    recommended_action: str


@dataclass(frozen=True)
class CashflowBucket:
    label: str
    deal_count: int
    invoice_total_usd: Decimal
    late_fees_usd: Decimal
    total_expected_usd: Decimal


@dataclass(frozen=True)
class ChannelBreakdown:
    channel: str
    deal_count: int
    gross_usd: Decimal
    net_usd: Decimal
    collected_usd: Decimal
    outstanding_usd: Decimal


@dataclass(frozen=True)
class AuditReport:
    as_of: date
    tax_reserve_pct: Decimal
    total_deals: int
    total_gross_usd: Decimal
    total_net_usd: Decimal
    collected_usd: Decimal
    outstanding_usd: Decimal
    overdue_usd: Decimal
    overdue_count: int
    due_soon_count: int
    accrued_late_fees_usd: Decimal
    total_collectible_with_fees_usd: Decimal
    tax_reserve_usd: Decimal
    net_take_home_usd: Decimal
    rights_expired_count: int
    rights_expiring_7d_count: int
    rights_expiring_30d_count: int
    renewal_pipeline_usd: Decimal
    forecast_buckets: list[CashflowBucket] = field(default_factory=list)
    channel_breakdown: list[ChannelBreakdown] = field(default_factory=list)
    rows: list[DealAuditRow] = field(default_factory=list)


def _normalize_row_dict(raw: dict[str, Any]) -> Deal:
    deal_id = str(raw.get("deal_id") or "").strip()
    brand = str(raw.get("brand") or "").strip()
    if not deal_id:
        raise ValueError("Missing required 'deal_id'")
    if not brand:
        raise ValueError(f"Deal '{deal_id}' missing required 'brand'")

    gross = parse_decimal(raw.get("gross_usd"), "gross_usd")
    if gross < 0:
        raise ValueError(f"Deal '{deal_id}' has negative gross_usd: {gross}")

    agency_pct = parse_decimal(raw.get("agency_fee_pct"), "agency_fee_pct", Decimal("0.00"))
    if agency_pct > Decimal("1.00") and agency_pct <= Decimal("100.00"):
        agency_pct = agency_pct / Decimal("100")
    if not (Decimal("0.00") <= agency_pct < Decimal("1.00")):
        raise ValueError(f"Deal '{deal_id}' has out-of-range agency_fee_pct: {agency_pct}")

    payment_status = str(raw.get("payment_status") or "invoiced").strip().lower()
    if payment_status not in VALID_PAYMENT_STATES:
        raise ValueError(
            f"Deal '{deal_id}' has invalid payment_status '{payment_status}' "
            f"(allowed: {sorted(VALID_PAYMENT_STATES)})"
        )

    late_fee_mode = str(raw.get("late_fee_mode") or "compound_monthly").strip().lower()
    if late_fee_mode not in VALID_LATE_FEE_MODES:
        raise ValueError(
            f"Deal '{deal_id}' has invalid late_fee_mode '{late_fee_mode}' "
            f"(allowed: {sorted(VALID_LATE_FEE_MODES)})"
        )

    late_fee_rate = parse_decimal(raw.get("late_fee_rate"), "late_fee_rate", Decimal("0.05"))
    if late_fee_rate < 0:
        raise ValueError(f"Deal '{deal_id}' has negative late_fee_rate")

    late_fee_flat = parse_decimal(raw.get("late_fee_flat_usd"), "late_fee_flat_usd", Decimal("150.00"))
    if late_fee_flat < 0:
        raise ValueError(f"Deal '{deal_id}' has negative late_fee_flat_usd")

    grace_days = parse_int(raw.get("grace_days"), "grace_days", 5)
    if grace_days < 0:
        raise ValueError(f"Deal '{deal_id}' has negative grace_days")

    cap_pct = parse_decimal(raw.get("late_fee_cap_pct"), "late_fee_cap_pct", Decimal("0.25"))
    if cap_pct < 0:
        raise ValueError(f"Deal '{deal_id}' has negative late_fee_cap_pct")

    raw_rights_end = str(raw.get("usage_rights_end") or "").strip()
    is_perpetual = raw_rights_end.lower() == "perpetual" or bool(raw.get("usage_rights_perpetual") in (True, "true", "True", "1"))
    rights_end = None if is_perpetual else parse_optional_date(raw_rights_end, "usage_rights_end")

    renewal_raw = raw.get("renewal_rate_usd")
    renewal_rate = None
    if renewal_raw is not None and str(renewal_raw).strip() != "":
        renewal_rate = parse_decimal(renewal_raw, "renewal_rate_usd")

    return Deal(
        deal_id=deal_id,
        brand=brand,
        channel=str(raw.get("channel") or "YouTube Integration").strip(),
        deliverable=str(raw.get("deliverable") or "").strip(),
        gross_usd=q2(gross),
        agency_fee_pct=agency_pct,
        invoice_date=parse_optional_date(raw.get("invoice_date"), "invoice_date"),
        due_date=parse_optional_date(raw.get("due_date"), "due_date"),
        paid_date=parse_optional_date(raw.get("paid_date"), "paid_date"),
        payment_status=payment_status,
        late_fee_mode=late_fee_mode,
        late_fee_rate=late_fee_rate,
        late_fee_flat_usd=q2(late_fee_flat),
        grace_days=grace_days,
        late_fee_cap_pct=cap_pct,
        usage_rights_scope=str(raw.get("usage_rights_scope") or "Organic + Paid Social").strip(),
        usage_rights_end=rights_end,
        usage_rights_perpetual=is_perpetual,
        renewal_rate_usd=renewal_rate,
        contact_email=str(raw.get("contact_email") or "").strip(),
        notes=str(raw.get("notes") or "").strip(),
    )


def load_deals(path: Path | str) -> list[Deal]:
    """Load creator brand deals from a CSV or JSON file."""
    file_path = Path(path)
    if not file_path.exists():
        raise FileNotFoundError(f"Ledger file not found: {file_path}")

    suffix = file_path.suffix.lower()
    if suffix == ".json":
        payload = json.loads(file_path.read_text(encoding="utf-8"))
        if isinstance(payload, dict) and isinstance(payload.get("deals"), list):
            items = payload["deals"]
        elif isinstance(payload, list):
            items = payload
        else:
            raise ValueError("JSON ledger must be a list of deal objects or {'deals': [...]}")
        return [_normalize_row_dict(item) for item in items]

    if suffix == ".csv":
        with file_path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            if not reader.fieldnames:
                raise ValueError("CSV ledger has no header row")
            deals: list[Deal] = []
            for row in reader:
                if not any((v or "").strip() for v in row.values()):
                    continue
                deals.append(_normalize_row_dict(row))
            return deals

    raise ValueError(f"Unsupported ledger format '{suffix}' (use .csv or .json)")
