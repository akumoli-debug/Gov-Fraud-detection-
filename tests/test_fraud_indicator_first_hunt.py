from __future__ import annotations

import csv
import json
import tempfile
import unittest
from pathlib import Path

from src.reviewer.fraud_indicator_scoring import score_indicator_candidate
from src.reviewer.fraud_typology_queues import build_typology_queues, queue_candidate
from src.reviewer.latent_signal_extractors import normalize_universe_row
from workflows.run_fraud_indicator_first_hunt import main as workflow_main


def candidate(**overrides: object) -> dict[str, object]:
    row: dict[str, object] = {
        "candidate_id": "indicator-test-1",
        "candidate_type": "prime_award",
        "recipient_or_prime": "INDICATOR TEST LLC",
        "subawardee": "",
        "piid": "70TEST25C00000001",
        "contract_award_unique_key": "CONT_AWD_70TEST25C00000001_7001_-NONE-_-NONE-",
        "amount_at_issue": "25000000",
        "amount_at_issue_source": "current_total_value_of_award",
        "amount_reconciliation_status": "ok",
        "dhs_component": "U.S. Customs and Border Protection",
        "award_description": "Specialized border technology support services",
        "naics": "541519",
        "psc": "DA01",
        "award_date": "2025-01-01",
        "extent_competed": "NOT COMPETED",
        "solicitation_procedures": "ONLY ONE SOURCE",
        "set_aside": "",
        "number_of_offers": "1",
        "subaward_amount": "",
        "same_award_prime_total": "25000000",
        "recipient_uei": "UEI123",
        "prime_uei": "",
        "subawardee_uei": "",
        "source_file": "fixture.csv",
        "raw_candidate_type": "prime_award",
        "_raw": {},
    }
    row.update(overrides)
    return row


def factor(name: str, typology: str = "state_registration_contradiction", points: int = 30, official: bool = True, gap_only: bool = False, hard: bool = False) -> dict[str, object]:
    return {
        "typology": typology,
        "factor": name,
        "score_delta": points,
        "evidence": f"{name} evidence",
        "source_reference": "https://sam.gov/example",
        "official_or_quasi": official,
        "hard_public_contradiction": hard,
        "gap_only": gap_only,
        "thin_footprint_only": gap_only,
    }


class FraudIndicatorFirstHuntTests(unittest.TestCase):
    def test_setaside_queue_requires_contradiction_or_public_gap_not_missing_alone(self) -> None:
        c = candidate(set_aside="8(a)", _raw={"sba_dsbs_status": "OHA size protest record says other than small"})
        hit = queue_candidate(c, [], [], {})
        self.assertIsNotNone(hit)
        self.assertIn("false_certification_or_setaside_mismatch", hit["typologies"])
        self.assertTrue(any(f["factor"] == "set_aside_or_sba_eligibility_contradiction" for f in hit["concern_factors"]))

        plain = queue_candidate(candidate(set_aside="8(a)", _raw={}), [], [], {})
        self.assertIsNone(plain)

    def test_state_registration_hard_public_contradiction_is_high_priority(self) -> None:
        c = candidate(_raw={"state_registration_status": "revoked", "state_registry_url": "https://state.example/entity"})
        hit = queue_candidate(c, [], [], {})
        self.assertIsNotNone(hit)
        factors = hit["concern_factors"]
        self.assertEqual(factors[0]["typology"], "state_registration_contradiction")
        self.assertTrue(factors[0]["hard_public_contradiction"])

    def test_pass_through_queue_uses_subaward_amount_not_entity_aggregate(self) -> None:
        c = candidate(
            candidate_type="relationship_subaward",
            recipient_or_prime="PRIME LLC",
            subawardee="SPECIALIST LLC",
            amount_at_issue="1500000",
            amount_at_issue_source="subaward_amount",
            subaward_amount="1500000",
            same_award_prime_total="2000000",
            _raw={"flags_fired": "pass_through_review_flag; prime_thin_history_subcontracts_core_work"},
        )
        hit = queue_candidate(c, [], [], {})
        self.assertIsNotNone(hit)
        self.assertIn("pass_through_or_subcontracting_mismatch", hit["typologies"])
        evidence = " ".join(f["evidence"] for f in hit["concern_factors"])
        self.assertIn("subaward_amount $1,500,000.00", evidence)

    def test_no_official_source_caps_below_high(self) -> None:
        hit = {
            "typologies": ["state_registration_contradiction"],
            "primary_typology": "state_registration_contradiction",
            "concern_factors": [
                factor("one", official=False, points=35),
                factor("two", official=False, points=25),
                factor("three", official=False, points=25),
                factor("four", official=False, points=25),
            ],
        }
        score = score_indicator_candidate(candidate(), hit, {"benign_explanation_strength": "none", "supported_explanations": []}, [])
        self.assertLess(score["fraud_indicator_score"], 60)
        self.assertEqual(score["fraud_indicator_route"], "public_gap_only")

    def test_80_plus_gate_requires_four_factors_and_two_official_sources(self) -> None:
        hit = {
            "typologies": ["state_registration_contradiction", "pass_through_or_subcontracting_mismatch"],
            "primary_typology": "state_registration_contradiction",
            "concern_factors": [
                factor("hard", points=35, official=True, hard=True),
                factor("state", points=30, official=True),
                factor("pass", typology="pass_through_or_subcontracting_mismatch", points=25, official=True),
                factor("comp", typology="competition_modification_pattern", points=20, official=True),
            ],
        }
        score = score_indicator_candidate(candidate(), hit, {"benign_explanation_strength": "none", "supported_explanations": []}, [])
        self.assertGreaterEqual(score["fraud_indicator_score"], 80)
        self.assertEqual(score["fraud_indicator_route"], "high_public_record_concern")

        insufficient = dict(hit)
        insufficient["concern_factors"] = hit["concern_factors"][:3]
        capped = score_indicator_candidate(candidate(), insufficient, {"benign_explanation_strength": "none", "supported_explanations": []}, [])
        self.assertLess(capped["fraud_indicator_score"], 80)

    def test_strong_benign_explanation_downgrades(self) -> None:
        hit = {
            "typologies": ["competition_modification_pattern"],
            "primary_typology": "competition_modification_pattern",
            "concern_factors": [factor("comp", typology="competition_modification_pattern", points=80, official=True)],
        }
        score = score_indicator_candidate(
            candidate(set_aside="8(a) sole source tribal"),
            hit,
            {"benign_explanation_strength": "strong", "supported_explanations": ["8(a)", "Tribal 8(a)"], "benign_explanation_summary": "8(a); Tribal 8(a)"},
            [],
        )
        self.assertEqual(score["fraud_indicator_route"], "benign_explanation_confirmed")
        self.assertLess(score["fraud_indicator_score"], 40)

    def test_build_typology_queues_groups_candidates(self) -> None:
        rows = [
            candidate(candidate_id="state-1", _raw={"state_registration_status": "inactive"}),
            candidate(candidate_id="plain-1", recipient_or_prime="PLAIN LLC", piid="70TEST25C2"),
        ]
        queues = build_typology_queues(rows, {}, [])
        self.assertIn("state-1", queues)
        self.assertNotIn("plain-1", queues)

    def test_prior_latent_rows_preserve_recipient_or_prime(self) -> None:
        row = normalize_universe_row(
            {
                "candidate_id": "latent-existing-1",
                "candidate_type": "prime_award",
                "recipient_or_prime": "EXISTING LATENT LLC",
                "entity": "EXISTING LATENT LLC",
                "dhs_component": "U.S. Customs and Border Protection",
                "amount_at_issue": "2500000",
                "amount_reconciliation_status": "ok",
                "piid": "70LATENT25C1",
            },
            "latent.csv",
            1_000_000,
        )
        self.assertIsNotNone(row)
        self.assertEqual(row["recipient_or_prime"], "EXISTING LATENT LLC")

    def test_award_level_queues_skip_entity_aggregate_rows(self) -> None:
        entity = candidate(
            candidate_id="entity-aggregate-1",
            candidate_type="entity_profile",
            piid="",
            contract_award_unique_key="",
            amount_at_issue="50000000",
            award_description="",
            extent_competed="NOT COMPETED",
        )
        hit = queue_candidate(entity, [], [], {"DA": [1_000_000, 2_000_000, 3_000_000, 4_000_000, 5_000_000, 6_000_000]})
        self.assertIsNone(hit)

    def test_workflow_writes_required_outputs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            input_csv = tmp_path / "candidates.csv"
            rows = [
                {
                    "candidate_id": "relationship-workflow-1",
                    "candidate_type": "relationship",
                    "prime_awardee_name": "PRIME LLC",
                    "subawardee_name": "SPECIALIST LLC",
                    "dhs_contract": "True",
                    "dhs_component": "Department Of Homeland Security",
                    "subaward_amount": "1500000",
                    "prime_award_total_for_matched_key": "2000000",
                    "amount_reconciliation_status": "ok",
                    "matched_prime_piid": "70WORK25C1",
                    "matched_prime_award_unique_key": "CONT_AWD_70WORK25C1_7001_-NONE-_-NONE-",
                    "flags_fired": "pass_through_review_flag; prime_thin_history_subcontracts_core_work",
                    "why_flagged_plain_english": "thin loaded prime history plus apparent core-work subcontracting",
                }
            ]
            with input_csv.open("w", newline="", encoding="utf-8") as fh:
                writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
                writer.writeheader()
                writer.writerows(rows)
            evidence = tmp_path / "evidence.jsonl"
            evidence.write_text(json.dumps({"candidate_id": "relationship-workflow-1", "evidence_items": []}) + "\n", encoding="utf-8")
            out = tmp_path / "out"
            rc = workflow_main(
                [
                    "--input-csv",
                    str(input_csv),
                    "--evidence-jsonl",
                    str(evidence),
                    "--known-public-adverse",
                    str(tmp_path / "missing_known.csv"),
                    "--raw-dir",
                    str(tmp_path / "raw"),
                    "--output-dir",
                    str(out),
                    "--top-n-per-typology",
                    "5",
                ]
            )
            self.assertEqual(rc, 0)
            self.assertTrue((out / "fraud_indicator_candidates_scored.csv").exists())
            self.assertTrue((out / "typology_queue_summary.csv").exists())
            self.assertTrue((out / "fraud_indicator_hunt_summary.md").exists())
            self.assertTrue((out / "comet_fraud_indicator_prompts.md").exists())
            self.assertTrue((out / "case_packets").exists())


if __name__ == "__main__":
    unittest.main()
