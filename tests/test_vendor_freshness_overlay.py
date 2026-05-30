from __future__ import annotations

import csv
import tempfile
import unittest
from pathlib import Path

from src.reviewer.award_history_features import award_history_features
from src.reviewer.procurement_asymmetry import build_procurement_asymmetry_features
from src.reviewer.vendor_freshness import build_vendor_freshness_features, score_freshness_overlay
from workflows.run_vendor_freshness_overlay import main as workflow_main


def candidate(**overrides: object) -> dict[str, object]:
    row: dict[str, object] = {
        "candidate_id": "fresh-1",
        "entity": "FRESH TEST LLC",
        "candidate_type": "prime_award",
        "primary_typology": "competition_modification_pattern",
        "typologies": "competition_modification_pattern",
        "piid": "70TEST25C00000001",
        "contract_award_unique_key": "CONT_AWD_70TEST25C00000001_7001_-NONE-_-NONE-",
        "amount_at_issue": "25000000",
        "amount_at_issue_source": "current_total_value_of_award",
        "amount_reconciliation_status": "ok",
        "dhs_component": "Department of Homeland Security",
        "award_description": "Medical health staffing support",
        "naics": "621999",
        "psc": "Q999",
        "award_date": "2025-04-01",
        "extent_competed": "NOT COMPETED",
        "solicitation_procedures": "ONLY ONE SOURCE",
        "set_aside": "",
        "number_of_offers": "1",
        "subaward_amount": "",
        "same_award_prime_total": "",
        "recipient_uei": "UEI123",
        "prime_uei": "",
        "subawardee": "",
        "subawardee_uei": "",
        "fraud_indicator_score": "30",
        "fraud_indicator_route": "public_gap_only",
        "positive_concern_factor_count": "1",
        "official_or_quasi_concern_factor_count": "0",
        "hard_public_contradiction_found": "False",
        "high_tier_requirements_met": "False",
        "known_public_adverse_case_found": "False",
        "negative_search_count": "0",
        "benign_explanation_strength": "none",
        "benign_explanation_summary": "No source-backed benign explanation found in loaded public evidence.",
        "score_reasons": "",
        "concern_factors_json": "[]",
        "source_file": "fixture.csv",
        "incorporation_date": "2025-02-15",
        "sam_registration_date": "2025-02-20",
    }
    row.update(overrides)
    return row


def prior_award(**overrides: object) -> dict[str, object]:
    row: dict[str, object] = {
        "recipient_name": "FRESH TEST LLC",
        "piid": "70OLD24C1",
        "current_total_value_of_award": "100000",
        "first_action_date": "2024-01-01",
        "awarding_agency_code": "070",
        "naics_code": "541511",
        "product_or_service_code": "D399",
        "extent_competed": "FULL AND OPEN COMPETITION",
    }
    row.update(overrides)
    return row


def write_csv(path: Path, rows: list[dict[str, object]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


class VendorFreshnessOverlayTests(unittest.TestCase):
    def test_award_history_detects_first_federal_and_prior_counts(self) -> None:
        c = candidate()
        rows = award_history_features([c], [])
        self.assertEqual(rows[0]["is_first_federal_award"], "yes")
        self.assertEqual(rows[0]["is_first_prime_award"], "yes")
        self.assertEqual(rows[0]["first_award_over_10m"], "yes")
        self.assertEqual(rows[0]["award_history_scope"], "loaded_dataset_only")
        self.assertEqual(rows[0]["first_federal_claim_confidence"], "low")
        self.assertEqual(rows[0]["possible_first_federal_award_unverified"], "yes")
        self.assertEqual(rows[0]["no_prior_awards_in_loaded_data"], "yes")

        rows_with_prior = award_history_features([c], [prior_award()])
        self.assertEqual(rows_with_prior[0]["is_first_federal_award"], "no")
        self.assertEqual(rows_with_prior[0]["possible_first_federal_award_unverified"], "no")
        self.assertEqual(rows_with_prior[0]["prior_award_count_total"], 1)
        self.assertEqual(rows_with_prior[0]["current_award_is_100x_prior_max"], "yes")

    def test_freshness_and_asymmetry_features(self) -> None:
        c = candidate()
        history = award_history_features([c], [])
        fresh = build_vendor_freshness_features([c], history)
        asym = build_procurement_asymmetry_features([c])
        self.assertEqual(fresh[0]["entity_age_bucket"], "under_90_days")
        self.assertEqual(asym[0]["sole_source_flag"], "yes")
        self.assertEqual(asym[0]["one_offer_flag"], "yes")
        self.assertEqual(asym[0]["no_bid_or_limited_competition_flag"], "yes")

    def test_newness_alone_is_capped_and_no_official_source_stays_below_elevated(self) -> None:
        c = candidate(extent_competed="FULL AND OPEN COMPETITION", solicitation_procedures="", number_of_offers="")
        history = award_history_features([c], [])
        fresh = build_vendor_freshness_features([c], history)
        asym = build_procurement_asymmetry_features([c])
        scored = score_freshness_overlay([c], fresh, history, asym, {}, {})
        self.assertLessEqual(scored[0]["freshness_overlay_score"], 59)
        self.assertEqual(scored[0]["freshness_route"], "public_gap_only")
        self.assertIn("no official/quasi-official contradiction max score 59", scored[0]["caps_applied"])

    def test_ja_experience_claim_intersection_can_route_when_official_sources_exist(self) -> None:
        c = candidate()
        history = award_history_features([c], [])
        fresh = build_vendor_freshness_features([c], history)
        asym = build_procurement_asymmetry_features([c])
        claims = {
            "fresh-1": [
                {"candidate_id": "fresh-1", "claim_type": "incumbent_vendor", "claim_text": "Vendor is incumbent."},
                {"candidate_id": "fresh-1", "claim_type": "prior_same_service_performance", "claim_text": "Vendor performed same service."},
            ]
        }
        contradictions = {
            "fresh-1": [
                {"candidate_id": "fresh-1", "contradiction_type": "incumbent_claim_conflicts_with_forecast_or_notice", "materiality": "high_if_same_scope_confirmed"},
                {"candidate_id": "fresh-1", "contradiction_type": "prior_performance_claim_not_publicly_correlated", "materiality": "medium"},
            ]
        }
        scored = score_freshness_overlay([c], fresh, history, asym, claims, contradictions)
        self.assertGreaterEqual(scored[0]["freshness_overlay_score"], 80)
        self.assertEqual(scored[0]["freshness_route"], "procurement_integrity_review_candidate")

    def test_workflow_writes_required_outputs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            candidates = tmp_path / "candidates.csv"
            raw_dir = tmp_path / "raw"
            raw_dir.mkdir()
            claims = tmp_path / "claims.csv"
            contradictions = tmp_path / "contradictions.csv"
            out = tmp_path / "out"
            write_csv(candidates, [candidate()])
            write_csv(raw_dir / "Contracts_PrimeTransactions_fixture.csv", [candidate()])
            write_csv(claims, [{"candidate_id": "fresh-1", "claim_type": "incumbent_vendor", "claim_text": "Vendor is incumbent.", "PIID": "70TEST25C00000001", "entity": "FRESH TEST LLC"}])
            write_csv(contradictions, [{"candidate_id": "fresh-1", "contradiction_type": "incumbent_claim_conflicts_with_forecast_or_notice", "materiality": "high", "source_quality": "official_document_vs_public_record"}])
            rc = workflow_main(
                [
                    "--candidates",
                    str(candidates),
                    "--raw-dir",
                    str(raw_dir),
                    "--justification-claims",
                    str(claims),
                    "--official-contradictions",
                    str(contradictions),
                    "--amount-reconciliation",
                    str(tmp_path / "missing.csv"),
                    "--output-dir",
                    str(out),
                    "--top-n",
                    "5",
                ]
            )
            self.assertEqual(rc, 0)
            for name in [
                "vendor_freshness_features.csv",
                "procurement_asymmetry_features.csv",
                "award_history_features.csv",
                "freshness_scored_candidates.csv",
                "high_priority_freshness_intersections.csv",
                "vendor_freshness_summary.md",
                "comet_freshness_prompts.md",
            ]:
                self.assertTrue((out / name).exists(), name)
            self.assertTrue(list((out / "case_packets").glob("*.md")))


if __name__ == "__main__":
    unittest.main()
