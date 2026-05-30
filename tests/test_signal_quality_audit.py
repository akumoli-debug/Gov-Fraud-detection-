from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from src.reviewer.signal_quality_audit import classify_signal, write_signal_quality_audit


class SignalQualityAuditTests(unittest.TestCase):
    def test_required_examples_classify_correctly(self) -> None:
        self.assertEqual(
            classify_signal("J&A says prior same-service experience but USAspending/FFATA shows none"),
            ("direct_public_contradiction", "yes"),
        )
        self.assertEqual(
            classify_signal("state registration inactive during performance"),
            ("direct_public_contradiction", "yes"),
        )
        self.assertEqual(
            classify_signal("first federal contract over $10M"),
            ("vendor_freshness_asymmetry", "only_with_other_factors"),
        )
        self.assertEqual(
            classify_signal("sole-source/no-bid"),
            ("official_process_irregularity", "only_with_other_factors"),
        )
        self.assertEqual(
            classify_signal("price outlier"),
            ("procurement_metadata_anomaly", "only_with_other_factors"),
        )
        self.assertEqual(classify_signal("no website"), ("generic_absence", "no"))
        self.assertEqual(classify_signal("LinkedIn headcount low"), ("generic_absence", "no"))

    def test_writer_creates_header_for_empty_audit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "audit.csv"
            write_signal_quality_audit(path, [])
            self.assertTrue(path.exists())
            self.assertIn("signal_class", path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
