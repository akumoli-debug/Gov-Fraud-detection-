from __future__ import annotations

import unittest

from src.reviewer.score_normalization import bounded_score_for_gate, normalize_score


class ScoreNormalizationTests(unittest.TestCase):
    def test_caps_raw_score_at_100_for_high_gate(self) -> None:
        score = normalize_score(
            345,
            route="high_public_record_concern",
            official_sources=7,
            hard_contradictions=3,
            independent_factors=19,
        )
        self.assertEqual(score.raw_signal_score, 345)
        self.assertEqual(score.final_score_0_100, 100)
        self.assertEqual(score.gate_status, "high_gate_satisfied")

    def test_public_gap_is_capped_below_elevated(self) -> None:
        score = normalize_score(220, route="public_gap_only", official_sources=0, independent_factors=6)
        self.assertEqual(score.raw_signal_score, 220)
        self.assertEqual(score.final_score_0_100, 59)
        self.assertIn("without a source-backed contradiction", score.route_explanation)

    def test_benign_explanation_is_capped(self) -> None:
        score = normalize_score(95, route="benign_explanation_confirmed", strong_benign=True, official_sources=2)
        self.assertEqual(score.final_score_0_100, 39)
        self.assertEqual(score.gate_status, "benign_explanation_confirmed")

    def test_elevated_requires_official_evidence(self) -> None:
        score = normalize_score(75, route="elevated_public_record_concern", official_sources=0)
        self.assertEqual(score.final_score_0_100, 59)
        self.assertEqual(score.gate_status, "elevated_gate_not_satisfied")

    def test_agency_file_can_exist_below_60_with_unresolved_potential(self) -> None:
        score = normalize_score(55, route="agency_file_needed_not_publicly_confirmable", official_sources=1)
        self.assertEqual(score.final_score_0_100, 55)
        self.assertEqual(score.gate_status, "agency_file_needed_public_incomplete")

    def test_gate_score_helper_is_bounded(self) -> None:
        self.assertEqual(bounded_score_for_gate(345), 100)
        self.assertEqual(bounded_score_for_gate(-5), 0)


if __name__ == "__main__":
    unittest.main()
