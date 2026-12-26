"""Command-line interface for brandcash (zero runtime dependencies)."""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from datetime import date
from decimal import Decimal
from pathlib import Path

from . import __version__
from .calculator import audit_deals, calculate_late_fee
from .models import VALID_LATE_FEE_MODES, load_deals, parse_decimal
from .reporters import fmt_usd, late_fee_to_json, report_to_dict, to_csv, to_json, to_markdown, to_text_table
from .sample_data import sample_deals_csv, sample_deals_json


def _parse_as_of(raw: str | None) -> date:
    if not raw:
        return date.today()
    return date.fromisoformat(raw)


def _write_or_print(content: str, out_path: str | None) -> None:
    if out_path:
        target = Path(out_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    else:
        sys.stdout.write(content)


def cmd_audit(args: argparse.Namespace) -> int:
    as_of = _parse_as_of(args.as_of)
    tax_pct = parse_decimal(args.tax_reserve, "tax_reserve")
    deals = load_deals(args.file)
    report = audit_deals(deals, as_of=as_of, tax_reserve_pct=tax_pct)

    if args.format == "json":
        output = to_json(report)
    elif args.format == "md":
        output = to_markdown(report)
    elif args.format == "csv":
        output = to_csv(report.rows)
    else:
        output = to_text_table(report)

    _write_or_print(output, args.out)

    if args.fail_on_overdue and report.overdue_count > 0:
        return 2
    if args.fail_on_expired_rights and report.rights_expired_count > 0:
        return 3
    return 0


def cmd_late_fee(args: argparse.Namespace) -> int:
    principal = parse_decimal(args.amount, "amount")
    due = date.fromisoformat(args.due)
    as_of = _parse_as_of(args.as_of)
    rate = parse_decimal(args.rate, "rate")
    flat_fee = parse_decimal(args.flat_fee, "flat_fee")
    cap_pct = parse_decimal(args.cap_pct, "cap_pct")

    result = calculate_late_fee(
        principal_usd=principal,
        due_date=due,
        as_of=as_of,
        mode=args.mode,
        rate=rate,
        flat_fee_usd=flat_fee,
        grace_days=args.grace_days,
        cap_pct=cap_pct,
    )

    if args.json:
        _write_or_print(late_fee_to_json(result), args.out)
        return 0

    lines = [
        f"INVOICE LATE-FEE CALCULATION ({result.mode})",
        "-" * 56,
        f"  Invoice Principal : {fmt_usd(result.principal_usd)}",
        f"  Due Date / As-Of  : {result.due_date.isoformat()} -> {result.as_of.isoformat()}",
        f"  Days Overdue      : {result.days_overdue}d (grace: {result.grace_days}d -> billable: {result.billable_days}d)",
        f"  Raw Late Fee      : {fmt_usd(result.raw_late_fee_usd)}",
        f"  Cap Applied       : {'YES' if result.cap_applied else 'NO'} (cap: {result.cap_pct * Decimal('100'):.0f}%)",
        f"  Accrued Late Fee  : {fmt_usd(result.capped_late_fee_usd)}",
        f"  Total Balance Due : {fmt_usd(result.total_due_usd)}",
        "-" * 56,
    ]
    _write_or_print("\n".join(lines) + "\n", args.out)
    return 0


def cmd_rights(args: argparse.Namespace) -> int:
    as_of = _parse_as_of(args.as_of)
    deals = load_deals(args.file)
    report = audit_deals(deals, as_of=as_of)
    within = args.within_days

    matched = [
        r
        for r in report.rows
        if r.rights_status == "EXPIRED"
        or (r.days_until_rights_expiry is not None and r.days_until_rights_expiry <= within)
    ]
    matched.sort(key=lambda r: r.days_until_rights_expiry if r.days_until_rights_expiry is not None else 9999)

    if args.format == "json":
        payload = {
            "as_of": as_of.isoformat(),
            "within_days": within,
            "count": len(matched),
            "renewal_pipeline_usd": str(sum((r.renewal_opportunity_usd for r in matched), Decimal("0.00"))),
            "alerts": [
                {
                    "deal_id": r.deal_id,
                    "brand": r.brand,
                    "scope": r.usage_rights_scope,
                    "rights_end": r.usage_rights_end.isoformat() if r.usage_rights_end else None,
                    "days_left": r.days_until_rights_expiry,
                    "status": r.rights_status,
                    "renewal_opportunity_usd": str(r.renewal_opportunity_usd),
                    "recommended_action": r.recommended_action,
                }
                for r in matched
            ],
        }
        _write_or_print(json.dumps(payload, indent=2) + "\n", args.out)
    elif args.format == "csv":
        _write_or_print(to_csv(matched), args.out)
    elif args.format == "md":
        lines = [
            f"# Usage Rights Expiration Alerts (<= {within} days as of {as_of.isoformat()})",
            "",
            "| Deal ID | Brand | Scope | End Date | Days Left | Status | Renewal Quote |",
            "| --- | --- | --- | --- | ---: | --- | ---: |",
        ]
        for r in matched:
            end_str = r.usage_rights_end.isoformat() if r.usage_rights_end else "-"
            lines.append(
                f"| {r.deal_id} | {r.brand} | {r.usage_rights_scope} | {end_str} | "
                f"{r.days_until_rights_expiry} | {r.rights_status} | {fmt_usd(r.renewal_opportunity_usd)} |"
            )
        _write_or_print("\n".join(lines) + "\n", args.out)
    else:
        lines = [
            f"USAGE RIGHTS EXPIRY ALERTS (<= {within}d)  |  As-Of: {as_of.isoformat()}  |  Flagged: {len(matched)}",
            "=" * 92,
            f"  {'ID':<9} {'Brand':<22} {'Status':<13} {'Days':>6} {'End Date':<11} {'Renewal Quote':>14}",
        ]
        for r in matched:
            end_str = r.usage_rights_end.isoformat() if r.usage_rights_end else "-"
            lines.append(
                f"  {r.deal_id:<9} {r.brand[:22]:<22} {r.rights_status:<13} {r.days_until_rights_expiry:>5}d "
                f"{end_str:<11} {fmt_usd(r.renewal_opportunity_usd):>14}"
            )
        lines.append("=" * 92)
        _write_or_print("\n".join(lines) + "\n", args.out)

    if args.fail_on_expired and any(r.rights_status == "EXPIRED" for r in matched):
        return 3
    return 0


def cmd_forecast(args: argparse.Namespace) -> int:
    as_of = _parse_as_of(args.as_of)
    tax_pct = parse_decimal(args.tax_reserve, "tax_reserve")
    deals = load_deals(args.file)
    report = audit_deals(deals, as_of=as_of, tax_reserve_pct=tax_pct)

    if args.format == "json":
        full = report_to_dict(report)
        payload = {
            "as_of": full["as_of"],
            "summary": full["summary"],
            "forecast_90d": full["forecast_90d"],
            "channels": full["channels"],
        }
        _write_or_print(json.dumps(payload, indent=2, default=str) + "\n", args.out)
    elif args.format == "md":
        lines = [
            f"# 90-Day Creator Cashflow Forecast ({as_of.isoformat()})",
            "",
            "| Window | Deals | Invoices | Late Fees | Expected Total |",
            "| --- | ---: | ---: | ---: | ---: |",
        ]
        for b in report.forecast_buckets:
            lines.append(
                f"| {b.label} | {b.deal_count} | {fmt_usd(b.invoice_total_usd)} | "
                f"{fmt_usd(b.late_fees_usd)} | {fmt_usd(b.total_expected_usd)} |"
            )
        _write_or_print("\n".join(lines) + "\n", args.out)
    else:
        lines = [
            f"90-DAY CREATOR CASHFLOW FORECAST  |  As-Of: {as_of.isoformat()}",
            "=" * 84,
            f"  {'Window':<32} {'Deals':>5} {'Invoices':>14} {'Late Fees':>12} {'Expected':>14}",
            "-" * 84,
        ]
        for b in report.forecast_buckets:
            lines.append(
                f"  {b.label:<32} {b.deal_count:>5} {fmt_usd(b.invoice_total_usd):>14} "
                f"{fmt_usd(b.late_fees_usd):>12} {fmt_usd(b.total_expected_usd):>14}"
            )
        lines.extend(
            [
                "-" * 84,
                f"  Total Collectible (Incl. Late Fees) : {fmt_usd(report.total_collectible_with_fees_usd)}",
                f"  Collected Cash to Date              : {fmt_usd(report.collected_usd)}",
                f"  Tax Reserve ({report.tax_reserve_pct * Decimal('100'):.0f}%)                    : {fmt_usd(report.tax_reserve_usd)}",
                f"  Net Take-Home (Collected - Tax)     : {fmt_usd(report.net_take_home_usd)}",
                "=" * 84,
            ]
        )
        _write_or_print("\n".join(lines) + "\n", args.out)
    return 0


def cmd_init_sample(args: argparse.Namespace) -> int:
    content = sample_deals_json() if args.format == "json" else sample_deals_csv()
    target = Path(args.out)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    sys.stdout.write(f"Wrote 20 sample brand deals ({args.format}) to {target}\n")
    return 0


def cmd_self_test(_args: argparse.Namespace) -> int:
    with tempfile.TemporaryDirectory() as tmp:
        csv_path = Path(tmp) / "deals.csv"
        json_path = Path(tmp) / "deals.json"
        csv_path.write_text(sample_deals_csv(), encoding="utf-8")
        json_path.write_text(sample_deals_json(), encoding="utf-8")

        csv_deals = load_deals(csv_path)
        json_deals = load_deals(json_path)
        if len(csv_deals) != 20 or len(json_deals) != 20:
            raise RuntimeError("Self-test failed: expected 20 sample deals")

        rep_csv = audit_deals(csv_deals, as_of=date(2026, 12, 26))
        rep_json = audit_deals(json_deals, as_of=date(2026, 12, 26))
        if rep_csv.total_net_usd != rep_json.total_net_usd:
            raise RuntimeError("Self-test failed: CSV and JSON totals diverged")
        if rep_csv.overdue_count != 4 or rep_csv.rights_expired_count != 3:
            raise RuntimeError("Self-test failed: unexpected overdue or rights-expired counts")

        sys.stdout.write(
            json.dumps(
                {
                    "ok": True,
                    "version": __version__,
                    "deals_verified": rep_csv.total_deals,
                    "overdue_count": rep_csv.overdue_count,
                    "accrued_late_fees_usd": str(rep_csv.accrued_late_fees_usd),
                    "rights_expired_count": rep_csv.rights_expired_count,
                    "renewal_pipeline_usd": str(rep_csv.renewal_pipeline_usd),
                },
                indent=2,
            )
            + "\n"
        )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="brandcash",
        description="Creator Brand Deal Cashflow, Late-Fee & Usage-Rights CLI Auditor (zero runtime deps).",
    )
    parser.add_argument("--version", action="version", version=f"brandcash {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_audit = sub.add_parser("audit", help="Audit a brand deal CSV/JSON ledger for overdue invoices, late fees, rights & 90d cashflow")
    p_audit.add_argument("file", help="Path to CSV or JSON deal ledger")
    p_audit.add_argument("--as-of", default=None, help="Reference date YYYY-MM-DD (default: today)")
    p_audit.add_argument("--format", choices=["table", "md", "json", "csv"], default="table")
    p_audit.add_argument("--out", default=None, help="Write report to file instead of stdout")
    p_audit.add_argument("--tax-reserve", default="0.25", help="Tax reserve rate (default: 0.25)")
    p_audit.add_argument("--fail-on-overdue", action="store_true", help="Exit 2 if any invoice is overdue")
    p_audit.add_argument("--fail-on-expired-rights", action="store_true", help="Exit 3 if any usage rights are expired")
    p_audit.set_defaults(func=cmd_audit)

    p_fee = sub.add_parser("late-fee", help="Calculate contractual late fee for a single overdue invoice")
    p_fee.add_argument("--amount", required=True, help="Net invoice amount in USD")
    p_fee.add_argument("--due", required=True, help="Invoice due date YYYY-MM-DD")
    p_fee.add_argument("--as-of", default=None, help="Reference date YYYY-MM-DD (default: today)")
    p_fee.add_argument("--mode", choices=sorted(VALID_LATE_FEE_MODES), default="compound_monthly")
    p_fee.add_argument("--rate", default="0.05", help="Periodic interest/fee rate as decimal (default: 0.05)")
    p_fee.add_argument("--flat-fee", default="150.00", help="Flat late fee USD when --mode flat")
    p_fee.add_argument("--grace-days", type=int, default=5, help="Grace period days after due date (default: 5)")
    p_fee.add_argument("--cap-pct", default="0.25", help="Max late fee cap as fraction of invoice (default: 0.25)")
    p_fee.add_argument("--json", action="store_true", help="Output JSON")
    p_fee.add_argument("--out", default=None, help="Write output to file")
    p_fee.set_defaults(func=cmd_late_fee)

    p_rights = sub.add_parser("rights", help="Flag expired or expiring usage/whitelisting rights")
    p_rights.add_argument("file", help="Path to CSV or JSON deal ledger")
    p_rights.add_argument("--as-of", default=None, help="Reference date YYYY-MM-DD")
    p_rights.add_argument("--within-days", type=int, default=30, help="Alert threshold in days (default: 30)")
    p_rights.add_argument("--format", choices=["table", "md", "json", "csv"], default="table")
    p_rights.add_argument("--out", default=None, help="Write output to file")
    p_rights.add_argument("--fail-on-expired", action="store_true", help="Exit 3 if expired rights exist")
    p_rights.set_defaults(func=cmd_rights)

    p_fc = sub.add_parser("forecast", help="Forecast 90-day creator brand deal cashflow")
    p_fc.add_argument("file", help="Path to CSV or JSON deal ledger")
    p_fc.add_argument("--as-of", default=None, help="Reference date YYYY-MM-DD")
    p_fc.add_argument("--tax-reserve", default="0.25", help="Tax reserve rate (default: 0.25)")
    p_fc.add_argument("--format", choices=["table", "md", "json"], default="table")
    p_fc.add_argument("--out", default=None, help="Write output to file")
    p_fc.set_defaults(func=cmd_forecast)

    p_init = sub.add_parser("init-sample", help="Generate a 20-deal sample ledger CSV or JSON")
    p_init.add_argument("--out", required=True, help="Output file path")
    p_init.add_argument("--format", choices=["csv", "json"], default="csv")
    p_init.set_defaults(func=cmd_init_sample)

    p_st = sub.add_parser("self-test", help="Run built-in deterministic verification checks")
    p_st.set_defaults(func=cmd_self_test)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except (FileNotFoundError, ValueError) as exc:
        sys.stderr.write(f"brandcash error: {exc}\n")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
