"""Core accounting, late-fee, usage-rights expiry, and 90-day cashflow engines."""

from __future__ import annotations

import math
from collections import defaultdict
from datetime import date
from decimal import Decimal

from .models import (
    AuditReport,
    CashflowBucket,
    ChannelBreakdown,
    Deal,
    DealAuditRow,
    LateFeeBreakdown,
    VALID_LATE_FEE_MODES,
    q2,
)


def calculate_late_fee(
    principal_usd: Decimal,
    due_date: date,
    as_of: date,
    *,
    mode: str = "compound_monthly",
    rate: Decimal = Decimal("0.05"),
    flat_fee_usd: Decimal = Decimal("150.00"),
    grace_days: int = 5,
    cap_pct: Decimal = Decimal("0.25"),
) -> LateFeeBreakdown:
    """Calculate exact contractual late fee for an overdue invoice.

    Modes:
      - flat: one-time flat_fee_usd once billable_days > 0
      - simple_monthly: principal * rate * (billable_days / 30)
      - compound_monthly: principal * ((1 + rate) ** ceil(billable_days / 30) - 1)
      - daily_simple: principal * rate * billable_days (rate is daily decimal, e.g. 0.0015)
    """
    if principal_usd < 0:
        raise ValueError("principal_usd must be non-negative")
    if mode not in VALID_LATE_FEE_MODES:
        raise ValueError(f"Unsupported late fee mode: {mode!r}")
    if grace_days < 0:
        raise ValueError("grace_days must be non-negative")

    days_overdue = max(0, (as_of - due_date).days)
    billable_days = max(0, days_overdue - grace_days)

    if billable_days == 0 or principal_usd == 0:
        return LateFeeBreakdown(
            principal_usd=q2(principal_usd),
            due_date=due_date,
            as_of=as_of,
            days_overdue=days_overdue,
            grace_days=grace_days,
            billable_days=billable_days,
            mode=mode,
            rate=rate,
            flat_fee_usd=q2(flat_fee_usd),
            cap_pct=cap_pct,
            raw_late_fee_usd=Decimal("0.00"),
            capped_late_fee_usd=Decimal("0.00"),
            cap_applied=False,
            total_due_usd=q2(principal_usd),
        )

    if mode == "flat":
        raw_fee = flat_fee_usd
    elif mode == "simple_monthly":
        raw_fee = principal_usd * rate * (Decimal(billable_days) / Decimal("30"))
    elif mode == "compound_monthly":
        months_started = math.ceil(billable_days / 30)
        factor = (Decimal("1") + rate) ** months_started - Decimal("1")
        raw_fee = principal_usd * factor
    elif mode == "daily_simple":
        raw_fee = principal_usd * rate * Decimal(billable_days)
    else:
        raise ValueError(f"Unsupported late fee mode: {mode!r}")

    raw_fee_q = q2(raw_fee)
    cap_limit = q2(principal_usd * cap_pct) if cap_pct > 0 else raw_fee_q
    cap_applied = cap_pct > 0 and raw_fee_q > cap_limit
    final_fee = min(raw_fee_q, cap_limit) if cap_pct > 0 else raw_fee_q

    return LateFeeBreakdown(
        principal_usd=q2(principal_usd),
        due_date=due_date,
        as_of=as_of,
        days_overdue=days_overdue,
        grace_days=grace_days,
        billable_days=billable_days,
        mode=mode,
        rate=rate,
        flat_fee_usd=q2(flat_fee_usd),
        cap_pct=cap_pct,
        raw_late_fee_usd=raw_fee_q,
        capped_late_fee_usd=final_fee,
        cap_applied=cap_applied,
        total_due_usd=q2(principal_usd + final_fee),
    )


def classify_usage_rights(deal: Deal, as_of: date) -> tuple[int | None, str]:
    """Classify usage-rights and paid-ads whitelisting expiration urgency."""
    if deal.usage_rights_perpetual:
        return None, "PERPETUAL"
    if deal.usage_rights_end is None:
        return None, "NONE"

    days_left = (deal.usage_rights_end - as_of).days
    if days_left < 0:
        return days_left, "EXPIRED"
    if days_left <= 7:
        return days_left, "EXPIRING_7D"
    if days_left <= 30:
        return days_left, "EXPIRING_30D"
    return days_left, "ACTIVE"


def _compute_status(deal: Deal, as_of: date) -> tuple[str, int]:
    if deal.payment_status == "paid" or deal.paid_date is not None:
        return "PAID", 0
    if deal.payment_status == "draft":
        return "DRAFT", 0
    if deal.due_date is None:
        return "SCHEDULED", 0

    delta = (as_of - deal.due_date).days
    if delta > 0:
        return "OVERDUE", delta
    if -7 <= delta <= 0:
        return "DUE_SOON", 0
    return "INVOICED", 0


def _recommend_action(computed_status: str, days_overdue: int, rights_status: str) -> str:
    actions: list[str] = []
    if computed_status == "OVERDUE":
        if days_overdue >= 30:
            actions.append("FINAL DEMAND + PAUSE RIGHTS")
        elif days_overdue >= 15:
            actions.append("BILL LATE FEE + ESCALATE")
        else:
            actions.append("SEND OVERDUE REMINDER")
    elif computed_status == "DUE_SOON":
        actions.append("CONFIRM PAYOUT SCHEDULE")
    elif computed_status == "DRAFT":
        actions.append("FINALIZE CONTRACT")

    if rights_status == "EXPIRED":
        actions.append("AUDIT LIVE ADS / BILL RENEWAL")
    elif rights_status == "EXPIRING_7D":
        actions.append("SEND 7D RENEWAL QUOTE")
    elif rights_status == "EXPIRING_30D":
        actions.append("PITCH 90D EXTENSION")

    return " | ".join(actions) if actions else "ON TRACK"


def audit_deals(
    deals: list[Deal],
    as_of: date,
    *,
    tax_reserve_pct: Decimal = Decimal("0.25"),
) -> AuditReport:
    """Run full cashflow, late-fee, usage-rights, and 90-day forecast audit."""
    if not (Decimal("0.00") <= tax_reserve_pct <= Decimal("0.60")):
        raise ValueError("tax_reserve_pct must be between 0.00 and 0.60")

    rows: list[DealAuditRow] = []
    total_gross = Decimal("0.00")
    total_net = Decimal("0.00")
    collected = Decimal("0.00")
    outstanding = Decimal("0.00")
    overdue_usd = Decimal("0.00")
    overdue_count = 0
    due_soon_count = 0
    accrued_late_fees = Decimal("0.00")

    rights_expired = 0
    rights_7d = 0
    rights_30d = 0
    renewal_pipeline = Decimal("0.00")

    bucket_specs = [
        ("Overdue (Collect Now)", "overdue"),
        ("Next 30 Days (D0-D30)", "d30"),
        ("Days 31-60 (D31-D60)", "d60"),
        ("Days 61-90 (D61-D90)", "d90"),
        ("Beyond 90 Days / Unscheduled", "beyond"),
    ]
    bucket_acc: dict[str, dict[str, Any]] = {
        key: {"label": label, "count": 0, "inv": Decimal("0.00"), "fee": Decimal("0.00")}
        for label, key in bucket_specs
    }

    chan_acc: dict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "count": 0,
            "gross": Decimal("0.00"),
            "net": Decimal("0.00"),
            "collected": Decimal("0.00"),
            "outstanding": Decimal("0.00"),
        }
    )

    for deal in deals:
        net = deal.net_usd
        total_gross += deal.gross_usd
        total_net += net

        computed_status, days_overdue = _compute_status(deal, as_of)
        late_fee_usd = Decimal("0.00")
        billable_days = 0

        if computed_status == "OVERDUE" and deal.due_date is not None:
            lf = calculate_late_fee(
                net,
                deal.due_date,
                as_of,
                mode=deal.late_fee_mode,
                rate=deal.late_fee_rate,
                flat_fee_usd=deal.late_fee_flat_usd,
                grace_days=deal.grace_days,
                cap_pct=deal.late_fee_cap_pct,
            )
            late_fee_usd = lf.capped_late_fee_usd
            billable_days = lf.billable_days
            overdue_count += 1
            overdue_usd += net
            accrued_late_fees += late_fee_usd
        elif computed_status == "DUE_SOON":
            due_soon_count += 1

        if computed_status == "PAID":
            collected += net
            total_receivable = Decimal("0.00")
        elif computed_status == "DRAFT":
            total_receivable = Decimal("0.00")
        else:
            outstanding += net
            total_receivable = q2(net + late_fee_usd)
            if computed_status == "OVERDUE":
                bkey = "overdue"
            elif deal.due_date is None:
                bkey = "beyond"
            else:
                days_ahead = (deal.due_date - as_of).days
                if days_ahead <= 30:
                    bkey = "d30"
                elif days_ahead <= 60:
                    bkey = "d60"
                elif days_ahead <= 90:
                    bkey = "d90"
                else:
                    bkey = "beyond"
            bucket_acc[bkey]["count"] += 1
            bucket_acc[bkey]["inv"] += net
            bucket_acc[bkey]["fee"] += late_fee_usd

        ch = chan_acc[deal.channel]
        ch["count"] += 1
        ch["gross"] += deal.gross_usd
        ch["net"] += net
        if computed_status == "PAID":
            ch["collected"] += net
        elif computed_status != "DRAFT":
            ch["outstanding"] += net

        days_left, rights_status = classify_usage_rights(deal, as_of)
        renewal_opp = Decimal("0.00")
        if rights_status == "EXPIRED":
            rights_expired += 1
            renewal_opp = deal.estimated_renewal_usd
        elif rights_status == "EXPIRING_7D":
            rights_7d += 1
            renewal_opp = deal.estimated_renewal_usd
        elif rights_status == "EXPIRING_30D":
            rights_30d += 1
            renewal_opp = deal.estimated_renewal_usd
        renewal_pipeline += renewal_opp

        rows.append(
            DealAuditRow(
                deal_id=deal.deal_id,
                brand=deal.brand,
                channel=deal.channel,
                deliverable=deal.deliverable,
                gross_usd=deal.gross_usd,
                net_usd=net,
                due_date=deal.due_date,
                paid_date=deal.paid_date,
                computed_status=computed_status,
                days_overdue=days_overdue,
                billable_overdue_days=billable_days,
                late_fee_mode=deal.late_fee_mode,
                late_fee_usd=late_fee_usd,
                total_receivable_usd=total_receivable,
                usage_rights_scope=deal.usage_rights_scope,
                usage_rights_end=deal.usage_rights_end,
                days_until_rights_expiry=days_left,
                rights_status=rights_status,
                renewal_opportunity_usd=renewal_opp,
                recommended_action=_recommend_action(computed_status, days_overdue, rights_status),
            )
        )

    forecast_buckets = [
        CashflowBucket(
            label=bucket_acc[key]["label"],
            deal_count=bucket_acc[key]["count"],
            invoice_total_usd=q2(bucket_acc[key]["inv"]),
            late_fees_usd=q2(bucket_acc[key]["fee"]),
            total_expected_usd=q2(bucket_acc[key]["inv"] + bucket_acc[key]["fee"]),
        )
        for _, key in bucket_specs
    ]

    channel_breakdown = sorted(
        [
            ChannelBreakdown(
                channel=name,
                deal_count=vals["count"],
                gross_usd=q2(vals["gross"]),
                net_usd=q2(vals["net"]),
                collected_usd=q2(vals["collected"]),
                outstanding_usd=q2(vals["outstanding"]),
            )
            for name, vals in chan_acc.items()
        ],
        key=lambda item: item.net_usd,
        reverse=True,
    )

    tax_reserve = q2(collected * tax_reserve_pct)
    net_take_home = q2(collected - tax_reserve)

    return AuditReport(
        as_of=as_of,
        tax_reserve_pct=tax_reserve_pct,
        total_deals=len(deals),
        total_gross_usd=q2(total_gross),
        total_net_usd=q2(total_net),
        collected_usd=q2(collected),
        outstanding_usd=q2(outstanding),
        overdue_usd=q2(overdue_usd),
        overdue_count=overdue_count,
        due_soon_count=due_soon_count,
        accrued_late_fees_usd=q2(accrued_late_fees),
        total_collectible_with_fees_usd=q2(outstanding + accrued_late_fees),
        tax_reserve_usd=tax_reserve,
        net_take_home_usd=net_take_home,
        rights_expired_count=rights_expired,
        rights_expiring_7d_count=rights_7d,
        rights_expiring_30d_count=rights_30d,
        renewal_pipeline_usd=q2(renewal_pipeline),
        forecast_buckets=forecast_buckets,
        channel_breakdown=channel_breakdown,
        rows=rows,
    )
