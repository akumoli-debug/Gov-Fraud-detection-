from __future__ import annotations

import csv
import tempfile
import unittest
from pathlib import Path

from src.reviewer.justification_claim_extractor import extract_claims
from src.reviewer.official_document_contradictions import find_official_document_contradictions
from src.reviewer.procurement_document_ingest import ingest_procurement_documents
from workflows.run_ardent_methodology_expansion import main as workflow_main


def candidate(**overrides: object) -> dict[str, object]:
    row: dict[str, object] = {
        "candidate_id": "ardent-1",
        "entity": "ARDENT TEST LLC",
        "candidate_type": "prime_award",
        "primary_typology": "competition_modification_pattern",
        "typologies": "competition_modification_pattern",
        "piid": "70TEST25C00000001",
        "contract_award_unique_key": "CONT_AWD_70TEST25C00000001_7001_-NONE-_-NONE-",
        "amount_at_issue": "25000000",
        "amount_at_issue_source": "current_total_value_of_award",
        "amount_reconciliation_status": "ok",
        "dhs_component": "Department of Homeland Security",
        "award_description": "Medical health staffing and claims processing support",
        "naics": "621999",
        "psc": "Q999",
        "award_date": "2025-01-01",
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
        "sam_legal_entity_type": "LLC",
        "state_entity_type": "Corporation",
    }
    row.update(overrides)
    return row


def write_csv(path: Path, rows: list[dict[str, object]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


class ArdentMethodologyExpansionTests(unittest.TestCase):
    def test_ingest_and_extract_load_bearing_claims(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            doc = root / "70TEST25C00000001_justification.txt"
            doc.write_text(
                "PIID: 70TEST25C00000001\n"
                "ARDENT TEST LLC is the incumbent and previously performed these services. "
                "Only one source can perform this urgent requirement. "
                "Approved by: Jane Public\nTitle: Competition Advocate\n",
                encoding="utf-8",
            )
            docs = ingest_procurement_documents([root], [candidate()])
            claims = extract_claims(docs, [candidate()])
            claim_types = {claim["claim_type"] for claim in claims}
            self.assertTrue(docs)
            self.assertIn("incumbent_vendor", claim_types)
            self.assertIn("only_one_source_can_perform", claim_types)
            self.assertIn("urgent_unforeseeable_need", claim_types)

    def test_official_document_contradiction_from_forecast(self) -> None:
        c = candidate()
        docs = [
            {
                "document_type": "justification",
                "PIID / notice_id / solicitation_id": "70TEST25C00000001",
                "entity": "ARDENT TEST LLC",
                "attachment_path or URL": "ja.txt",
                "_text": "ARDENT TEST LLC is the incumbent and only one source can perform.",
            },
            {
                "document_type": "procurement_forecast",
                "PIID / notice_id / solicitation_id": "70TEST25C00000001",
                "entity": "ARDENT TEST LLC",
                "attachment_path or URL": "forecast.txt",
                "_text": "This is a new requirement. Multiple vendors expressed interest after a sources sought notice.",
            },
        ]
        claims = extract_claims(docs, [c])
        contradictions = find_official_document_contradictions(claims, [c], docs, [])
        types = {row["contradiction_type"] for row in contradictions}
        self.assertIn("incumbent_claim_conflicts_with_forecast_or_notice", types)
        self.assertIn("only_one_source_claim_conflicts_with_public_market_response", types)

    def test_workflow_writes_outputs_and_routes_high_when_contradictions_are_source_backed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            docs = tmp_path / "docs"
            docs.mkdir()
            candidates = tmp_path / "candidates.csv"
            raw = tmp_path / "raw.csv"
            out = tmp_path / "out"
            write_csv(candidates, [candidate()])
            write_csv(raw, [candidate(candidate_id="other", piid="70OTHER25C1", entity="OTHER LLC")])
            (docs / "70TEST25C00000001_justification.txt").write_text(
                "PIID: 70TEST25C00000001\n"
                "ARDENT TEST LLC is the incumbent and previously performed these services. "
                "Only one source can perform this urgent requirement. "
                "This is a letter contract with ratification and within scope overlap. "
                "Printed Name: Jane Public\nDigitally signed by John Different\nTitle: Acting Competition Advocate contracting officer\n",
                encoding="utf-8",
            )
            (docs / "70TEST25C00000001_forecast.txt").write_text(
                "PIID: 70TEST25C00000001\n"
                "Procurement forecast: new requirement with advance notice. Multiple vendors expressed interest. "
                "Medical license not found in checked state registry.",
                encoding="utf-8",
            )
            rc = workflow_main(
                [
                    "--fraud-indicator-candidates",
                    str(candidates),
                    "--raw-csv",
                    str(raw),
                    "--document-root",
                    str(docs),
                    "--output-dir",
                    str(out),
                    "--top-n",
                    "5",
                ]
            )
            self.assertEqual(rc, 0)
            for name in [
                "document_inventory.csv",
                "justification_claims.csv",
                "official_document_contradictions.csv",
                "regulated_capability_checks.csv",
                "letter_contract_timeline.csv",
                "signature_integrity_flags.csv",
                "entity_representation_diff.csv",
                "negative_evidence_ledger.csv",
                "ardent_style_candidates_scored.csv",
                "ardent_style_high_concern.csv",
                "ardent_style_elevated_concern.csv",
                "ardent_style_agency_file_needed.csv",
                "ardent_style_benign_confirmed.csv",
                "ardent_methodology_summary.md",
            ]:
                self.assertTrue((out / name).exists(), name)
            with (out / "ardent_style_candidates_scored.csv").open(newline="", encoding="utf-8") as fh:
                scored = list(csv.DictReader(fh))
            self.assertEqual(scored[0]["ardent_style_route"], "public_record_contradiction")
            self.assertGreaterEqual(int(scored[0]["ardent_overlay_score"]), 80)
            summary = (out / "ardent_methodology_summary.md").read_text(encoding="utf-8")
            self.assertIn("Any candidate crossing 80+: yes", summary)
            self.assertTrue(list((out / "case_packets").glob("*.md")))


if __name__ == "__main__":
    unittest.main()
