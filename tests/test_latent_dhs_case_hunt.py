from __future__ import annotations

import csv
import tempfile
import unittest
from pathlib import Path

from src.reviewer.benign_explanation_tests import test_benign_explanations
from src.reviewer.latent_case_packets import latent_forbidden_hits, render_latent_case_packet
from src.reviewer.latent_case_scoring import score_latent_candidate
from src.reviewer.latent_signal_extractors import (
    adverse_match,
    build_network_counts,
    build_universe,
    extract_latent_signals,
)
from workflows.run_latent_dhs_case_hunt import negative_search_row


def candidate(**overrides: object) -> dict[str, object]:
    row: dict[str, object] = {
        "candidate_id": "latent-test-001",
        "candidate_type": "prime_award",
        "recipient_or_prime": "ACME DHS SERVICES LLC",
        "subawardee": "",
        "piid": "70TEST25C00000001",
        "contract_award_unique_key": "CONT_AWD_70TEST25C00000001_7001_-NONE-_-NONE-",
        "amount_at_issue": "25000000",
        "amount_at_issue_source": "prime_award_value",
        "amount_reconciliation_status": "ok",
        "dhs_component": "U.S. Customs and Border Protection",
        "award_description": "Border technology support services",
        "naics": "541519",
        "psc": "DA01",
        "award_date": "2025-01-01",
        "extent_competed": "NOT COMPETED",
        "solicitation_procedures": "ONLY ONE SOURCE",
        "set_aside": "",
        "number_of_offers": "1",
        "subaward_amount": "",
        "same_award_prime_total": "25000000",
        "recipient_uei": "UEI123456789",
        "prime_uei": "",
        "subawardee_uei": "",
        "source_file": "fixture.csv",
        "raw_candidate_type": "prime_award",
        "_raw": {},
    }
    row.update(overrides)
    return row


def concern(name: str, delta: int = 30, official: bool = True, gap_only: bool = False) -> dict[str, object]:
    return {
        "factor": name,
        "score_delta": delta,
        "source_family": "fixture",
        "evidence": f"{name} evidence",
        "source_reference": "fixture",
        "confidence": "high",
        "official_or_quasi": official,
        "gap_only": gap_only,
        "thin_footprint_only": gap_only,
    }


class LatentDhsCaseHuntTests(unittest.TestCase):
    def test_known_public_adverse_cases_are_excluded(self) -> None:
        match = adverse_match(
            candidate(recipient_or_prime="Known Case LLC", piid="70ABC"),
            [{"entity_name": "Known Case LLC", "source_url": "https://www.justice.gov/example", "adverse_source_type": "doj_public_case"}],
        )
        self.assertIsNotNone(match)
        self.assertIn("known public adverse", match["match_reason"])

    def test_relationship_candidates_use_subaward_amount(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "candidates.csv"
            rows = [
                {
                    "candidate_id": "relationship-1",
                    "candidate_type": "relationship",
                    "prime_awardee_name": "PRIME LLC",
                    "subawardee_name": "SUB LLC",
                    "dhs_contract": "True",
                    "dhs_component": "Department Of Homeland Security",
                    "subaward_amount": "1500000",
                    "best_award_amount": "9000000",
                    "amount_reconciliation_status": "ok",
                    "matched_prime_piid": "70REL25C1",
                    "matched_prime_award_unique_key": "CONT_AWD_70REL25C1_7001_-NONE-_-NONE-",
                }
            ]
            with path.open("w", newline="") as fh:
                writer = csv.DictWriter(fh, fieldnames=rows[0].keys())
                writer.writeheader()
                writer.writerows(rows)
            universe = build_universe([path], Path(tmp) / "raw", 1_000_000)
        self.assertEqual(len(universe), 1)
        self.assertEqual(universe[0]["candidate_type"], "relationship_subaward")
        self.assertEqual(float(universe[0]["amount_at_issue"]), 1_500_000)
        self.assertEqual(universe[0]["amount_at_issue_source"], "subaward_amount")

    def test_missing_evidence_alone_capped_below_high_concern(self) -> None:
        signals = {
            "clean_amount_provenance": True,
            "amount_is_not_entity_aggregate": True,
            "amount_over_1m": True,
            "concern_factors": [concern("no_website", 25, False, True), concern("no_capability", 25, False, True), concern("no_jobs", 25, False, True)],
            "public_evidence_summary": {},
        }
        scored = score_latent_candidate(candidate(), signals, {"benign_explanation_strength": "none", "supported_explanations": []})
        self.assertLess(scored["latent_public_record_concern_score"], 80)
        self.assertEqual(scored["latent_public_record_concern_tier"], "latent_tier3_public_gap_only")

    def test_80_plus_requires_four_independent_factors_and_clean_linkage(self) -> None:
        high_signals = {
            "clean_amount_provenance": True,
            "amount_is_not_entity_aggregate": True,
            "amount_over_1m": True,
            "concern_factors": [
                concern("official_public_record_contradiction", 30, True),
                concern("state_registration_timing_issue", 25, True),
                concern("sole_source_or_one_offer", 20, True),
                concern("large_subaward_with_capability_gap", 15, True),
                concern("vague_description_high_amount", 15, True),
                concern("no_website_capability_or_past_performance", 15, False),
            ],
            "public_evidence_summary": {},
        }
        scored = score_latent_candidate(candidate(), high_signals, {"benign_explanation_strength": "none", "supported_explanations": []})
        self.assertGreaterEqual(scored["latent_public_record_concern_score"], 80)
        self.assertEqual(scored["latent_public_record_concern_tier"], "latent_tier1_high_public_record_concern")

        insufficient = dict(high_signals)
        insufficient["concern_factors"] = high_signals["concern_factors"][:3]
        capped = score_latent_candidate(candidate(), insufficient, {"benign_explanation_strength": "none", "supported_explanations": []})
        self.assertLess(capped["latent_public_record_concern_score"], 80)

        no_clean_link = dict(high_signals)
        no_clean_link["clean_amount_provenance"] = False
        capped_linkage = score_latent_candidate(candidate(), no_clean_link, {"benign_explanation_strength": "none", "supported_explanations": []})
        self.assertLess(capped_linkage["latent_public_record_concern_score"], 80)

    def test_strong_benign_explanation_downgrades(self) -> None:
        benign = test_benign_explanations(candidate(set_aside="8(a) sole source Tribal"), [])
        signals = {
            "clean_amount_provenance": True,
            "amount_is_not_entity_aggregate": True,
            "amount_over_1m": True,
            "concern_factors": [
                concern("official_public_record_contradiction", 30, True),
                concern("state_registration_timing_issue", 25, True),
                concern("sole_source_or_one_offer", 20, True),
                concern("vague_description_high_amount", 15, True),
                concern("no_website_capability_or_past_performance", 15, False),
            ],
            "public_evidence_summary": {},
        }
        scored = score_latent_candidate(candidate(), signals, benign)
        self.assertEqual(scored["latent_public_record_concern_tier"], "downgrade_benign_explanation_supported")
        self.assertLess(scored["latent_public_record_concern_score"], 80)

    def test_source_api_failure_does_not_raise_score(self) -> None:
        evidence = [
            {
                "evidence_items": [
                    {
                        "claim_type": "source_failure",
                        "source_quality": "official",
                        "raises_public_concern": True,
                        "finding": "API timeout.",
                    }
                ]
            }
        ]
        signals = extract_latent_signals(candidate(), evidence, build_network_counts([candidate()]))
        self.assertFalse(any(f["factor"] == "source_failure" for f in signals["concern_factors"]))

    def test_no_public_adverse_case_is_negative_search_not_safety(self) -> None:
        row = negative_search_row(candidate(), [{"negative_searches_completed": [{"query": "x justice", "result": "no_relevant_hits"}]}])
        self.assertIn("no public adverse case found", row["basis"])
        self.assertIn("do not resolve the underlying procurement questions", row["negative_search_limitation"])

    def test_case_packet_does_not_use_forbidden_finding_language(self) -> None:
        packet = render_latent_case_packet(
            {
                "entity": "ACME DHS SERVICES LLC",
                "dhs_component": "Federal Emergency Management Agency",
                "piid": "70TEST25C00000001",
                "amount_at_issue": "2500000",
                "candidate_type": "prime_award",
                "award_description": "Emergency logistics support",
                "concern_factors": [concern("sole_source_or_one_offer", 20, True)],
                "benign_test_rows": [{"explanation": "8(a)", "support_found": "no", "unresolved": "yes", "evidence": "No support found."}],
                "recommended_next_step": "public_source_followup",
            }
        )
        self.assertEqual(latent_forbidden_hits(packet), [])
        self.assertIn("not an allegation", packet)


if __name__ == "__main__":
    unittest.main()
