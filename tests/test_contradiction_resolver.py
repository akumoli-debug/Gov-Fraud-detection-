from __future__ import annotations

import csv
import json
import tempfile
import unittest
from pathlib import Path

from src.reviewer.contradiction_resolver import run_resolver
from src.reviewer.source_quality_audit import audit_rows, classify_factor
from src.reviewer.typology_intersections import build_intersections, price_only
from workflows.run_contradiction_resolver import main as workflow_main


def factor(
    name: str,
    typology: str,
    source: str,
    evidence: str = "fixture evidence",
    official: bool = True,
    hard: bool = False,
    gap_only: bool = False,
) -> dict[str, object]:
    return {
        "typology": typology,
        "factor": name,
        "score_delta": 20,
        "evidence": evidence,
        "source_reference": source,
        "official_or_quasi": official,
        "hard_public_contradiction": hard,
        "gap_only": gap_only,
        "thin_footprint_only": gap_only,
    }


def candidate(**overrides: object) -> dict[str, object]:
    row: dict[str, object] = {
        "candidate_id": "resolver-1",
        "entity": "RESOLVER TEST LLC",
        "candidate_type": "prime_award",
        "primary_typology": "competition_modification_pattern",
        "typologies": "competition_modification_pattern",
        "piid": "70TEST25C00000001",
        "contract_award_unique_key": "CONT_AWD_70TEST25C00000001_7001_-NONE-_-NONE-",
        "amount_at_issue": "2500000",
        "amount_at_issue_source": "current_total_value_of_award",
        "amount_reconciliation_status": "ok",
        "dhs_component": "Department of Homeland Security",
        "award_description": "Fixture work",
        "naics": "541519",
        "psc": "DA01",
        "award_date": "2025-01-01",
        "extent_competed": "NOT COMPETED",
        "solicitation_procedures": "ONLY ONE SOURCE",
        "set_aside": "",
        "number_of_offers": "1",
        "subaward_amount": "",
        "same_award_prime_total": "2500000",
        "recipient_uei": "UEI123",
        "prime_uei": "",
        "subawardee": "",
        "subawardee_uei": "",
        "fraud_indicator_score": "30",
        "fraud_indicator_route": "public_gap_only",
        "positive_concern_factor_count": "1",
        "official_or_quasi_concern_factor_count": "1",
        "hard_public_contradiction_found": "False",
        "high_tier_requirements_met": "False",
        "known_public_adverse_case_found": "False",
        "negative_search_count": "0",
        "benign_explanation_strength": "none",
        "benign_explanation_summary": "No source-backed benign explanation found in loaded public evidence.",
        "score_reasons": "fixture",
        "concern_factors_json": "[]",
        "source_file": "fixture.csv",
    }
    row.update(overrides)
    return row


def write_csv(path: Path, rows: list[dict[str, object]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


class ContradictionResolverTests(unittest.TestCase):
    def test_procurement_metadata_does_not_count_as_concern_source(self) -> None:
        classified = classify_factor(
            factor(
                "limited_competition_vague_high_value_scope",
                "competition_modification_pattern",
                "USASpending/FPDS award metadata",
            )
        )
        self.assertEqual(classified["source_quality_category"], "official_procurement_metadata")
        self.assertFalse(classified["counts_as_concern_source"])
        self.assertTrue(classified["is_procurement_metadata_only"])

    def test_negative_or_no_match_search_is_not_concern_evidence(self) -> None:
        classified = classify_factor(
            factor(
                "state_registration_public_gap",
                "state_registration_contradiction",
                "SAM.gov search view",
                evidence="No active or inactive public entity record found in checked public view.",
            )
        )
        self.assertEqual(classified["source_quality_category"], "missing_or_unverified_source")
        self.assertFalse(classified["counts_as_concern_source"])
        self.assertFalse(classified["hard_public_contradiction_supported"])

    def test_official_inactive_status_can_support_hard_contradiction_review(self) -> None:
        classified = classify_factor(
            factor(
                "state_registration_inactive_during_award",
                "state_registration_contradiction",
                "https://state.example.gov/entity/123",
                evidence="State registry shows inactive status during the award period.",
                hard=True,
            )
        )
        self.assertEqual(classified["source_quality_category"], "official_concern_source")
        self.assertTrue(classified["counts_as_concern_source"])
        self.assertTrue(classified["hard_public_contradiction_supported"])

    def test_company_capability_source_is_context_not_concern_source(self) -> None:
        classified = classify_factor(
            factor(
                "public_capability_match",
                "naics_psc_capability_contradiction",
                "https://example-company.com/capabilities",
                evidence="Company capability statement describes relevant services.",
                official=False,
            )
        )
        self.assertEqual(classified["source_quality_category"], "company_capability_source")
        self.assertFalse(classified["counts_as_concern_source"])

    def test_intersections_separate_price_only_from_multi_typology(self) -> None:
        rows = [
            candidate(
                candidate_id="price-only",
                typologies="price_or_quantity_outlier",
                concern_factors_json=json.dumps(
                    [
                        factor(
                            "amount_outlier_plus_vague_scope",
                            "price_or_quantity_outlier",
                            "local comparable award universe",
                            gap_only=True,
                        )
                    ]
                ),
            ),
            candidate(
                candidate_id="multi",
                entity="MULTI LLC",
                typologies="pass_through_or_subcontracting_mismatch;competition_modification_pattern;price_or_quantity_outlier",
                concern_factors_json=json.dumps(
                    [
                        factor(
                            "large_subaward_or_workshare_mismatch",
                            "pass_through_or_subcontracting_mismatch",
                            "USASpending/FPDS award metadata",
                            gap_only=True,
                        )
                    ]
                ),
            ),
        ]
        audit = audit_rows(rows)
        intersections = build_intersections(rows, audit)
        self.assertEqual([row["candidate_id"] for row in price_only(rows)], ["price-only"])
        multi = next(row for row in intersections if row["candidate_id"] == "multi")
        self.assertEqual(multi["typology_count"], 3)
        self.assertEqual(multi["has_price_or_quantity_outlier"], "yes")

    def test_resolver_workflow_writes_required_outputs_and_deep_dives(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            input_csv = tmp_path / "indicator.csv"
            raw_csv = tmp_path / "raw.csv"
            out = tmp_path / "out"
            rows = [
                candidate(
                    candidate_id="state-1",
                    entity="STATE GAP LLC",
                    typologies="state_registration_contradiction",
                    primary_typology="state_registration_contradiction",
                    concern_factors_json=json.dumps(
                        [
                            factor(
                                "state_registration_public_gap",
                                "state_registration_contradiction",
                                "SAM.gov search view",
                                evidence="No public entity match found in checked public view.",
                                gap_only=True,
                            )
                        ]
                    ),
                ),
                candidate(
                    candidate_id="pass-1",
                    entity="SPECIALIST LLC",
                    candidate_type="relationship_subaward",
                    typologies="pass_through_or_subcontracting_mismatch",
                    primary_typology="pass_through_or_subcontracting_mismatch",
                    subawardee="SPECIALIST LLC",
                    subaward_amount="1500000",
                    same_award_prime_total="2000000",
                    amount_at_issue="1500000",
                    concern_factors_json=json.dumps(
                        [
                            factor(
                                "large_subaward_or_workshare_mismatch",
                                "pass_through_or_subcontracting_mismatch",
                                "USASpending/FPDS award metadata",
                                gap_only=True,
                            )
                        ]
                    ),
                ),
                candidate(
                    candidate_id="price-1",
                    entity="PRICE ONLY LLC",
                    typologies="price_or_quantity_outlier",
                    primary_typology="price_or_quantity_outlier",
                    concern_factors_json=json.dumps(
                        [
                            factor(
                                "amount_outlier_plus_vague_scope",
                                "price_or_quantity_outlier",
                                "local comparable award universe",
                                gap_only=True,
                            )
                        ]
                    ),
                ),
                candidate(
                    candidate_id="multi-1",
                    entity="MULTI SIGNAL LLC",
                    typologies="pass_through_or_subcontracting_mismatch;competition_modification_pattern;price_or_quantity_outlier",
                    primary_typology="pass_through_or_subcontracting_mismatch",
                    concern_factors_json=json.dumps(
                        [
                            factor(
                                "large_subaward_or_workshare_mismatch",
                                "pass_through_or_subcontracting_mismatch",
                                "USASpending/FPDS award metadata",
                                gap_only=True,
                            ),
                            factor(
                                "limited_competition_vague_high_value_scope",
                                "competition_modification_pattern",
                                "USASpending/FPDS award metadata",
                                gap_only=True,
                            ),
                        ]
                    ),
                ),
            ]
            write_csv(input_csv, rows)
            write_csv(
                raw_csv,
                [
                    {
                        "candidate_id": "pass-1",
                        "prime_awardee_name": "DELOITTE CONSULTING LLP",
                        "subawardee_name": "SPECIALIST LLC",
                        "prime_award_total_for_matched_key": "2000000",
                    }
                ],
            )

            result = run_resolver(input_csv, out, [raw_csv], 10)

            self.assertEqual(len(result["state_rows"]), 1)
            self.assertEqual(result["state_rows"][0]["resolver_assessment"], "metadata_or_no-match_gap_not_contradiction")
            self.assertEqual(len(result["pass_rows"]), 2)
            pass_row = next(row for row in result["pass_rows"] if row["candidate_id"] == "pass-1")
            self.assertEqual(pass_row["subaward_prime_ratio"], "75.00%")
            self.assertEqual(len(result["price_rows"]), 1)
            self.assertTrue((out / "source_quality_audit.csv").exists())
            self.assertTrue((out / "typology_intersections.csv").exists())
            self.assertTrue((out / "contradiction_priority_candidates.csv").exists())
            self.assertTrue((out / "price_outlier_only_candidates.csv").exists())
            self.assertTrue((out / "state_registration_deep_dive.csv").exists())
            self.assertTrue((out / "pass_through_deep_dive.csv").exists())
            self.assertTrue((out / "comet_contradiction_prompts.md").exists())
            self.assertTrue((out / "comet_contradiction_template.jsonl").exists())
            packet_names = [path.name for path in (out / "case_packets").glob("*.md")]
            self.assertFalse(any("PRICE_ONLY" in name for name in packet_names))
            template = (out / "comet_contradiction_template.jsonl").read_text(encoding="utf-8")
            self.assertNotIn("pass-1", template)

    def test_cli_entrypoint_runs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            input_csv = tmp_path / "indicator.csv"
            rows = [
                candidate(
                    candidate_id="state-cli",
                    entity="STATE CLI LLC",
                    typologies="state_registration_contradiction",
                    primary_typology="state_registration_contradiction",
                    concern_factors_json=json.dumps(
                        [
                            factor(
                                "state_registration_public_gap",
                                "state_registration_contradiction",
                                "SAM.gov search view",
                                evidence="No public entity match found in checked public view.",
                                gap_only=True,
                            )
                        ]
                    ),
                )
            ]
            write_csv(input_csv, rows)
            out = tmp_path / "out"
            rc = workflow_main(["--input", str(input_csv), "--output-dir", str(out), "--top-n", "5"])
            self.assertEqual(rc, 0)
            self.assertTrue((out / "contradiction_resolver_summary.md").exists())


if __name__ == "__main__":
    unittest.main()
