"""CLI integration tests for brandcash subcommands and exit codes."""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from brandcash.cli import main


class TestBrandcashCLI(unittest.TestCase):
    def _run_cli(self, argv: list[str]) -> tuple[int, str, str]:
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_init_sample_and_audit_formats(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "deals.csv"
            md_out = Path(tmp) / "report.md"
            json_out = Path(tmp) / "report.json"

            code, stdout, _ = self._run_cli(["init-sample", "--out", str(csv_path), "--format", "csv"])
            self.assertEqual(code, 0)
            self.assertIn("20 sample brand deals", stdout)

            code, _, _ = self._run_cli(
                ["audit", str(csv_path), "--as-of", "2026-12-26", "--format", "md", "--out", str(md_out)]
            )
            self.assertEqual(code, 0)
            self.assertIn("NordicAudio Labs", md_out.read_text(encoding="utf-8"))

            code, _, _ = self._run_cli(
                ["audit", str(csv_path), "--as-of", "2026-12-26", "--format", "json", "--out", str(json_out)]
            )
            self.assertEqual(code, 0)
            parsed = json.loads(json_out.read_text(encoding="utf-8"))
            self.assertEqual(parsed["summary"]["overdue_count"], 4)

    def test_fail_closed_exit_codes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            json_path = Path(tmp) / "deals.json"
            self._run_cli(["init-sample", "--out", str(json_path), "--format", "json"])

            code_overdue, _, _ = self._run_cli(
                ["audit", str(json_path), "--as-of", "2026-12-26", "--fail-on-overdue"]
            )
            self.assertEqual(code_overdue, 2)

            code_rights, _, _ = self._run_cli(
                ["rights", str(json_path), "--as-of", "2026-12-26", "--fail-on-expired"]
            )
            self.assertEqual(code_rights, 3)

    def test_late_fee_and_forecast_and_self_test(self) -> None:
        code, stdout, _ = self._run_cli(
            [
                "late-fee",
                "--amount",
                "7225",
                "--due",
                "2026-11-04",
                "--as-of",
                "2026-12-26",
                "--mode",
                "compound_monthly",
                "--rate",
                "0.05",
                "--json",
            ]
        )
        self.assertEqual(code, 0)
        fee_data = json.loads(stdout)
        self.assertEqual(fee_data["capped_late_fee_usd"], "740.56")

        code_st, stdout_st, _ = self._run_cli(["self-test"])
        self.assertEqual(code_st, 0)
        st_data = json.loads(stdout_st)
        self.assertTrue(st_data["ok"])
        self.assertEqual(st_data["deals_verified"], 20)

    def test_missing_file_returns_nonzero_cleanly(self) -> None:
        code, _, stderr = self._run_cli(["audit", "/tmp/definitely_missing_ledger_999.csv"])
        self.assertEqual(code, 1)
        self.assertIn("brandcash error", stderr)


if __name__ == "__main__":
    unittest.main()
