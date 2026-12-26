"""Unit tests for late-fee calculations, usage-rights expiry classification, and 90d forecasting."""

from __future__ import annotations

import unittest
from datetime import date
from decimal import Decimal

from brandcash.calculator import audit_deals, calculate_late_fee, classify_usage_rights
from brandcash.models import Deal


class TestLateFeeCalculator(unittest.TestCase):
    def test_flat_fee_after_grace_period(self) -> None:
        res = calculate_late_fee(
            Decimal("3240.00"),
            due_date=date(2026, 12, 7),
            as_of=date(2026, 12, 26),
            mode="flat",
            flat_fee_usd=Decimal("200.00"),
            grace_days=5,
            cap_pct=Decimal("0.25"),
        )
        self.assertEqual(res.days_overdue, 19)
        self.assertEqual(res.billable_days, 14)
        self.assertEqual(res.capped_late_fee_usd, Decimal("200.00"))
        self.assertEqual(res.total_due_usd, Decimal("3440.00"))
        self.assertFalse(res.cap_applied)

    def test_within_grace_period_charges_zero(self) -> None:
        res = calculate_late_fee(
            Decimal("5000.00"),
            due_date=date(2026, 12, 22),
            as_of=date(2026, 12, 26),
            mode="compound_monthly",
            rate=Decimal("0.05"),
            grace_days=5,
        )
        self.assertEqual(res.days_overdue, 4)
        self.assertEqual(res.billable_days, 0)
        self.assertEqual(res.capped_late_fee_usd, Decimal("0.00"))
        self.assertEqual(res.total_due_usd, Decimal("5000.00"))

    def test_simple_monthly_prorated(self) -> None:
        res = calculate_late_fee(
            Decimal("4200.00"),
            due_date=date(2026, 11, 18),
            as_of=date(2026, 12, 26),
            mode="simple_monthly",
            rate=Decimal("0.05"),
            grace_days=5,
        )
        # 38 days overdue - 5 grace = 33 billable days -> 4200 * 0.05 * (33/30) = 231.00
        self.assertEqual(res.days_overdue, 38)
        self.assertEqual(res.billable_days, 33)
        self.assertEqual(res.capped_late_fee_usd, Decimal("231.00"))
        self.assertEqual(res.total_due_usd, Decimal("4431.00"))

    def test_compound_monthly_two_billing_months(self) -> None:
        res = calculate_late_fee(
            Decimal("7225.00"),
            due_date=date(2026, 11, 4),
            as_of=date(2026, 12, 26),
            mode="compound_monthly",
            rate=Decimal("0.05"),
            grace_days=5,
        )
        # 52 days overdue - 5 grace = 47 billable -> ceil(47/30) = 2 months
        # 7225 * (1.05^2 - 1) = 7225 * 0.1025 = 740.5625 -> 740.56
        self.assertEqual(res.days_overdue, 52)
        self.assertEqual(res.billable_days, 47)
        self.assertEqual(res.capped_late_fee_usd, Decimal("740.56"))
        self.assertEqual(res.total_due_usd, Decimal("7965.56"))

    def test_late_fee_cap_enforced(self) -> None:
        res = calculate_late_fee(
            Decimal("1000.00"),
            due_date=date(2026, 1, 1),
            as_of=date(2026, 12, 26),
            mode="compound_monthly",
            rate=Decimal("0.08"),
            grace_days=0,
            cap_pct=Decimal("0.25"),
        )
        self.assertTrue(res.cap_applied)
        self.assertEqual(res.capped_late_fee_usd, Decimal("250.00"))
        self.assertEqual(res.total_due_usd, Decimal("1250.00"))

    def test_daily_simple_mode(self) -> None:
        res = calculate_late_fee(
            Decimal("2000.00"),
            due_date=date(2026, 12, 1),
            as_of=date(2026, 12, 26),
            mode="daily_simple",
            rate=Decimal("0.002"),
            grace_days=5,
        )
        # 20 billable days * 0.002 * 2000 = 80.00
        self.assertEqual(res.capped_late_fee_usd, Decimal("80.00"))

    def test_negative_principal_rejected(self) -> None:
        with self.assertRaises(ValueError):
            calculate_late_fee(Decimal("-100.00"), date(2026, 12, 1), date(2026, 12, 26))


class TestUsageRightsAndForecast(unittest.TestCase):
    def test_usage_rights_status_buckets(self) -> None:
        as_of = date(2026, 12, 26)
        cases = [
            (date(2026, 12, 25), False, -1, "EXPIRED"),
            (date(2026, 12, 26), False, 0, "EXPIRING_7D"),
            (date(2027, 1, 2), False, 7, "EXPIRING_7D"),
            (date(2027, 1, 3), False, 8, "EXPIRING_30D"),
            (date(2027, 1, 25), False, 30, "EXPIRING_30D"),
            (date(2027, 1, 26), False, 31, "ACTIVE"),
            (None, True, None, "PERPETUAL"),
            (None, False, None, "NONE"),
        ]
        for end_dt, perp, expected_days, expected_status in cases:
            deal = Deal(
                deal_id="D-1",
                brand="Acme",
                channel="YouTube Integration",
                deliverable="Mid-roll",
                gross_usd=Decimal("1000.00"),
                usage_rights_end=end_dt,
                usage_rights_perpetual=perp,
            )
            days_left, status = classify_usage_rights(deal, as_of)
            self.assertEqual(days_left, expected_days)
            self.assertEqual(status, expected_status)

    def test_90d_cashflow_buckets_and_tax_reserve(self) -> None:
        as_of = date(2026, 12, 26)
        deals = [
            Deal(
                deal_id="D1",
                brand="PaidBrand",
                channel="YouTube Integration",
                deliverable="Video",
                gross_usd=Decimal("4000.00"),
                paid_date=date(2026, 12, 10),
                payment_status="paid",
            ),
            Deal(
                deal_id="D2",
                brand="OverdueBrand",
                channel="TikTok Dedicated",
                deliverable="Video",
                gross_usd=Decimal("2000.00"),
                due_date=date(2026, 12, 1),
                payment_status="invoiced",
                late_fee_mode="flat",
                late_fee_flat_usd=Decimal("100.00"),
                grace_days=5,
            ),
            Deal(
                deal_id="D3",
                brand="D30Brand",
                channel="UGC Whitelisting",
                deliverable="Ads",
                gross_usd=Decimal("1500.00"),
                due_date=date(2027, 1, 15),
                payment_status="invoiced",
            ),
            Deal(
                deal_id="D4",
                brand="D60Brand",
                channel="UGC Whitelisting",
                deliverable="Ads",
                gross_usd=Decimal("2500.00"),
                due_date=date(2027, 2, 10),
                payment_status="invoiced",
            ),
            Deal(
                deal_id="D5",
                brand="D90Brand",
                channel="YouTube Integration",
                deliverable="Video",
                gross_usd=Decimal("3000.00"),
                due_date=date(2027, 3, 15),
                payment_status="scheduled",
            ),
            Deal(
                deal_id="D6",
                brand="DraftBrand",
                channel="YouTube Integration",
                deliverable="Pending",
                gross_usd=Decimal("5000.00"),
                due_date=date(2027, 2, 1),
                payment_status="draft",
            ),
        ]
        report = audit_deals(deals, as_of=as_of, tax_reserve_pct=Decimal("0.25"))
        self.assertEqual(report.collected_usd, Decimal("4000.00"))
        self.assertEqual(report.tax_reserve_usd, Decimal("1000.00"))
        self.assertEqual(report.net_take_home_usd, Decimal("3000.00"))
        self.assertEqual(report.overdue_usd, Decimal("2000.00"))
        self.assertEqual(report.accrued_late_fees_usd, Decimal("100.00"))
        self.assertEqual(report.outstanding_usd, Decimal("9000.00"))
        self.assertEqual(report.total_collectible_with_fees_usd, Decimal("9100.00"))
        bucket_map = {b.label: b.total_expected_usd for b in report.forecast_buckets}
        self.assertEqual(bucket_map["Overdue (Collect Now)"], Decimal("2100.00"))
        self.assertEqual(bucket_map["Next 30 Days (D0-D30)"], Decimal("1500.00"))
        self.assertEqual(bucket_map["Days 31-60 (D31-D60)"], Decimal("2500.00"))
        self.assertEqual(bucket_map["Days 61-90 (D61-D90)"], Decimal("3000.00"))


if __name__ == "__main__":
    unittest.main()
