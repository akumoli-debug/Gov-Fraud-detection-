from __future__ import annotations

import csv
import tempfile
import unittest
from pathlib import Path

from src.reviewer.golden_case_calibration import ROUTE_RANK, evaluate_fixture, load_fixture, run_calibration
from workflows.run_golden_case_calibration import main as workflow_main


FIXTURE = Path(__file__).resolve().parent / "fixtures" / "ardent_style_case.json"


class GoldenCaseCalibrationTests(unittest.TestCase):
    def test_ardent_style_fixture_routes_to_review_eligible_queue(self) -> None:
        result = evaluate_fixture(load_fixture(FIXTURE))
        final = result["final_row"]
        classes = {row["signal_class"] for row in result["signal_audit"]}

        self.assertIn("direct_public_contradiction", classes)
        self.assertIn("official_process_irregularity", classes)
        self.assertIn("regulated_capability_gap", classes)
        self.assertIn("vendor_freshness_asymmetry", classes)
        self.assertIn("generic_absence", classes)
        self.assertTrue(
            all(
                row["can_independently_support_elevation"] == "no"
                for row in result["signal_audit"]
                if row["signal_class"] == "generic_absence"
            )
        )
        self.assertNotEqual(final["final_route"], "public_gap_only")
        self.assertNotEqual(final["final_route"], "benign_explanation_confirmed")
        self.assertGreaterEqual(ROUTE_RANK[final["final_route"]], ROUTE_RANK["agency_file_needed_not_publicly_confirmable"])
        self.assertGreaterEqual(ROUTE_RANK[final["final_route"]], ROUTE_RANK["elevated_public_record_concern"])

    def test_workflow_writes_report_and_scorecard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "calibration"
            workflow_main(["--fixture", str(FIXTURE), "--output-dir", str(out)])
            report = out / "ardent_style_calibration_report.md"
            scorecard = out / "ardent_style_calibration_scorecard.csv"
            self.assertTrue(report.exists())
            self.assertTrue(scorecard.exists())
            text = report.read_text(encoding="utf-8")
            self.assertIn("Would the v1 core pipeline catch an Ardent-style case?", text)
            self.assertIn("Public-source procurement-integrity triage only", text)
            with scorecard.open(newline="", encoding="utf-8") as fh:
                rows = list(csv.DictReader(fh))
            self.assertTrue(rows)
            self.assertTrue(all(row["status"] == "pass" for row in rows), rows)

    def test_run_calibration_returns_caught_result(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            result = run_calibration(FIXTURE, Path(tmp))
            self.assertTrue(result["caught"])
            self.assertGreaterEqual(int(result["final_row"]["final_score"]), 60)


if __name__ == "__main__":
    unittest.main()
