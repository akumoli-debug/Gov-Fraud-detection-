from __future__ import annotations

import csv
import json
import tempfile
import unittest
from pathlib import Path

from src.reviewer.adverse_case_packets import forbidden_output_hits, render_case_packet, write_linkage_review_packets
from src.reviewer.adverse_entity_resolution import build_award_indexes, resolve_adverse_hit
from src.reviewer.adverse_sources import load_manual_adverse_evidence, load_seed_url_file
from src.reviewer.high_confidence_case_scoring import score_public_record_case
from workflows.run_dhs_adverse_evidence_hunt import build_case, build_dhs_award_universe, build_linkage_review_case


def award(**overrides: object) -> dict[str, object]:
    row: dict[str, object] = {
        "piid": "70ABC25C00000001",
        "contract_award_unique_key": "CONT_AWD_70ABC25C00000001_7001_-NONE-_-NONE-",
        "recipient_name": "SOLID DHS CONTRACTOR LLC",
        "recipient_uei": "UEI123456789",
        "recipient_cage": "1ABC2",
        "dhs_component": "Federal Emergency Management Agency",
        "amount": 2_500_000.0,
        "award_date": "2025-01-01",
        "naics": "541611",
        "psc": "R499",
        "extent_competed": "FULL AND OPEN COMPETITION",
        "solicitation_procedures": "",
        "set_aside": "",
        "award_description": "Program support services",
    }
    row.update(overrides)
    return row


def hit(**overrides: object) -> dict[str, object]:
    row: dict[str, object] = {
        "entity_name": "SOLID DHS CONTRACTOR LLC",
        "piid": "70ABC25C00000001",
        "uei": "",
        "cage": "",
        "source_name": "DOJ",
        "source_quality": "official",
        "source_url": "https://www.justice.gov/example",
        "source_date": "2025-02-01",
        "adverse_source_type": "official adverse public evidence",
        "summary": "Official public settlement language summarized conservatively.",
        "is_adverse": True,
    }
    row.update(overrides)
    return row


class AdverseEvidenceHuntTests(unittest.TestCase):
    def test_official_adverse_source_exact_piid_match_scores_80_plus(self) -> None:
        indexes = build_award_indexes([award()])
        resolved = resolve_adverse_hit(hit(), indexes)
        self.assertIsNotNone(resolved)
        scored = score_public_record_case(hit(), resolved)
        self.assertGreaterEqual(scored["public_record_concern_score"], 80)
        self.assertEqual(scored["public_record_concern_tier"], "tier1_official_adverse_public_record")

    def test_official_adverse_source_name_only_match_does_not_score_80_without_confirmation(self) -> None:
        indexes = build_award_indexes([award()])
        name_only_hit = hit(piid="")
        resolved = resolve_adverse_hit(name_only_hit, indexes)
        self.assertIsNotNone(resolved)
        self.assertEqual(resolved["match_type"], "exact_legal_name")
        self.assertTrue(resolved["manual_review_required"])
        scored = score_public_record_case(name_only_hit, resolved)
        self.assertLess(scored["public_record_concern_score"], 80)
        self.assertEqual(scored["public_record_concern_tier"], "tier2_high_public_record_concern")

    def test_missing_evidence_alone_cannot_exceed_50(self) -> None:
        scored = score_public_record_case({"source_name": "local gap", "is_adverse": False}, None, gap_only_signals=5)
        self.assertLessEqual(scored["public_record_concern_score"], 50)
        self.assertEqual(scored["public_record_concern_tier"], "tier3_public_gap_only")

    def test_benign_sam_entity_evidence_lowers_score(self) -> None:
        indexes = build_award_indexes([award()])
        resolved = resolve_adverse_hit(hit(), indexes)
        without_benign = score_public_record_case(hit(), resolved)
        with_benign = score_public_record_case(hit(), resolved, benign_evidence_count=2)
        self.assertLess(with_benign["public_record_concern_score"], without_benign["public_record_concern_score"])

    def test_fuzzy_entity_match_requires_manual_review(self) -> None:
        indexes = build_award_indexes([award(recipient_name="SOLID DHS CONTRACTORS LLC")])
        resolved = resolve_adverse_hit(hit(entity_name="SOLID DHS CONTRACTOR LLC", piid=""), indexes)
        self.assertIsNotNone(resolved)
        self.assertIn(resolved["match_type"], {"exact_legal_name", "strong_normalized_name"})
        self.assertTrue(resolved["manual_review_required"])

    def test_dhs_over_1m_filter_works(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "awards.csv"
            rows = [
                {
                    "contract_award_unique_key": "CONT_AWD_70A_7001_-NONE-_-NONE-",
                    "recipient_name_first_non_empty": "A LLC",
                    "recipient_uei_first_non_empty": "AUEI",
                    "awarding_agency_name_first_non_empty": "Department of Homeland Security",
                    "awarding_sub_agency_name_first_non_empty": "U.S. Coast Guard",
                    "best_available_value": "1500000",
                },
                {
                    "contract_award_unique_key": "CONT_AWD_70B_7001_-NONE-_-NONE-",
                    "recipient_name_first_non_empty": "B LLC",
                    "awarding_agency_name_first_non_empty": "Department of Homeland Security",
                    "best_available_value": "999999",
                },
                {
                    "contract_award_unique_key": "CONT_AWD_47C_4700_-NONE-_-NONE-",
                    "recipient_name_first_non_empty": "C LLC",
                    "awarding_agency_name_first_non_empty": "General Services Administration",
                    "best_available_value": "5000000",
                },
            ]
            with path.open("w", newline="") as fh:
                writer = csv.DictWriter(fh, fieldnames=rows[0].keys())
                writer.writeheader()
                writer.writerows(rows)
            awards = build_dhs_award_universe([path], Path(tmp) / "raw", 1_000_000)
        self.assertEqual(len(awards), 1)
        self.assertEqual(awards[0]["recipient_name"], "A LLC")

    def test_forbidden_language_guardrails_remain_clean(self) -> None:
        case = build_case(hit(), {"award": award(), "match_type": "exact_piid", "linkage_confidence": 0.99, "manual_review_required": False, "match_basis": "Exact PIID match"}, {})
        text = render_case_packet(case)
        self.assertEqual(forbidden_output_hits(text), [])

    def test_known_style_official_fixture_routes_to_tier1_without_hardcoding_output(self) -> None:
        indexes = build_award_indexes([award(recipient_name="FEMA RESPONSE SERVICES LLC", piid="70FAKE25C00000001")])
        official_hit = hit(
            entity_name="FEMA RESPONSE SERVICES LLC",
            piid="70FAKE25C00000001",
            source_name="DHS OIG",
            source_url="https://www.oig.dhs.gov/example",
            summary="Official public report summarized as an adverse contract oversight record.",
        )
        resolved = resolve_adverse_hit(official_hit, indexes)
        scored = score_public_record_case(official_hit, resolved)
        self.assertEqual(scored["public_record_concern_tier"], "tier1_official_adverse_public_record")

    def test_seed_official_url_records_load_correctly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "seeds.csv"
            path.write_text(
                "case_slug,entity_name,aliases,official_source_url,source_type,dhs_component_hint,amount_hint,adverse_summary_hint,expected_linkage_mode\n"
                "case1,Example LLC,Example Alias,https://www.justice.gov/example,false_claims_act_settlement,FEMA,$2M,DOJ settlement record summary,alias_component_description\n",
                encoding="utf-8",
            )
            rows = load_seed_url_file(path, fetch=False)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["entity_name"], "Example LLC")
        self.assertEqual(rows[0]["aliases"], ["Example Alias"])
        self.assertEqual(rows[0]["fetch_status"], "not_requested")

    def test_manual_evidence_fallback_works(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "manual.jsonl"
            path.write_text(
                json.dumps(
                    {
                        "entity_name": "Manual LLC",
                        "aliases": ["Manual Alias"],
                        "source_url": "https://www.justice.gov/manual",
                        "source_name": "DOJ",
                        "adverse_type": "false_claims_act_settlement",
                        "public_record_summary": "DOJ settlement record summary.",
                        "official_status": "settlement_allegations_only",
                        "linkage_fields": {"contract_name": "FEMA support", "DHS component": "FEMA"},
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            rows = load_manual_adverse_evidence(path)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["summary"], "DOJ settlement record summary.")
        self.assertEqual(rows[0]["contract_name"], "FEMA support")

    def test_exact_entity_match_with_component_hint_can_score_80_plus(self) -> None:
        indexes = build_award_indexes([award(recipient_name="LOCKHEED MARTIN CORPORATION", dhs_component="U.S. Coast Guard", award_description="National Security Cutter communications system")])
        official_hit = hit(
            entity_name="Lockheed Martin Corporation",
            piid="",
            aliases=["Lockheed Martin"],
            dhs_component="U.S. Coast Guard",
            award_description_keywords=["National Security Cutter", "communications"],
        )
        resolved = resolve_adverse_hit(official_hit, indexes)
        self.assertIsNotNone(resolved)
        scored = score_public_record_case(official_hit, resolved)
        self.assertGreaterEqual(scored["public_record_concern_score"], 80)

    def test_settlement_allegations_only_preserves_disclaimer(self) -> None:
        case = build_case(
            hit(official_status="settlement_allegations_only"),
            {"award": award(), "match_type": "exact_piid", "linkage_confidence": 0.99, "manual_review_required": False, "match_basis": "Exact PIID match"},
            {},
        )
        text = render_case_packet(case)
        self.assertIn("allegations only", text)
        self.assertEqual(forbidden_output_hits(text), [])

    def test_conviction_can_be_labeled_as_official_conviction_record(self) -> None:
        case = build_case(
            hit(adverse_source_type="conviction", official_status="conviction", summary="DOJ jury conviction record summarized conservatively."),
            {"award": award(), "match_type": "exact_piid", "linkage_confidence": 0.99, "manual_review_required": False, "match_basis": "Exact PIID match"},
            {},
        )
        text = render_case_packet(case)
        self.assertIn("Official conviction record", text)
        self.assertEqual(forbidden_output_hits(text), [])

    def test_name_only_match_becomes_linkage_review_needed_not_tier1(self) -> None:
        indexes = build_award_indexes([award()])
        resolved = resolve_adverse_hit(hit(piid=""), indexes)
        scored = score_public_record_case(hit(piid=""), resolved)
        self.assertNotEqual(scored["public_record_concern_tier"], "tier1_official_adverse_public_record")
        review_case = build_linkage_review_case(hit(piid=""), resolved)
        self.assertEqual(review_case["recommended_next_step"], "linkage review needed")

    def test_linkage_review_packets_are_emitted(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            packet_dir = Path(tmp) / "packets"
            case = build_linkage_review_case(hit(piid=""))
            paths = write_linkage_review_packets([case], packet_dir)
        self.assertEqual(len(paths), 1)
        self.assertTrue(paths[0].name.endswith(".md"))


if __name__ == "__main__":
    unittest.main()
