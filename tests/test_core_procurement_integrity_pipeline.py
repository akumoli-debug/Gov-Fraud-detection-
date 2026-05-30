from __future__ import annotations

import csv
import tempfile
import unittest
from pathlib import Path

from workflows.run_core_procurement_integrity_pipeline import main as workflow_main


def write_csv(path: Path, rows: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


class CoreProcurementIntegrityPipelineTests(unittest.TestCase):
    def test_core_pipeline_writes_slim_outputs_and_normalized_routes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            candidates = root / "candidates.csv"
            docs = root / "docs"
            output = root / "core_review"
            docs.mkdir()
            write_csv(
                candidates,
                [
                    {
                        "candidate_id": "core-1",
                        "entity": "CORE TEST LLC",
                        "candidate_type": "prime_award",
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
                        "benign_explanation_strength": "none",
                        "benign_explanation_summary": "",
                        "known_public_adverse_case_found": "False",
                        "negative_search_count": "0",
                    }
                ],
            )
            (docs / "core_justification.txt").write_text(
                "PIID: 70TEST25C00000001\nCORE TEST LLC is the incumbent and previously performed these services. Only one source can perform the work.",
                encoding="utf-8",
            )

            workflow_main(
                [
                    "--raw-dir",
                    str(root / "raw"),
                    "--candidates",
                    str(candidates),
                    "--document-root",
                    str(docs),
                    "--output-dir",
                    str(output),
                    "--min-amount",
                    "1000000",
                    "--top-n",
                    "5",
                ]
            )

            required = [
                "final_triage_queue.csv",
                "high_priority_review_candidates.csv",
                "agency_file_needed_candidates.csv",
                "benign_explanation_confirmed.csv",
                "evidence_ledger.csv",
                "negative_evidence_ledger.csv",
                "signal_quality_audit.csv",
                "executive_summary.md",
                "no_promotion_diagnostic.md",
                "comet_core_verification_prompts.md",
            ]
            for name in required:
                self.assertTrue((output / name).exists(), name)

            with (output / "final_triage_queue.csv").open(newline="", encoding="utf-8") as fh:
                rows = list(csv.DictReader(fh))
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["final_route"], "agency_file_needed_not_publicly_confirmable")
            self.assertIn("prior", rows[0]["primary_signals"].lower())
            self.assertTrue(list((output / "case_packets").glob("*.md")))


if __name__ == "__main__":
    unittest.main()
