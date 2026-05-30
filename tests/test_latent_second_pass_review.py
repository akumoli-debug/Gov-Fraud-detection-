from __future__ import annotations

import csv
import tempfile
import unittest
from pathlib import Path

from src.reviewer.benign_incumbent_resolver import (
    apply_second_pass_score,
    build_entity_history,
    resolve_benign_incumbent,
)
from src.reviewer.latent_lead_diversification import cluster_leads, diversify_leads
from workflows.run_latent_second_pass_review import main, render_packet


def row(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "candidate_id": "latent-001",
        "candidate_type": "prime_award",
        "entity": "ACME DHS SERVICES LLC",
        "recipient_or_prime": "ACME DHS SERVICES LLC",
        "piid": "70TEST20F0001",
        "contract_award_unique_key": "CONT_AWD_70TEST20F0001_7001_70TEST18D0001_7001",
        "amount_at_issue": "25000000",
        "amount_reconciliation_status": "ok",
        "dhs_component": "U.S. Customs and Border Protection",
        "award_description": "",
        "naics": "541519",
        "psc": "DA01",
        "award_date": "2020-01-01",
        "latent_public_record_concern_score": "65",
        "latent_public_record_concern_tier": "latent_tier2_elevated_public_record_concern",
        "positive_concern_factor_count": "5",
        "official_or_quasi_concern_factor_count": "3",
        "benign_explanation_summary": "No strong benign explanation found in loaded public evidence.",
        "concern_factors_json": "[]",
    }
    base.update(overrides)
    return base


def as_and_e_rows() -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for idx, year in enumerate(["2020", "2021", "2022", "2023", "2024"], start=1):
        rows.append(
            row(
                candidate_id=f"asne-{idx}",
                entity="AMERICAN SCIENCE & ENGINEERING INC",
                recipient_or_prime="AMERICAN SCIENCE & ENGINEERING INC",
                piid=f"70B04C{year[-2:]}F00000{idx}",
                contract_award_unique_key=f"CONT_AWD_70B04C{year[-2:]}F00000{idx}_7014_70B04C18D00000016_7014",
                amount_at_issue=str(20_000_000 + idx),
                dhs_component="U.S. Customs and Border Protection",
                naics="334517" if idx == 1 else "811219",
                psc="6650" if idx == 1 else "J058",
                award_date=f"{year}-06-30",
            )
        )
    return rows


class LatentSecondPassReviewTests(unittest.TestCase):
    def test_benign_incumbent_resolver_downgrades_established_specialized_incumbent(self) -> None:
        rows = as_and_e_rows()
        history = build_entity_history(rows)
        resolved = resolve_benign_incumbent(rows[0], history, [])
        scored = apply_second_pass_score(rows[0], resolved)

        self.assertEqual(resolved["benign_incumbent_strength"], "strong")
        self.assertEqual(scored["second_pass_tier"], "benign_incumbent_or_capability_explained")
        self.assertLess(scored["second_pass_public_record_concern_score"], 80)
        self.assertIn("specialized", resolved["benign_incumbent_reasons"])

    def test_diversification_defaults_to_one_per_entity_cluster(self) -> None:
        enriched = []
        for item in as_and_e_rows():
            item = dict(item)
            item.update(
                {
                    "benign_incumbent_score": "0",
                    "benign_incumbent_strength": "none",
                    "benign_incumbent_reasons": "",
                    "second_pass_public_record_concern_score": "65",
                    "second_pass_tier": "latent_tier2_elevated_public_record_concern",
                    "second_pass_route": "public_source_followup",
                }
            )
            enriched.append(item)
        clustered = cluster_leads(enriched)
        diversified = diversify_leads(clustered, top_n=25)

        self.assertEqual(len(diversified), 1)
        self.assertEqual(diversified[0]["cluster_size"], 5)
        self.assertEqual(diversified[0]["diversified_rank"], 1)

    def test_diversification_allows_materially_different_same_entity_leads(self) -> None:
        first = row(candidate_id="same-1", entity="VARIED ENTITY LLC", dhs_component="Federal Emergency Management Agency", naics="561210", psc="R499", award_description="temporary housing response", concern_factors_json='[{"factor":"sole_source_or_one_offer"}]')
        second = row(candidate_id="same-2", entity="VARIED ENTITY LLC", dhs_component="U.S. Coast Guard", naics="336611", psc="J019", award_description="vessel repair", concern_factors_json='[{"factor":"official_public_record_contradiction"}]')
        for item in (first, second):
            item.update(
                {
                    "second_pass_public_record_concern_score": "65",
                    "second_pass_tier": "latent_tier2_elevated_public_record_concern",
                    "second_pass_route": "public_source_followup",
                }
            )
        diversified = diversify_leads(cluster_leads([first, second]), top_n=25)
        self.assertEqual(len(diversified), 2)

    def test_strong_benign_routes_are_preserved_with_downgrade_label(self) -> None:
        item = row(second_pass_public_record_concern_score="59", second_pass_tier="benign_incumbent_or_capability_explained", second_pass_route="benign_incumbent_or_capability_explained")
        diversified = diversify_leads(cluster_leads([item]), top_n=25)
        self.assertEqual(len(diversified), 1)
        self.assertEqual(diversified[0]["second_pass_route"], "benign_incumbent_or_capability_explained")

    def test_entity_aggregate_rows_are_not_diversified_top_leads(self) -> None:
        item = row(
            candidate_type="entity_profile",
            piid="",
            contract_award_unique_key="",
            amount_at_issue_source="entity_aggregate",
            second_pass_public_record_concern_score="65",
            second_pass_tier="latent_tier2_elevated_public_record_concern",
            second_pass_route="public_source_followup",
        )
        diversified = diversify_leads(cluster_leads([item]), top_n=25)
        self.assertEqual(diversified, [])

    def test_high_tier_gate_is_not_weakened_by_second_pass(self) -> None:
        item = row(latent_public_record_concern_score="85", latent_public_record_concern_tier="latent_tier1_high_public_record_concern")
        resolved = {"benign_incumbent_strength": "strong", "second_pass_route": "benign_incumbent_or_capability_explained"}
        scored = apply_second_pass_score(item, resolved)
        self.assertLess(scored["second_pass_public_record_concern_score"], 80)
        self.assertEqual(scored["second_pass_tier"], "benign_incumbent_or_capability_explained")

    def test_packet_has_required_disclaimer_without_adjudicative_language(self) -> None:
        packet = render_packet(
            row(
                cluster_size="1",
                repeated_award_family_flag="no",
                benign_incumbent_score="0",
                benign_incumbent_strength="none",
                benign_incumbent_reasons="No locally sourced incumbent/capability support detected in second pass.",
                second_pass_route="public_source_followup",
            ),
            [],
            {"basis": "no public adverse case found in loaded adverse-source outputs for the candidate entity, PIID, or UEI."},
        )
        self.assertIn("Public-source triage only, not a fraud finding.", packet)
        self.assertNotIn("high probability", packet.lower())
        self.assertIn("Negative searches document no loaded public adverse case found", packet)

    def test_workflow_writes_second_pass_outputs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            input_path = tmp_path / "latent_candidates_scored.csv"
            elevated_path = tmp_path / "elevated.csv"
            benign_path = tmp_path / "benign.csv"
            negative_path = tmp_path / "negative.csv"
            rows = [row(candidate_id="a"), row(candidate_id="b", entity="BETA LLC", recipient_or_prime="BETA LLC", amount_at_issue="3000000")]

            for path, data in ((input_path, rows), (elevated_path, rows)):
                with path.open("w", newline="", encoding="utf-8") as fh:
                    writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
                    writer.writeheader()
                    writer.writerows(data)
            with benign_path.open("w", newline="", encoding="utf-8") as fh:
                writer = csv.DictWriter(fh, fieldnames=["candidate_id", "entity", "piid", "explanation", "support_found", "unresolved", "evidence"])
                writer.writeheader()
            with negative_path.open("w", newline="", encoding="utf-8") as fh:
                writer = csv.DictWriter(fh, fieldnames=["candidate_id", "basis"])
                writer.writeheader()

            rc = main([
                "--input", str(input_path),
                "--elevated", str(elevated_path),
                "--benign-tests", str(benign_path),
                "--negative-searches", str(negative_path),
                "--output-dir", str(tmp_path / "second_pass"),
                "--top-n", "5",
            ])

            self.assertEqual(rc, 0)
            self.assertTrue((tmp_path / "second_pass" / "latent_lead_clusters.csv").exists())
            self.assertTrue((tmp_path / "second_pass" / "diversified_elevated_leads.csv").exists())
            self.assertTrue((tmp_path / "second_pass" / "comet_diversified_evidence_template.jsonl").exists())
            self.assertTrue((tmp_path / "second_pass" / "latent_case_packets").exists())


if __name__ == "__main__":
    unittest.main()
