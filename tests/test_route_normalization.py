from __future__ import annotations

import unittest

from src.reviewer.route_normalization import FINAL_ROUTES, normalize_route, normalize_row_route


class RouteNormalizationTests(unittest.TestCase):
    def test_legacy_routes_map_to_final_labels(self) -> None:
        self.assertEqual(normalize_route("tier3_contract_only"), "public_gap_only")
        self.assertEqual(normalize_route("confirmed_public_record_gap"), "public_gap_only")
        self.assertEqual(normalize_route("confirmed_benign_explanation"), "benign_explanation_confirmed")
        self.assertEqual(normalize_route("deeper_research_needed"), "agency_file_needed_not_publicly_confirmable")
        self.assertEqual(normalize_route("public_source_followup_benign_support_present"), "benign_explanation_confirmed")

    def test_high_route_preserves_hardened_gate(self) -> None:
        self.assertEqual(
            normalize_route("procurement_integrity_review_candidate", score=90, official_sources=2, independent_factors=4),
            "high_public_record_concern",
        )
        self.assertEqual(
            normalize_route("procurement_integrity_review_candidate", score=90, official_sources=0, independent_factors=4),
            "public_gap_only",
        )

    def test_row_normalization_returns_final_route(self) -> None:
        route = normalize_row_route({"freshness_route": "agency_file_needed", "freshness_overlay_score": "65", "official_or_quasi_source_count": "1"})
        self.assertIn(route, FINAL_ROUTES)
        self.assertEqual(route, "agency_file_needed_not_publicly_confirmable")


if __name__ == "__main__":
    unittest.main()
