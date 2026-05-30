from __future__ import annotations

import csv
import json
import tempfile
import unittest
from pathlib import Path

from src.reviewer.latent_comet_adjudication import adjudicate_candidate, validate_evidence_row
from workflows.export_latent_comet_task_pack import main as export_main
from workflows.run_latent_comet_adjudication import main as adjudication_main


def base_candidate(**overrides: object) -> dict[str, object]:
    row: dict[str, object] = {
        "candidate_id": "latent-001",
        "diversified_rank": "1",
        "entity": "ACME DHS SERVICES LLC",
        "recipient_or_prime": "ACME DHS SERVICES LLC",
        "piid": "70TEST25C0001",
        "contract_award_unique_key": "CONT_AWD_70TEST25C0001_7001_-NONE-_-NONE-",
        "amount_at_issue": "25000000",
        "dhs_component": "U.S. Customs and Border Protection",
        "naics": "541330",
        "psc": "R425",
        "second_pass_public_record_concern_score": "64",
        "second_pass_route": "public_source_followup_benign_support_present",
        "benign_incumbent_score": "40",
        "benign_incumbent_reasons": "moderate local history",
    }
    row.update(overrides)
    return row


def source(**overrides: object) -> dict[str, object]:
    row: dict[str, object] = {
        "url": "https://sam.gov/example",
        "title": "SAM.gov Entity Record",
        "source_type": "official",
        "claim": "Official source supports the claim.",
        "supports": "neutral",
        "confidence": "high",
    }
    row.update(overrides)
    return row


def evidence(**overrides: object) -> dict[str, object]:
    row: dict[str, object] = {
        "candidate_id": "latent-001",
        "recipient_name": "ACME DHS SERVICES LLC",
        "piid": "70TEST25C0001",
        "amount": 25_000_000,
        "sources": [source()],
        "award_linkage_confirmed": True,
        "known_public_adverse_case_found": False,
        "capability_match": "unknown",
        "sam_or_registration_issue": None,
        "state_registration_issue": None,
        "required_license_issue": None,
        "thin_footprint_issue": None,
        "procurement_pattern_issue": None,
        "network_or_shared_address_issue": None,
        "benign_explanation": "",
        "unresolved_public_concern": "",
        "recommended_route": "agency_file_needed_not_publicly_confirmable",
    }
    row.update(overrides)
    return row


class LatentCometAdjudicationTests(unittest.TestCase):
    def test_rejects_evidence_rows_with_no_urls(self) -> None:
        errors = validate_evidence_row(evidence(sources=[source(url="")]))
        self.assertTrue(any("url" in error.lower() for error in errors))

    def test_company_only_sources_cannot_upgrade_concern(self) -> None:
        row = evidence(
            sources=[source(source_type="company", supports="concern", claim="Company page appears thin.")],
            recommended_route="elevated_public_record_concern",
        )
        errors = validate_evidence_row(row)
        self.assertTrue(any("official/quasi-official" in error for error in errors))

    def test_high_concern_requires_two_official_concern_sources(self) -> None:
        row = evidence(
            sources=[source(supports="concern", claim="Official contradiction.")],
            capability_match="contradiction",
            recommended_route="high_public_record_concern",
        )
        errors = validate_evidence_row(row)
        self.assertTrue(any("two official/quasi-official" in error for error in errors))

    def test_strong_benign_explanation_routes_to_benign_confirmed(self) -> None:
        row = evidence(
            sources=[source(source_type="official", supports="benign", claim="Official contract record shows incumbent specialized vendor past performance.")],
            capability_match="strong",
            benign_explanation="Official source supports incumbent specialized vendor explanation.",
            recommended_route="elevated_public_record_concern",
        )
        adjudicated = adjudicate_candidate(base_candidate(), row)
        self.assertEqual(adjudicated["adjudicated_route"], "benign_explanation_confirmed")
        self.assertLess(int(adjudicated["adjudicated_score"]), 60)

    def test_missing_or_thin_evidence_caps_to_public_gap_only(self) -> None:
        row = evidence(
            sources=[source(source_type="database", supports="neutral", claim="Award was found.")],
            capability_match="unknown",
            thin_footprint_issue=True,
            recommended_route="public_gap_only",
        )
        adjudicated = adjudicate_candidate(base_candidate(), row)
        self.assertLessEqual(int(adjudicated["adjudicated_score"]), 59)
        self.assertEqual(adjudicated["adjudicated_route"], "public_gap_only")

    def test_elevated_requires_source_backed_official_concern(self) -> None:
        row = evidence(
            sources=[
                source(supports="concern", claim="Official record shows registration issue."),
                source(source_type="database", supports="neutral", claim="Award linkage confirmed."),
            ],
            sam_or_registration_issue=True,
            procurement_pattern_issue=True,
            recommended_route="elevated_public_record_concern",
        )
        adjudicated = adjudicate_candidate(base_candidate(), row)
        self.assertEqual(adjudicated["adjudicated_route"], "elevated_public_record_concern")
        self.assertGreaterEqual(int(adjudicated["adjudicated_score"]), 60)

    def test_80_plus_gate_requires_four_factors_and_two_official_sources(self) -> None:
        row = evidence(
            sources=[
                source(supports="concern", claim="Official hard contradiction."),
                source(url="https://gao.gov/example", title="GAO Record", source_type="quasi_official", supports="concern", claim="Official registration issue."),
            ],
            capability_match="contradiction",
            sam_or_registration_issue=True,
            state_registration_issue=True,
            required_license_issue=True,
            procurement_pattern_issue=True,
            unresolved_public_concern="Multiple official concern sources.",
            recommended_route="high_public_record_concern",
        )
        adjudicated = adjudicate_candidate(base_candidate(), row)
        self.assertEqual(adjudicated["adjudicated_route"], "high_public_record_concern")
        self.assertEqual(adjudicated["crossed_80"], "yes")

    def test_export_and_missing_filled_adjudication_stop(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            diversified = tmp_path / "diversified.csv"
            rows = [base_candidate()]
            with diversified.open("w", newline="", encoding="utf-8") as fh:
                writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
                writer.writeheader()
                writer.writerows(rows)

            rc = export_main(["--diversified", str(diversified), "--output-dir", str(tmp_path / "third"), "--top-n", "8"])
            self.assertEqual(rc, 0)
            self.assertTrue((tmp_path / "third" / "comet_task_pack_8.md").exists())
            self.assertTrue((tmp_path / "third" / "comet_evidence_template_8.jsonl").exists())
            self.assertTrue((tmp_path / "third" / "candidate_research_checklist_8.csv").exists())

            rc_missing = adjudication_main([
                "--diversified", str(diversified),
                "--filled-evidence", str(tmp_path / "third" / "missing.jsonl"),
                "--output-dir", str(tmp_path / "third"),
            ])
            self.assertEqual(rc_missing, 2)

    def test_adjudication_workflow_writes_outputs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            diversified = tmp_path / "diversified.csv"
            filled = tmp_path / "filled.jsonl"
            rows = [base_candidate()]
            with diversified.open("w", newline="", encoding="utf-8") as fh:
                writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
                writer.writeheader()
                writer.writerows(rows)
            filled.write_text(json.dumps(evidence(sources=[source(source_type="official", supports="benign", claim="Official record supports incumbent specialized vendor.")], capability_match="strong", benign_explanation="Incumbent specialized vendor.")) + "\n", encoding="utf-8")

            rc = adjudication_main([
                "--diversified", str(diversified),
                "--filled-evidence", str(filled),
                "--output-dir", str(tmp_path / "third"),
            ])
            self.assertEqual(rc, 0)
            self.assertTrue((tmp_path / "third" / "latent_comet_adjudicated_scores.csv").exists())
            self.assertTrue((tmp_path / "third" / "latent_comet_adjudication_summary.md").exists())
            self.assertTrue((tmp_path / "third" / "final_case_packets").exists())


if __name__ == "__main__":
    unittest.main()
