from __future__ import annotations

import csv
import json
import tempfile
import unittest
from pathlib import Path

from src.reviewer.latent_source_recovery import adjudicate_recovery_candidate, validate_recovery_row
from workflows.export_latent_source_recovery_pack import main as export_main
from workflows.run_latent_source_recovery_adjudication import main as adjudicate_main


def base(**overrides: object) -> dict[str, object]:
    row: dict[str, object] = {
        "candidate_id": "latent-recovery-1",
        "entity": "RECOVERY TEST LLC",
        "piid": "70TEST25F0001",
        "amount_at_issue": "39000000",
        "dhs_component": "U.S. Customs and Border Protection",
        "naics": "541519",
        "psc": "DA10",
        "adjudicated_score": "59",
        "adjudicated_route": "agency_file_needed_not_publicly_confirmable",
    }
    row.update(overrides)
    return row


def src(**overrides: object) -> dict[str, object]:
    row: dict[str, object] = {
        "url": "https://sam.gov/example",
        "title": "SAM.gov notice",
        "source_type": "official",
        "claim": "Official source supports the statement.",
        "supports": "neutral",
        "confidence": "high",
    }
    row.update(overrides)
    return row


def recovery(**overrides: object) -> dict[str, object]:
    row: dict[str, object] = {
        "candidate_id": "latent-recovery-1",
        "recipient_name": "RECOVERY TEST LLC",
        "piid": "70TEST25F0001",
        "award_linkage_sources": [src()],
        "capability_sources": [],
        "benign_sources": [],
        "concern_sources": [],
        "negative_search_sources": [],
        "award_linkage_confirmed": True,
        "capability_match": "unknown",
        "official_concern_factor_count": 0,
        "total_independent_concern_factor_count": 0,
        "strong_benign_explanation_found": False,
        "hard_public_contradiction_found": False,
        "recommended_route": "agency_file_needed_not_publicly_confirmable",
        "analyst_note": "",
    }
    row.update(overrides)
    return row


class LatentSourceRecoveryTests(unittest.TestCase):
    def test_rejects_rows_with_no_urls(self) -> None:
        row = recovery(award_linkage_sources=[])
        errors = validate_recovery_row(row)
        self.assertTrue(any("source URL" in error for error in errors))

    def test_company_or_weak_context_sources_cannot_upgrade(self) -> None:
        row = recovery(
            concern_sources=[src(source_type="company", supports="concern", claim="Company site is thin.")],
            official_concern_factor_count=0,
            total_independent_concern_factor_count=3,
            recommended_route="elevated_public_record_concern",
        )
        errors = validate_recovery_row(row)
        self.assertTrue(any("official/quasi-official" in error for error in errors))
        result = adjudicate_recovery_candidate(base(), row)
        self.assertNotEqual(result["fourth_pass_route"], "elevated_public_record_concern")

    def test_elevated_requires_official_concern_and_three_factors(self) -> None:
        row = recovery(
            concern_sources=[src(supports="concern", claim="Official source identifies registration inconsistency.")],
            official_concern_factor_count=1,
            total_independent_concern_factor_count=3,
            recommended_route="elevated_public_record_concern",
        )
        self.assertEqual(validate_recovery_row(row), [])
        result = adjudicate_recovery_candidate(base(), row)
        self.assertEqual(result["fourth_pass_route"], "elevated_public_record_concern")
        self.assertGreaterEqual(int(result["fourth_pass_score"]), 60)

    def test_strong_benign_routes_to_confirmed(self) -> None:
        row = recovery(
            capability_sources=[src(source_type="company", supports="benign", claim="Company product page matches the award scope.")],
            benign_sources=[src(source_type="official", supports="benign", claim="Official notice identifies the vendor as incumbent specialty provider.")],
            capability_match="strong",
            strong_benign_explanation_found=True,
            recommended_route="benign_explanation_confirmed",
        )
        result = adjudicate_recovery_candidate(base(), row)
        self.assertEqual(result["fourth_pass_route"], "benign_explanation_confirmed")
        self.assertLess(int(result["fourth_pass_score"]), 60)

    def test_high_gate_not_loosened(self) -> None:
        row = recovery(
            concern_sources=[src(supports="concern", claim="Official contradiction.")],
            official_concern_factor_count=1,
            total_independent_concern_factor_count=3,
            hard_public_contradiction_found=True,
            recommended_route="high_public_record_concern",
        )
        result = adjudicate_recovery_candidate(base(adjudicated_score="95"), row)
        self.assertNotEqual(result["fourth_pass_route"], "high_public_record_concern")
        self.assertLess(int(result["fourth_pass_score"]), 80)

    def test_export_and_missing_filled_stop(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            adjudicated = tmp_path / "adjudicated.csv"
            rows = [base()]
            with adjudicated.open("w", newline="", encoding="utf-8") as fh:
                writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
                writer.writeheader()
                writer.writerows(rows)
            rc = export_main(["--adjudicated", str(adjudicated), "--output-dir", str(tmp_path / "fourth")])
            self.assertEqual(rc, 0)
            self.assertTrue((tmp_path / "fourth" / "source_recovery_task_pack_3.md").exists())
            self.assertTrue((tmp_path / "fourth" / "source_recovery_template_3.jsonl").exists())
            self.assertTrue((tmp_path / "fourth" / "source_recovery_checklist_3.csv").exists())
            rc_missing = adjudicate_main(["--adjudicated", str(adjudicated), "--source-recovery", str(tmp_path / "missing.jsonl"), "--output-dir", str(tmp_path / "fourth")])
            self.assertEqual(rc_missing, 2)

    def test_adjudication_writes_outputs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            adjudicated = tmp_path / "adjudicated.csv"
            recovery_path = tmp_path / "filled.jsonl"
            rows = [base()]
            with adjudicated.open("w", newline="", encoding="utf-8") as fh:
                writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
                writer.writeheader()
                writer.writerows(rows)
            recovery_path.write_text(json.dumps(recovery(strong_benign_explanation_found=True, benign_sources=[src(supports="benign", claim="Official incumbent specialty provider.")], recommended_route="benign_explanation_confirmed")) + "\n", encoding="utf-8")
            rc = adjudicate_main(["--adjudicated", str(adjudicated), "--source-recovery", str(recovery_path), "--output-dir", str(tmp_path / "fourth")])
            self.assertEqual(rc, 0)
            self.assertTrue((tmp_path / "fourth" / "source_recovery_adjudicated_scores.csv").exists())
            self.assertTrue((tmp_path / "fourth" / "source_recovery_summary.md").exists())
            self.assertTrue((tmp_path / "fourth" / "source_recovery_matrix.csv").exists())
            self.assertTrue((tmp_path / "fourth" / "final_3_case_packets").exists())


if __name__ == "__main__":
    unittest.main()
