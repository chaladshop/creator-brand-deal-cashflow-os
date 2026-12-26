"""Report exporters (terminal table, Markdown, JSON, CSV) for brandcash."""

from __future__ import annotations

import csv
import io
import json
from dataclasses import asdict
from datetime import date
from decimal import Decimal
from typing import Any

from .models import AuditReport, DealAuditRow, LateFeeBreakdown


def fmt_usd(amount: Decimal) -> str:
    return f"${amount:,.2f}"


def _json_default(obj: Any) -> Any:
    if isinstance(obj, Decimal):
        return str(obj)
    if isinstance(obj, date):
        return obj.isoformat()
    raise TypeError(f"Object of type {type(obj).__name__} is not JSON serializable")


def report_to_dict(report: AuditReport) -> dict[str, Any]:
    return {
        "as_of": report.as_of.isoformat(),
        "tax_reserve_pct": str(report.tax_reserve_pct),
        "summary": {
            "total_deals": report.total_deals,
            "total_gross_usd": str(report.total_gross_usd),
            "total_net_usd": str(report.total_net_usd),
            "collected_usd": str(report.collected_usd),
            "outstanding_usd": str(report.outstanding_usd),
            "overdue_usd": str(report.overdue_usd),
            "overdue_count": report.overdue_count,
            "due_soon_count": report.due_soon_count,
            "accrued_late_fees_usd": str(report.accrued_late_fees_usd),
            "total_collectible_with_fees_usd": str(report.total_collectible_with_fees_usd),
            "tax_reserve_usd": str(report.tax_reserve_usd),
            "net_take_home_usd": str(report.net_take_home_usd),
            "rights_expired_count": report.rights_expired_count,
            "rights_expiring_7d_count": report.rights_expiring_7d_count,
            "rights_expiring_30d_count": report.rights_expiring_30d_count,
            "renewal_pipeline_usd": str(report.renewal_pipeline_usd),
        },
        "forecast_90d": [asdict(b) for b in report.forecast_buckets],
        "channels": [asdict(c) for c in report.channel_breakdown],
        "deals": [asdict(r) for r in report.rows],
    }


def to_json(report: AuditReport) -> str:
    return json.dumps(report_to_dict(report), indent=2, default=_json_default) + "\n"


def late_fee_to_json(result: LateFeeBreakdown) -> str:
    return json.dumps(asdict(result), indent=2, default=_json_default) + "\n"


def to_csv(rows: list[DealAuditRow]) -> str:
    buf = io.StringIO()
    fields = [
        "deal_id",
        "brand",
        "channel",
        "deliverable",
        "gross_usd",
        "net_usd",
        "due_date",
        "paid_date",
        "computed_status",
        "days_overdue",
        "billable_overdue_days",
        "late_fee_mode",
        "late_fee_usd",
        "total_receivable_usd",
        "usage_rights_scope",
        "usage_rights_end",
        "days_until_rights_expiry",
        "rights_status",
        "renewal_opportunity_usd",
        "recommended_action",
    ]
    writer = csv.DictWriter(buf, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow(
            {
                "deal_id": row.deal_id,
                "brand": row.brand,
                "channel": row.channel,
                "deliverable": row.deliverable,
                "gross_usd": f"{row.gross_usd:.2f}",
                "net_usd": f"{row.net_usd:.2f}",
                "due_date": row.due_date.isoformat() if row.due_date else "",
                "paid_date": row.paid_date.isoformat() if row.paid_date else "",
                "computed_status": row.computed_status,
                "days_overdue": row.days_overdue,
                "billable_overdue_days": row.billable_overdue_days,
                "late_fee_mode": row.late_fee_mode,
                "late_fee_usd": f"{row.late_fee_usd:.2f}",
                "total_receivable_usd": f"{row.total_receivable_usd:.2f}",
                "usage_rights_scope": row.usage_rights_scope,
                "usage_rights_end": row.usage_rights_end.isoformat() if row.usage_rights_end else "",
                "days_until_rights_expiry": "" if row.days_until_rights_expiry is None else row.days_until_rights_expiry,
                "rights_status": row.rights_status,
                "renewal_opportunity_usd": f"{row.renewal_opportunity_usd:.2f}",
                "recommended_action": row.recommended_action,
            }
        )
    return buf.getvalue()


def to_markdown(report: AuditReport) -> str:
    lines: list[str] = [
        f"# Creator Brand Deal Cashflow Audit ({report.as_of.isoformat()})",
        "",
        "## Executive Summary",
        "",
        "| Metric | Value |",
        "| --- | ---: |",
        f"| Total Deals Audited | {report.total_deals} |",
        f"| Total Gross Contracted | {fmt_usd(report.total_gross_usd)} |",
        f"| Total Net After Agency Fees | {fmt_usd(report.total_net_usd)} |",
        f"| Collected Cash | {fmt_usd(report.collected_usd)} |",
        f"| Outstanding Receivables | {fmt_usd(report.outstanding_usd)} |",
        f"| Overdue Receivables ({report.overdue_count} deals) | {fmt_usd(report.overdue_usd)} |",
        f"| Accrued Contractual Late Fees | {fmt_usd(report.accrued_late_fees_usd)} |",
        f"| Total Collectible (Receivables + Fees) | {fmt_usd(report.total_collectible_with_fees_usd)} |",
        f"| Tax Reserve ({report.tax_reserve_pct * Decimal('100'):.0f}% of Collected) | {fmt_usd(report.tax_reserve_usd)} |",
        f"| Net Take-Home After Tax Reserve | {fmt_usd(report.net_take_home_usd)} |",
        f"| Usage Rights Alerts (Expired / <=7d / <=30d) | {report.rights_expired_count} / {report.rights_expiring_7d_count} / {report.rights_expiring_30d_count} |",
        f"| Usage Rights Renewal Pipeline | {fmt_usd(report.renewal_pipeline_usd)} |",
        "",
        "## 90-Day Cashflow Forecast",
        "",
        "| Window | Deals | Invoices | Late Fees | Expected Total |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for b in report.forecast_buckets:
        lines.append(
            f"| {b.label} | {b.deal_count} | {fmt_usd(b.invoice_total_usd)} | "
            f"{fmt_usd(b.late_fees_usd)} | {fmt_usd(b.total_expected_usd)} |"
        )

    lines.extend(
        [
            "",
            "## Overdue & Actionable Invoices",
            "",
            "| Deal ID | Brand | Status | Days Overdue | Net USD | Late Fee | Total Due | Action |",
            "| --- | --- | --- | ---: | ---: | ---: | ---: | --- |",
        ]
    )
    actionable = [r for r in report.rows if r.computed_status in {"OVERDUE", "DUE_SOON"}]
    if actionable:
        for r in actionable:
            lines.append(
                f"| {r.deal_id} | {r.brand} | {r.computed_status} | {r.days_overdue} | "
                f"{fmt_usd(r.net_usd)} | {fmt_usd(r.late_fee_usd)} | {fmt_usd(r.total_receivable_usd)} | {r.recommended_action} |"
            )
    else:
        lines.append("| - | None | CLEAN | 0 | $0.00 | $0.00 | $0.00 | ON TRACK |")

    lines.extend(
        [
            "",
            "## Usage Rights & Whitelisting Expiration Alerts",
            "",
            "| Deal ID | Brand | Scope | Rights End | Days Left | Alert | Renewal Quote |",
            "| --- | --- | --- | --- | ---: | --- | ---: |",
        ]
    )
    flagged_rights = [
        r for r in report.rows if r.rights_status in {"EXPIRED", "EXPIRING_7D", "EXPIRING_30D"}
    ]
    if flagged_rights:
        for r in sorted(flagged_rights, key=lambda x: x.days_until_rights_expiry if x.days_until_rights_expiry is not None else 9999):
            end_str = r.usage_rights_end.isoformat() if r.usage_rights_end else "-"
            days_str = str(r.days_until_rights_expiry) if r.days_until_rights_expiry is not None else "-"
            lines.append(
                f"| {r.deal_id} | {r.brand} | {r.usage_rights_scope} | {end_str} | "
                f"{days_str} | {r.rights_status} | {fmt_usd(r.renewal_opportunity_usd)} |"
            )
    else:
        lines.append("| - | None | - | - | - | CLEAN | $0.00 |")

    lines.append("")
    return "\n".join(lines)


def to_text_table(report: AuditReport) -> str:
    lines: list[str] = [
        f"BRANDCASH CREATOR FINANCE AUDIT  |  As-Of: {report.as_of.isoformat()}  |  Deals: {report.total_deals}",
        "=" * 92,
        f"  Collected Cash        : {fmt_usd(report.collected_usd):>14}   |  Tax Reserve ({report.tax_reserve_pct * Decimal('100'):.0f}%) : {fmt_usd(report.tax_reserve_usd):>12}",
        f"  Outstanding Invoices  : {fmt_usd(report.outstanding_usd):>14}   |  Net Take-Home    : {fmt_usd(report.net_take_home_usd):>12}",
        f"  Overdue ({report.overdue_count:>2} deals)    : {fmt_usd(report.overdue_usd):>14}   |  Accrued Late Fees: {fmt_usd(report.accrued_late_fees_usd):>12}",
        f"  Rights Alerts         : {report.rights_expired_count} EXPIRED / {report.rights_expiring_7d_count} <=7D / {report.rights_expiring_30d_count} <=30D  |  Renewal Pipeline: {fmt_usd(report.renewal_pipeline_usd)}",
        "-" * 92,
        "90-DAY CASHFLOW FORECAST",
        f"  {'Window':<32} {'Deals':>5} {'Invoices':>14} {'Late Fees':>12} {'Expected':>14}",
    ]
    for b in report.forecast_buckets:
        lines.append(
            f"  {b.label:<32} {b.deal_count:>5} {fmt_usd(b.invoice_total_usd):>14} "
            f"{fmt_usd(b.late_fees_usd):>12} {fmt_usd(b.total_expected_usd):>14}"
        )

    lines.extend(
        [
            "-" * 92,
            "OVERDUE & DUE-SOON INVOICES",
            f"  {'ID':<9} {'Brand':<22} {'Status':<9} {'Overdue':>7} {'Net USD':>11} {'Late Fee':>10} {'Total Due':>11}",
        ]
    )
    actionable = [r for r in report.rows if r.computed_status in {"OVERDUE", "DUE_SOON"}]
    for r in actionable:
        lines.append(
            f"  {r.deal_id:<9} {r.brand[:22]:<22} {r.computed_status:<9} {r.days_overdue:>6}d "
            f"{fmt_usd(r.net_usd):>11} {fmt_usd(r.late_fee_usd):>10} {fmt_usd(r.total_receivable_usd):>11}"
        )
    if not actionable:
        lines.append("  No overdue or due-soon invoices.")

    lines.extend(
        [
            "-" * 92,
            "USAGE RIGHTS & WHITELISTING ALERTS (EXPIRED / <=30D)",
            f"  {'ID':<9} {'Brand':<22} {'Status':<13} {'Days':>6} {'Rights End':<11} {'Renewal Est':>12}",
        ]
    )
    flagged = [r for r in report.rows if r.rights_status in {"EXPIRED", "EXPIRING_7D", "EXPIRING_30D"}]
    for r in sorted(flagged, key=lambda x: x.days_until_rights_expiry if x.days_until_rights_expiry is not None else 9999):
        end_str = r.usage_rights_end.isoformat() if r.usage_rights_end else "-"
        days_str = f"{r.days_until_rights_expiry}d" if r.days_until_rights_expiry is not None else "-"
        lines.append(
            f"  {r.deal_id:<9} {r.brand[:22]:<22} {r.rights_status:<13} {days_str:>6} "
            f"{end_str:<11} {fmt_usd(r.renewal_opportunity_usd):>12}"
        )
    if not flagged:
        lines.append("  No usage-rights alerts within 30 days.")
    lines.append("=" * 92)
    return "\n".join(lines) + "\n"
