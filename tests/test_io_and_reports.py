"""Unit tests for CSV/JSON ledger loading and Markdown/JSON/CSV report generation."""

from __future__ import annotations

import csv
import io
import json
import tempfile
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path

from brandcash.calculator import audit_deals
from brandcash.models import load_deals
from brandcash.reporters import to_csv, to_json, to_markdown, to_text_table
from brandcash.sample_data import sample_deals_csv, sample_deals_json


class TestLoadersAndReporters(unittest.TestCase):
    def test_csv_and_json_sample_ledgers_match_identically(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            csv_file = Path(tmp) / "deals.csv"
            json_file = Path(tmp) / "deals.json"
            csv_file.write_text(sample_deals_csv(), encoding="utf-8")
            json_file.write_text(sample_deals_json(), encoding="utf-8")

            csv_deals = load_deals(csv_file)
            json_deals = load_deals(json_file)
            self.assertEqual(len(csv_deals), 20)
            self.assertEqual(len(json_deals), 20)

            r_csv = audit_deals(csv_deals, as_of=date(2026, 12, 26))
            r_json = audit_deals(json_deals, as_of=date(2026, 12, 26))
            self.assertEqual(r_csv.total_gross_usd, r_json.total_gross_usd)
            self.assertEqual(r_csv.total_net_usd, r_json.total_net_usd)
            self.assertEqual(r_csv.accrued_late_fees_usd, r_json.accrued_late_fees_usd)
            self.assertEqual(r_csv.overdue_count, 4)
            self.assertEqual(r_csv.rights_expired_count, 3)
            self.assertEqual(r_csv.rights_expiring_7d_count, 2)
            self.assertEqual(r_csv.rights_expiring_30d_count, 4)

    def test_report_exporters_produce_valid_outputs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            csv_file = Path(tmp) / "deals.csv"
            csv_file.write_text(sample_deals_csv(), encoding="utf-8")
            report = audit_deals(load_deals(csv_file), as_of=date(2026, 12, 26))

            json_out = json.loads(to_json(report))
            self.assertEqual(json_out["summary"]["total_deals"], 20)
            self.assertEqual(len(json_out["deals"]), 20)

            md_out = to_markdown(report)
            self.assertIn("# Creator Brand Deal Cashflow Audit (2026-12-26)", md_out)
            self.assertIn("NordicAudio Labs", md_out)
            self.assertIn("Usage Rights & Whitelisting Expiration Alerts", md_out)

            csv_out = to_csv(report.rows)
            parsed_rows = list(csv.DictReader(io.StringIO(csv_out)))
            self.assertEqual(len(parsed_rows), 20)
            self.assertEqual(parsed_rows[0]["deal_id"], "DEAL-001")
            self.assertEqual(parsed_rows[0]["computed_status"], "OVERDUE")

            table_out = to_text_table(report)
            self.assertIn("BRANDCASH CREATOR FINANCE AUDIT", table_out)
            self.assertIn("90-DAY CASHFLOW FORECAST", table_out)

    def test_invalid_inputs_fail_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad_csv = Path(tmp) / "bad.csv"
            bad_csv.write_text("deal_id,brand,gross_usd\nD1,Acme,-50\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                load_deals(bad_csv)

            bad_ext = Path(tmp) / "bad.txt"
            bad_ext.write_text("hello", encoding="utf-8")
            with self.assertRaises(ValueError):
                load_deals(bad_ext)

            with self.assertRaises(FileNotFoundError):
                load_deals(Path(tmp) / "missing.csv")


if __name__ == "__main__":
    unittest.main()
