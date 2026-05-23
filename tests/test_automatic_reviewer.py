"""Tests for the automatic reviewer layer (src/reviewer/)."""

from __future__ import annotations

import json
import os
import csv
import sys
import tempfile
import unittest

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from src.reviewer.safety import scan, check, SafetyViolation
from src.reviewer.models import ReviewCandidate, from_enriched_row
from src.reviewer.evidence_index import (
    build_index,
    deduplicate_records,
    external_checked,
    matched_external,
    top_evidence_snippets,
    summarize_for_candidate,
)
from src.reviewer.benign_explanations import (
    parse_explanations,
    review_status_from_explanations,
    is_substantive,
)
from src.reviewer.review_rules import (
    assign_bucket,
    compute_high_suspicion_score,
    compute_priority,
    assign_labels,
    apply_rules,
)
from src.reviewer.materiality import apply_materiality
from src.reviewer.dhs_linkage import apply_dhs_linkage
from src.reviewer.deeper_research import apply_deeper_research
from src.reviewer.packet_builder import build_packet
from src.reviewer.exports import write_all
from workflows.run_automatic_review import parse_args


# ---------------------------------------------------------------------------
# Test 1: Safety scanner — clean text
# ---------------------------------------------------------------------------
class TestSafetyClean(unittest.TestCase):
    def test_clean_text_returns_empty(self):
        violations = scan("This entity has unresolved questions requiring analyst review.")
        self.assertEqual(violations, [])

    def test_check_clean_does_not_raise(self):
        result = check("Public-source risk indicator. Requires analyst review.", strict=True)
        self.assertEqual(result, [])


# ---------------------------------------------------------------------------
# Test 2: Safety scanner — restricted phrases detected
# ---------------------------------------------------------------------------
class TestSafetyViolation(unittest.TestCase):
    def test_restricted_phrase_detected(self):
        violations = scan("This entity may be fraudulent based on contract data.")
        self.assertIn("fraudulent", violations)

    def test_strict_mode_raises(self):
        with self.assertRaises(SafetyViolation):
            check("The entity engaged in criminal activity.", strict=True)

    def test_non_strict_returns_list(self):
        violations = check("Possible shell company involvement.", strict=False)
        self.assertIn("shell company", violations)

    def test_case_insensitive(self):
        violations = scan("FRAUDULENT billing pattern detected.")
        self.assertIn("fraudulent", violations)


# ---------------------------------------------------------------------------
# Test 3: from_enriched_row — basic field mapping
# ---------------------------------------------------------------------------
class TestFromEnrichedRow(unittest.TestCase):
    def _make_row(self, **kwargs):
        base = {
            "candidate_id": "CAND-001",
            "entity_name": "ACME CORP",
            "entity_uei": "UEI123",
            "anomaly_score": "0.72",
            "tier_after_suggested": "3",
            "current_tier": "3",
            "external_corroboration_found": "True",
            "strongest_corroboration_scope": "award_specific",
            "tier2_eligible_evidence_count": "2",
            "exact_award_match_found": "True",
            "relationship_match_found": "False",
            "anomaly_context_match_found": "False",
            "false_positive_risk": "low",
            "benign_explanation_supported": "False",
            "possible_innocent_explanations": "",
            "unresolved_questions": "Address overlap unresolved.",
        }
        base.update(kwargs)
        return base

    def test_basic_fields(self):
        rc = from_enriched_row(self._make_row())
        self.assertEqual(rc.candidate_id, "CAND-001")
        self.assertEqual(rc.entity_name, "ACME CORP")
        self.assertEqual(rc.uei, "UEI123")
        self.assertAlmostEqual(rc.anomaly_score, 0.72)
        self.assertTrue(rc.external_corroboration_found)
        self.assertTrue(rc.exact_award_match_found)
        self.assertFalse(rc.relationship_match_found)

    def test_uei_alias_fallback(self):
        row = self._make_row()
        del row["entity_uei"]
        row["uei"] = "DIRECT_UEI"
        rc = from_enriched_row(row)
        self.assertEqual(rc.uei, "DIRECT_UEI")

    def test_empty_anomaly_score_defaults_to_zero(self):
        rc = from_enriched_row(self._make_row(anomaly_score=""))
        self.assertEqual(rc.anomaly_score, 0.0)


# ---------------------------------------------------------------------------
# Test 4: evidence_index — indexing and filtering
# ---------------------------------------------------------------------------
class TestEvidenceIndex(unittest.TestCase):
    def _make_evidence(self):
        return [
            {
                "candidate_id": "CAND-001",
                "evidence_origin": "external_checked_source",
                "matched": "True",
                "source_name": "USASpending",
                "title": "ACME CORP | CONT_AWD_1",
                "snippet": "Award amount: $500,000",
                "url": "https://www.usaspending.gov/award/CONT_AWD_1/",
            },
            {
                "candidate_id": "CAND-001",
                "evidence_origin": "search_url_only",
                "matched": "False",
                "source_name": "SAM.gov",
                "title": "",
                "snippet": "",
                "url": "https://sam.gov/search",
            },
            {
                "candidate_id": "CAND-002",
                "evidence_origin": "external_checked_source",
                "matched": "False",
                "source_name": "CourtListener",
                "title": "",
                "snippet": "",
                "url": "",
            },
        ]

    def test_build_index_groups_by_candidate(self):
        index = build_index(self._make_evidence())
        self.assertIn("CAND-001", index)
        self.assertIn("CAND-002", index)
        self.assertEqual(len(index["CAND-001"]), 2)
        self.assertEqual(len(index["CAND-002"]), 1)

    def test_external_checked_filters_search_url_only(self):
        records = self._make_evidence()[:2]
        ext = external_checked(records)
        self.assertEqual(len(ext), 1)
        self.assertEqual(ext[0]["source_name"], "USASpending")

    def test_matched_external_filters_unmatched(self):
        records = self._make_evidence()
        cand1 = [r for r in records if r["candidate_id"] == "CAND-001"]
        matched = matched_external(cand1)
        self.assertEqual(len(matched), 1)

    def test_summarize_returns_correct_counts(self):
        index = build_index(self._make_evidence())
        summary = summarize_for_candidate("CAND-001", index)
        self.assertEqual(summary["checked_source_count"], 1)
        self.assertEqual(summary["matched_source_count"], 1)
        self.assertEqual(len(summary["top_evidence_snippets"]), 1)

    def test_summarize_unknown_candidate_returns_zeros(self):
        index = build_index(self._make_evidence())
        summary = summarize_for_candidate("UNKNOWN", index)
        self.assertEqual(summary["checked_source_count"], 0)
        self.assertEqual(summary["matched_source_count"], 0)
        self.assertEqual(summary["top_evidence_snippets"], [])


# ---------------------------------------------------------------------------
# Test 5: benign_explanations — substantive detection
# ---------------------------------------------------------------------------
class TestBenignExplanations(unittest.TestCase):
    def test_empty_explanation_not_substantive(self):
        self.assertFalse(is_substantive(""))
        self.assertFalse(is_substantive("none"))
        self.assertFalse(is_substantive("n/a"))

    def test_name_change_is_substantive(self):
        self.assertTrue(is_substantive("Entity underwent a name change in 2019."))

    def test_acquisition_is_substantive(self):
        self.assertTrue(is_substantive("Parent company acquired this entity in 2020."))

    def test_review_status_possible_benign_when_substantive_no_corroboration(self):
        info = {"is_substantive": True, "unresolved_text": ""}
        status = review_status_from_explanations(info, external_corroboration_found=False)
        self.assertEqual(status, "possible_benign")

    def test_review_status_unresolved_when_unresolved_text_present(self):
        info = {"is_substantive": False, "unresolved_text": "Address overlap unresolved."}
        status = review_status_from_explanations(info, external_corroboration_found=False)
        self.assertEqual(status, "unresolved")

    def test_parse_explanations_from_row(self):
        row = {
            "possible_innocent_explanations": "Entity underwent a name change in 2018.",
            "unresolved_questions": "",
            "benign_explanation_supported": "False",
        }
        result = parse_explanations(row)
        self.assertTrue(result["has_benign_explanation"])
        self.assertTrue(result["is_substantive"])


# ---------------------------------------------------------------------------
# Test 6: review_rules — bucket assignment
# ---------------------------------------------------------------------------
class TestReviewRulesBuckets(unittest.TestCase):
    def _rc(self, **kwargs) -> ReviewCandidate:
        defaults = dict(
            candidate_id="C1",
            anomaly_score=0.5,
            tier_after_suggested="3",
            external_corroboration_found=False,
            strongest_corroboration_scope="",
            tier2_eligible_evidence_count=0,
            exact_award_match_found=False,
            relationship_match_found=False,
            anomaly_context_match_found=False,
            false_positive_risk="low",
            benign_explanation_supported=False,
        )
        defaults.update(kwargs)
        return ReviewCandidate(**defaults)

    def test_tier2_ready_when_tier2_with_corroboration(self):
        rc = self._rc(tier_after_suggested="2", external_corroboration_found=True)
        self.assertEqual(assign_bucket(rc), "tier2_ready")

    def test_tier3_corroborated_with_external_evidence(self):
        rc = self._rc(tier_after_suggested="3", external_corroboration_found=True)
        self.assertEqual(assign_bucket(rc), "tier3_corroborated")

    def test_tier3_contract_only_no_corroboration(self):
        rc = self._rc(tier_after_suggested="3", external_corroboration_found=False, anomaly_score=0.4)
        self.assertEqual(assign_bucket(rc), "tier3_contract_only")

    def test_low_priority_very_low_score(self):
        rc = self._rc(tier_after_suggested="3", external_corroboration_found=False, anomaly_score=0.1)
        self.assertEqual(assign_bucket(rc), "low_priority")


# ---------------------------------------------------------------------------
# Test 7: review_rules — priority scoring
# ---------------------------------------------------------------------------
class TestPriorityScoring(unittest.TestCase):
    def test_tier2_ready_boosts_priority(self):
        rc = ReviewCandidate(
            candidate_id="C1",
            anomaly_score=0.5,
            review_bucket="tier2_ready",
            exact_award_match_found=True,
            anomaly_context_match_found=False,
            relationship_match_found=False,
            tier2_eligible_evidence_count=0,
            benign_explanation_supported=False,
            false_positive_risk="low",
        )
        score = compute_priority(rc)
        # base 0.3 + tier2 0.25 + exact 0.10 = 0.65
        self.assertGreater(score, 0.6)

    def test_benign_reduces_priority(self):
        rc = ReviewCandidate(
            candidate_id="C1",
            anomaly_score=0.5,
            review_bucket="tier3_contract_only",
            exact_award_match_found=False,
            anomaly_context_match_found=False,
            relationship_match_found=False,
            tier2_eligible_evidence_count=0,
            benign_explanation_supported=True,
            false_positive_risk="low",
        )
        score = compute_priority(rc)
        self.assertLess(score, 25.0)

    def test_score_clamped_to_0_1(self):
        rc = ReviewCandidate(
            candidate_id="C1",
            anomaly_score=1.0,
            review_bucket="tier2_ready",
            exact_award_match_found=True,
            anomaly_context_match_found=True,
            relationship_match_found=True,
            tier2_eligible_evidence_count=3,
            benign_explanation_supported=False,
            false_positive_risk="low",
        )
        score = compute_priority(rc)
        self.assertLessEqual(score, 100.0)
        self.assertGreaterEqual(score, 0.0)

    def test_priority_score_uses_0_to_100_scale(self):
        rc = ReviewCandidate(
            candidate_id="C1",
            anomaly_score=0.5,
            review_bucket="tier2_ready",
            exact_award_match_found=True,
            anomaly_context_match_found=False,
            relationship_match_found=False,
            tier2_eligible_evidence_count=0,
            benign_explanation_supported=False,
            false_positive_risk="low",
        )
        self.assertGreater(compute_priority(rc), 40.0)


# ---------------------------------------------------------------------------
# Test 8: packet_builder — content and safety
# ---------------------------------------------------------------------------
class TestPacketBuilder(unittest.TestCase):
    def _make_rc(self) -> ReviewCandidate:
        rc = ReviewCandidate(
            candidate_id="CAND-001",
            entity_name="ACME CORP",
            uei="UEI123",
            candidate_type="prime_subawardee_relationship",
            anomaly_score=0.72,
            current_tier="3",
            tier_after_suggested="3",
            external_corroboration_found=True,
            strongest_corroboration_scope="award_specific",
            tier2_eligible_evidence_count=2,
            exact_award_match_found=True,
            relationship_match_found=False,
            anomaly_context_match_found=False,
            false_positive_risk="low",
            benign_explanation_supported=False,
            possible_innocent_explanations="",
            unresolved_questions="Address overlap unresolved.",
            review_bucket="tier3_corroborated",
            review_status="unresolved",
            priority_score=0.62,
            recommended_label="Public-source risk indicator — identity corroborated, contract-data review required",
            recommended_next_step="Review award file for anomaly context.",
            checked_source_count=3,
            matched_source_count=1,
            top_evidence_snippets=["[USASpending] ACME CORP | CONT_AWD_1 — Award amount: $500,000"],
        )
        return rc

    def test_packet_contains_entity_name(self):
        packet = build_packet(self._make_rc())
        self.assertIn("ACME CORP", packet)

    def test_packet_contains_reviewer_caveat(self):
        packet = build_packet(self._make_rc())
        self.assertIn("does not establish or imply", packet)

    def test_packet_contains_top_evidence(self):
        packet = build_packet(self._make_rc())
        self.assertIn("USASpending", packet)

    def test_packet_strict_safety_clean(self):
        packet = build_packet(self._make_rc(), strict_safety=True)
        self.assertIsInstance(packet, str)

    def test_packet_strict_safety_redacts_restricted_source_text(self):
        rc = self._make_rc()
        rc.why_flagged_plain_english = "This is a fraudulent scheme."
        packet = build_packet(rc, strict_safety=True)
        self.assertNotIn("fraudulent", packet.lower())
        self.assertIn("[restricted safety term redacted]", packet)


# ---------------------------------------------------------------------------
# Test 9: apply_rules end-to-end on a ReviewCandidate
# ---------------------------------------------------------------------------
class TestApplyRulesEndToEnd(unittest.TestCase):
    def test_full_rules_applied(self):
        rc = ReviewCandidate(
            candidate_id="C1",
            anomaly_score=0.6,
            tier_after_suggested="3",
            external_corroboration_found=True,
            strongest_corroboration_scope="award_specific",
            tier2_eligible_evidence_count=1,
            exact_award_match_found=True,
            relationship_match_found=False,
            anomaly_context_match_found=False,
            false_positive_risk="low",
            benign_explanation_supported=False,
            raw={
                "possible_innocent_explanations": "",
                "unresolved_questions": "Some unresolved overlap.",
                "benign_explanation_supported": "False",
            },
        )
        apply_rules(rc)
        self.assertEqual(rc.review_bucket, "tier3_corroborated")
        self.assertEqual(rc.review_status, "unresolved")
        self.assertGreater(rc.priority_score, 0.0)
        self.assertTrue(rc.recommended_label)
        self.assertTrue(rc.recommended_next_step)


class TestReporterMethodologyHardening(unittest.TestCase):
    def _relationship_rc(self, **kwargs) -> ReviewCandidate:
        defaults = dict(
            candidate_id="relationship-b7295f8608ca",
            entity_name="CADMUS CONCOURSE JV, LLC -> CADMUS CONCOURSE JV LLC",
            uei="J12XM5J2C1R4",
            candidate_type="relationship",
            anomaly_score=0.82,
            tier_after_suggested="Tier 2",
            prime_entity_name="CADMUS CONCOURSE JV, LLC",
            subawardee_entity_name="CADMUS CONCOURSE JV LLC",
            prime_uei="J12XM5J2C1R4",
            subawardee_uei="J12XM5J2C1R4",
        )
        defaults.update(kwargs)
        return ReviewCandidate(**defaults)

    def _evidence(self, **kwargs) -> dict:
        base = {
            "candidate_id": "relationship-b7295f8608ca",
            "evidence_origin": "external_checked_source",
            "matched": True,
            "source_name": "USASpending",
            "url": "https://www.usaspending.gov/award/123",
            "note": "USASpending confirms the prime/sub relationship.",
            "notes": "USASpending confirms the prime/sub relationship.",
            "raw_reference": "AWD-123",
            "relationship_label": "CADMUS CONCOURSE JV, LLC -> CADMUS CONCOURSE JV LLC",
            "corroboration_scope": "relationship_specific",
            "match_basis": "relationship_context",
            "tier_relevance": "high",
            "subject_uei": "J12XM5J2C1R4",
        }
        base.update(kwargs)
        return base

    def test_cadmus_like_same_uei_same_name_usaspending_only_not_tier2(self):
        rc = self._relationship_rc(evidence_records=[self._evidence()])
        apply_rules(rc)
        self.assertNotEqual(rc.review_bucket, "tier2_ready")
        self.assertEqual(rc.review_status, "possible_benign")
        self.assertEqual(rc.recommended_label, "Likely same-UEI / self-reference data artifact")
        self.assertFalse(rc.public_corroboration_supports_theory)

    def test_same_uei_same_name_sets_benign_and_high_false_positive_risk(self):
        rc = self._relationship_rc(evidence_records=[self._evidence()])
        apply_rules(rc)
        self.assertTrue(rc.benign_explanation_supported)
        self.assertEqual(rc.benign_explanation_strength, "strong")
        self.assertEqual(rc.false_positive_risk, "high")

    def test_same_uei_different_name_blocks_tier2_from_usaspending_only(self):
        rc = self._relationship_rc(
            subawardee_entity_name="CONCOURSE FEDERAL GROUP",
            entity_name="CADMUS CONCOURSE JV, LLC -> CONCOURSE FEDERAL GROUP",
            evidence_records=[self._evidence(relationship_label="CADMUS CONCOURSE JV, LLC -> CONCOURSE FEDERAL GROUP")],
        )
        apply_rules(rc)
        self.assertNotEqual(rc.review_bucket, "tier2_ready")
        self.assertEqual(rc.recommended_label, "Same-UEI identity-resolution issue")
        self.assertFalse(rc.public_corroboration_supports_theory)

    def test_same_uei_can_escalate_with_independent_enforcement_signal(self):
        rc = self._relationship_rc(
            evidence_records=[
                self._evidence(),
                self._evidence(
                    source_name="CourtListener",
                    url="https://www.courtlistener.com/opinion/123",
                    raw_reference="case-123",
                    note="CourtListener procurement litigation enforcement signal tied to the candidate.",
                    notes="CourtListener procurement litigation enforcement signal tied to the candidate.",
                    evidence_type="litigation_or_court_record",
                    corroboration_scope="anomaly_relevant",
                    match_basis="anomaly_context",
                ),
            ],
        )
        apply_rules(rc)
        self.assertEqual(rc.review_bucket, "tier2_ready")
        self.assertEqual(rc.reporter_methodology_stage, "agency_file_review_candidate")

    def test_duplicated_evidence_counted_once(self):
        rows = [self._evidence(), dict(self._evidence())]
        index = build_index(rows)
        self.assertEqual(len(index["relationship-b7295f8608ca"]), 1)
        rc = self._relationship_rc(
            prime_uei="PRIMEUEI1234",
            subawardee_uei="SUBUEI567890",
            evidence_records=index["relationship-b7295f8608ca"],
        )
        apply_rules(rc)
        self.assertEqual(rc.tier2_eligible_evidence_count, 1)

    def test_entity_presence_only_public_evidence_does_not_support_tier2(self):
        rc = self._relationship_rc(
            prime_uei="PRIMEUEI1234",
            subawardee_uei="SUBUEI567890",
            evidence_records=[
                self._evidence(
                    corroboration_scope="award_history_only",
                    match_basis="uei_exact",
                    evidence_type="award_history",
                    tier_relevance="low",
                    note="USASpending confirms only general award history.",
                    notes="USASpending confirms only general award history.",
                )
            ],
        )
        apply_rules(rc)
        self.assertNotEqual(rc.review_bucket, "tier2_ready")
        self.assertFalse(rc.public_corroboration_supports_theory)

    def test_award_presence_only_public_evidence_does_not_support_tier2(self):
        rc = self._relationship_rc(
            prime_uei="PRIMEUEI1234",
            subawardee_uei="SUBUEI567890",
            evidence_records=[
                self._evidence(
                    corroboration_scope="award_specific",
                    match_basis="award_id_exact",
                    note="USASpending confirms only that the award exists.",
                    notes="USASpending confirms only that the award exists.",
                )
            ],
        )
        apply_rules(rc)
        self.assertNotEqual(rc.review_bucket, "tier2_ready")
        self.assertTrue(rc.exact_award_match_found)
        self.assertFalse(rc.public_corroboration_supports_theory)

    def test_tier2_requires_evidence_that_supports_theory(self):
        rc = self._relationship_rc(
            prime_uei="PRIMEUEI1234",
            subawardee_uei="SUBUEI567890",
            evidence_records=[
                self._evidence(
                    corroboration_scope="award_specific",
                    match_basis="award_id_exact",
                    tier_relevance="high",
                )
            ],
        )
        apply_rules(rc)
        self.assertNotEqual(rc.review_bucket, "tier2_ready")
        self.assertIn("Public evidence confirms only entity or award presence", rc.methodology_failure_reason)

    def test_high_suspicion_ranks_different_uei_context_above_same_uei_artifact(self):
        clean = self._relationship_rc(
            candidate_id="clean",
            prime_uei="PRIMEUEI1234",
            subawardee_uei="SUBUEI567890",
            evidence_records=[
                self._evidence(candidate_id="clean", corroboration_scope="award_specific", match_basis="award_id_exact"),
                self._evidence(candidate_id="clean", corroboration_scope="anomaly_relevant", match_basis="anomaly_context"),
            ],
        )
        artifact = self._relationship_rc(evidence_records=[self._evidence()])
        apply_rules(clean)
        apply_rules(artifact)
        self.assertGreater(clean.high_suspicion_score, artifact.high_suspicion_score)

    def test_packet_contains_methodology_check_and_safe_language(self):
        rc = self._relationship_rc(evidence_records=[self._evidence()])
        apply_rules(rc)
        packet = build_packet(rc, strict_safety=True)
        self.assertIn("Reporter-Style Methodology Check", packet)
        lowered = packet.lower()
        for forbidden in ["fraud confirmed", "confirms fraud", "guilty", "liable", "criminal", "corrupt"]:
            self.assertNotIn(forbidden, lowered)


# ---------------------------------------------------------------------------
# Test 10: exports.write_all — writes expected files
# ---------------------------------------------------------------------------
class TestExportsWriteAll(unittest.TestCase):
    def _make_candidates(self) -> list[ReviewCandidate]:
        rc = ReviewCandidate(
            candidate_id="CAND-001",
            entity_name="ACME CORP",
            uei="UEI123",
            review_bucket="tier3_corroborated",
            review_status="unresolved",
            priority_score=0.62,
            anomaly_score=0.72,
            current_tier="3",
            tier_after_suggested="3",
            external_corroboration_found=True,
            strongest_corroboration_scope="award_specific",
            tier2_eligible_evidence_count=2,
            exact_award_match_found=True,
            relationship_match_found=False,
            anomaly_context_match_found=False,
            false_positive_risk="low",
            benign_explanation_supported=False,
            is_dhs_linked=True,
            dhs_component="FEMA",
            dhs_link_reason="Test DHS linkage.",
            agency_name="Department of Homeland Security",
            subagency_name="Federal Emergency Management Agency",
            recommended_label="Public-source risk indicator — identity corroborated, contract-data review required",
            recommended_next_step="Review award file for anomaly context.",
            checked_source_count=3,
            matched_source_count=1,
            top_evidence_snippets=["[USASpending] ACME CORP — Award amount: $500,000"],
        )
        return [rc]

    def test_all_output_files_created(self):
        candidates = self._make_candidates()
        run_meta = {"run_at": "2026-01-01T00:00:00Z", "input_dir": "/tmp/test"}
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = write_all(candidates, tmpdir, run_meta, strict_safety=False)
            self.assertIn("reviewer_queue", paths)
            self.assertIn("reviewer_summary", paths)
            self.assertIn("high_priority_agency_file_review_csv", paths)
            self.assertIn("high_priority_agency_file_review_md", paths)
            self.assertIn("reviewer_index", paths)
            self.assertIn("run_manifest", paths)
            for path in paths.values():
                self.assertTrue(os.path.isfile(path), f"Missing: {path}")
            # Check packet was written
            packets_dir = os.path.join(tmpdir, "packets")
            self.assertTrue(os.path.isdir(packets_dir))
            packet_files = os.listdir(packets_dir)
            self.assertEqual(len(packet_files), 1)

    def test_high_priority_agency_file_review_csv_created(self):
        candidates = self._make_candidates()
        candidates[0].high_suspicion_score = 55.0
        candidates[0].reporter_methodology_stage = "agency_file_review_candidate"
        candidates[0].public_corroboration_supports_theory = True
        candidates[0].benign_explanation_strength = "weak"
        candidates[0].amount_at_issue = 1_500_000
        candidates[0].amount_at_issue_source = "test.subaward_amount"
        candidates[0].materiality_threshold = 1_000_000
        candidates[0].meets_materiality_threshold = True
        candidates[0].materiality_reason = "Test amount meets threshold."
        candidates[0].identity_confidence = "high"
        candidates[0].agency_file_questions = ["Review award file."]
        candidates[0].load_bearing_claim_identified = True
        candidates[0].load_bearing_claim_text = "J&A states prior exact services."
        candidates[0].load_bearing_claim_type = "incumbent_or_prior_performance_claim"
        candidates[0].load_bearing_claim_corrob_status = "uncorroborated"
        candidates[0].vendor_capability_mismatch = True
        candidates[0].capability_gap_score = 70
        candidates[0].negative_searches_documented = True
        candidates[0].negative_search_sources = ["usaspending_prime_awards", "usaspending_subawards_ffata", "industry_registry"]
        candidates[0].ardent_style_stack_score = 85
        candidates[0].high_confidence_public_record_case = True
        candidates[0].recommended_review_label = "high_priority_agency_file_review_candidate"
        candidates[0].confidence_band = "very_high_public_record_only"
        run_meta = {"run_at": "2026-01-01T00:00:00Z", "input_dir": "/tmp/test"}
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = write_all(candidates, tmpdir, run_meta)
            csv_path = paths["high_priority_agency_file_review_csv"]
            self.assertTrue(os.path.isfile(csv_path))
            with open(csv_path, newline="") as fh:
                rows = list(csv.DictReader(fh))
            self.assertEqual(rows[0]["reporter_methodology_stage"], "agency_file_review_candidate")

    def test_reviewer_index_json_structure(self):
        candidates = self._make_candidates()
        run_meta = {"run_at": "2026-01-01T00:00:00Z", "input_dir": "/tmp/test"}
        with tempfile.TemporaryDirectory() as tmpdir:
            write_all(candidates, tmpdir, run_meta)
            index_path = os.path.join(tmpdir, "reviewer_index.json")
            with open(index_path) as fh:
                index = json.load(fh)
            self.assertEqual(index["total"], 1)
            self.assertEqual(len(index["candidates"]), 1)
            self.assertEqual(index["candidates"][0]["candidate_id"], "CAND-001")


class TestMaterialityThreshold(unittest.TestCase):
    def _candidate(self, candidate_id: str, amount: float = 0.0, *, meets: bool = False) -> ReviewCandidate:
        return ReviewCandidate(
            candidate_id=candidate_id,
            entity_name=f"{candidate_id} ENTITY",
            candidate_type="relationship",
            review_bucket="tier2_ready",
            review_status="needs_review",
            priority_score=90.0,
            high_suspicion_score=80.0,
            anomaly_score=1.0,
            reporter_methodology_stage="agency_file_review_candidate",
            public_corroboration_supports_theory=True,
            false_positive_risk="low",
            benign_explanation_supported=False,
            benign_explanation_strength="weak",
            amount_at_issue=amount,
            amount_at_issue_source="test.subaward_amount" if amount else "",
            materiality_threshold=1_000_000,
            meets_materiality_threshold=meets,
            materiality_reason="Test amount meets threshold." if meets else "No supported amount-at-issue field found.",
            recommended_label="Public-source anomaly triage candidate",
            recommended_next_step="Review agency award file.",
            is_dhs_linked=True,
            dhs_component="CBP",
            dhs_link_reason="Test DHS linkage.",
            agency_name="Department of Homeland Security",
            subagency_name="Customs and Border Protection",
            load_bearing_claim_identified=True,
            load_bearing_claim_text="J&A states prior exact services.",
            load_bearing_claim_type="incumbent_or_prior_performance_claim",
            load_bearing_claim_corrob_status="uncorroborated",
            vendor_capability_mismatch=True,
            capability_gap_score=70,
            negative_searches_documented=True,
            negative_search_sources=["usaspending_prime_awards", "usaspending_subawards_ffata", "industry_registry"],
            ardent_style_stack_score=85,
            high_confidence_public_record_case=True,
            high_confidence_reason="Test Ardent-style stack.",
            confidence_band="very_high_public_record_only",
            recommended_review_label="high_priority_agency_file_review_candidate",
        )

    def _read_csv(self, path: str) -> list[dict[str, str]]:
        with open(path, newline="", encoding="utf-8") as fh:
            return list(csv.DictReader(fh))

    def test_material_candidate_with_strong_methodology_appears_in_high_priority_export(self):
        candidate = self._candidate("MATERIAL-1", 1_250_000, meets=True)
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = write_all([candidate], tmpdir, {"run_at": "2026-01-01T00:00:00Z"})
            rows = self._read_csv(paths["high_priority_agency_file_review_csv"])
        self.assertEqual([row["candidate_id"] for row in rows], ["MATERIAL-1"])
        self.assertEqual(rows[0]["amount_at_issue_source"], "test.subaward_amount")

    def test_below_threshold_candidate_stays_in_queue_but_not_high_priority(self):
        below = self._candidate("BELOW-1", 999_999, meets=False)
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = write_all([below], tmpdir, {"run_at": "2026-01-01T00:00:00Z"})
            high_rows = self._read_csv(paths["high_priority_agency_file_review_csv"])
            queue_rows = self._read_csv(paths["reviewer_queue"])
        self.assertEqual(high_rows, [])
        self.assertEqual([row["candidate_id"] for row in queue_rows], ["BELOW-1"])

    def test_no_reliable_amount_does_not_appear_in_high_priority_export(self):
        candidate = self._candidate("NO-AMOUNT")
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = write_all([candidate], tmpdir, {"run_at": "2026-01-01T00:00:00Z"})
            rows = self._read_csv(paths["high_priority_agency_file_review_csv"])
        self.assertEqual(rows, [])

    def test_amount_at_issue_source_populated_when_amount_found(self):
        rc = ReviewCandidate(candidate_id="AMOUNT-SOURCE", raw={"subaward_amount": "$1,234,567.89"})
        apply_materiality(rc, threshold=1_000_000)
        self.assertEqual(rc.amount_at_issue, 1_234_567.89)
        self.assertEqual(rc.amount_at_issue_source, "enriched.subaward_amount")
        self.assertTrue(rc.meets_materiality_threshold)

    def test_cli_min_high_priority_amount_overrides_default(self):
        old_argv = sys.argv[:]
        try:
            sys.argv = [
                "run_automatic_review.py",
                "--input-dir",
                "outputs/example",
                "--min-high-priority-amount",
                "5000000",
            ]
            args = parse_args()
        finally:
            sys.argv = old_argv
        self.assertEqual(args.min_high_priority_amount, 5_000_000)

    def test_materiality_alone_cannot_override_benign_explanation(self):
        candidate = self._candidate("BENIGN-MATERIAL", 25_000_000, meets=True)
        candidate.benign_explanation_supported = True
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = write_all([candidate], tmpdir, {"run_at": "2026-01-01T00:00:00Z"})
            rows = self._read_csv(paths["high_priority_agency_file_review_csv"])
        self.assertEqual(rows, [])

    def test_materiality_alone_cannot_override_missing_theory_support(self):
        candidate = self._candidate("NO-THEORY", 25_000_000, meets=True)
        candidate.public_corroboration_supports_theory = False
        candidate.high_confidence_public_record_case = False
        candidate.recommended_review_label = "tier3_contract_only"
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = write_all([candidate], tmpdir, {"run_at": "2026-01-01T00:00:00Z"})
            rows = self._read_csv(paths["high_priority_agency_file_review_csv"])
        self.assertEqual(rows, [])

    def test_custom_export_threshold_can_include_lower_amount(self):
        candidate = self._candidate("CUSTOM-THRESHOLD", 750_000, meets=True)
        candidate.materiality_threshold = 500_000
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = write_all(
                [candidate],
                tmpdir,
                {"run_at": "2026-01-01T00:00:00Z"},
                min_high_priority_amount=500_000,
            )
            rows = self._read_csv(paths["high_priority_agency_file_review_csv"])
        self.assertEqual([row["candidate_id"] for row in rows], ["CUSTOM-THRESHOLD"])

    def test_packet_materiality_language_is_safe(self):
        candidate = self._candidate("SAFE-MATERIAL", 2_000_000, meets=True)
        packet = build_packet(candidate, strict_safety=True)
        self.assertIn("Materiality Check", packet)
        lowered = packet.lower()
        for forbidden in ["fraud confirmed", "confirms fraud", "guilty", "liable", "criminal", "corrupt"]:
            self.assertNotIn(forbidden, lowered)


class TestDhsReviewRequirements(unittest.TestCase):
    def _read_csv(self, path: str) -> list[dict[str, str]]:
        with open(path, newline="", encoding="utf-8") as fh:
            return list(csv.DictReader(fh))

    def _dhs_candidate(self, candidate_id: str = "DHS-1") -> ReviewCandidate:
        rc = ReviewCandidate(
            candidate_id=candidate_id,
            entity_name="PRIME LLC -> SUB LLC",
            candidate_type="relationship",
            anomaly_score=95,
            tier_after_suggested="Tier 2 - public-source corroboration found, requires analyst review",
            review_bucket="tier2_ready",
            review_status="unresolved",
            priority_score=92,
            high_suspicion_score=88,
            amount_at_issue=2_500_000,
            amount_at_issue_source="test.subaward_amount",
            materiality_threshold=1_000_000,
            meets_materiality_threshold=True,
            materiality_reason="Test amount meets threshold.",
            public_corroboration_supports_theory=True,
            reporter_methodology_stage="agency_file_review_candidate",
            tier2_eligible_evidence_count=1,
            strongest_corroboration_scope="anomaly_context_specific",
            exact_award_match_found=True,
            anomaly_context_match_found=True,
            false_positive_risk="low",
            benign_explanation_supported=False,
            benign_explanation_strength="weak",
            agency_name="Department of Homeland Security",
            subagency_name="Federal Emergency Management Agency",
            is_dhs_linked=True,
            dhs_component="FEMA",
            dhs_link_reason="Test DHS linkage.",
            key_reasons=["DHS-linked contract", "external anomaly-context corroboration"],
            deeper_research_needed=True,
            deeper_research_queries=['"SUB LLC" "70FAKE24F0001"'],
            agency_file_questions=["Review DHS award file."],
            load_bearing_claim_identified=True,
            load_bearing_claim_text="J&A states prior exact services.",
            load_bearing_claim_type="incumbent_or_prior_performance_claim",
            load_bearing_claim_corrob_status="uncorroborated",
            vendor_capability_mismatch=True,
            capability_gap_score=70,
            negative_searches_documented=True,
            negative_search_sources=["usaspending_prime_awards", "usaspending_subawards_ffata", "industry_registry"],
            ardent_style_stack_score=85,
            high_confidence_public_record_case=True,
            high_confidence_reason="Test Ardent-style stack.",
            confidence_band="very_high_public_record_only",
            recommended_review_label="high_priority_agency_file_review_candidate",
        )
        return rc

    def test_dhs_linked_candidate_appears_in_dhs_high_priority_export(self):
        candidate = self._dhs_candidate()
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = write_all([candidate], tmpdir, {"run_at": "2026-01-01T00:00:00Z"})
            rows = self._read_csv(paths["high_priority_dhs_agency_file_review_csv"])
        self.assertEqual([row["candidate_id"] for row in rows], ["DHS-1"])
        self.assertEqual(rows[0]["is_dhs_linked"], "True")

    def test_non_dhs_candidate_excluded_from_dhs_high_priority_but_remains_in_queue(self):
        candidate = self._dhs_candidate("NON-DHS")
        candidate.is_dhs_linked = False
        candidate.dhs_component = ""
        candidate.dhs_link_reason = "No DHS agency or component term was found."
        candidate.agency_name = "Department of Defense"
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = write_all([candidate], tmpdir, {"run_at": "2026-01-01T00:00:00Z"})
            high_rows = self._read_csv(paths["high_priority_dhs_agency_file_review_csv"])
            queue_rows = self._read_csv(paths["reviewer_queue"])
        self.assertEqual(high_rows, [])
        self.assertEqual([row["candidate_id"] for row in queue_rows], ["NON-DHS"])

    def test_dhs_aliases_set_dhs_linkage(self):
        aliases = [
            ("Federal Emergency Management Agency", "FEMA"),
            ("USCG", "U.S. Coast Guard"),
            ("CBP", "CBP"),
            ("Transportation Security Administration", "TSA"),
            ("CISA", "CISA"),
            ("Immigration and Customs Enforcement", "ICE"),
            ("Secret Service", "Secret Service"),
        ]
        for text, expected_component in aliases:
            rc = ReviewCandidate(candidate_id=text, raw={"agency_name": text})
            apply_dhs_linkage(rc)
            self.assertTrue(rc.is_dhs_linked, text)
            self.assertEqual(rc.dhs_component, expected_component)

    def test_dhs_high_amount_failed_lookup_creates_deeper_research_without_tier2(self):
        rc = ReviewCandidate(
            candidate_id="DHS-NOMATCH",
            entity_name="PRIME LLC -> SUB LLC",
            candidate_type="relationship",
            anomaly_score=95,
            flag_groups_hit="value_or_pass_through",
            flags_fired="high_pass_through_ratio; limited_competition",
            amount_at_issue=3_000_000,
            materiality_threshold=1_000_000,
            meets_materiality_threshold=True,
            is_dhs_linked=True,
            dhs_component="CBP",
            agency_name="Department of Homeland Security",
            subagency_name="Customs and Border Protection",
            false_positive_risk="low",
            evidence_records=[
                {
                    "candidate_id": "DHS-NOMATCH",
                    "source_name": "USASpending",
                    "evidence_origin": "external_checked_source",
                    "status": "http_error_503",
                    "matched": False,
                    "evidence_type": "request_error",
                    "notes": "transient source error, requires source validation",
                }
            ],
        )
        apply_rules(rc)
        apply_deeper_research(rc)
        self.assertTrue(rc.deeper_research_needed)
        self.assertFalse(rc.public_corroboration_supports_theory)
        self.assertNotEqual(rc.review_bucket, "tier2_ready")
        self.assertEqual(rc.reporter_methodology_stage, "identity_verified")
        self.assertGreater(rc.high_suspicion_score, 0)
        self.assertIn("high dollar materiality", rc.deeper_research_reason)

    def test_deeper_queries_include_entity_names_and_award_ids(self):
        rc = ReviewCandidate(
            candidate_id="QUERY-1",
            entity_name="PRIME LLC -> SUB LLC",
            prime_entity_name="PRIME LLC",
            subawardee_entity_name="SUB LLC",
            raw={"candidate_award_identifiers_used": "70B02C25F00000140"},
            is_dhs_linked=True,
            dhs_component="Coast Guard",
            amount_at_issue=1_500_000,
            materiality_threshold=1_000_000,
            meets_materiality_threshold=True,
            anomaly_score=90,
        )
        apply_deeper_research(rc)
        query_text = "\n".join(rc.deeper_research_queries)
        self.assertIn('"PRIME LLC"', query_text)
        self.assertIn('"SUB LLC"', query_text)
        self.assertIn('"70B02C25F00000140"', query_text)

    def test_same_uei_artifact_blocked_even_if_dhs_and_material(self):
        artifact = self._dhs_candidate("DHS-SAME-UEI")
        artifact.entity_name = "SAME LLC -> SAME LLC"
        artifact.prime_uei = "ABC123ABC123"
        artifact.subawardee_uei = "ABC123ABC123"
        apply_rules(artifact)
        apply_deeper_research(artifact)
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = write_all([artifact], tmpdir, {"run_at": "2026-01-01T00:00:00Z"})
            rows = self._read_csv(paths["high_priority_dhs_agency_file_review_csv"])
        self.assertEqual(rows, [])
        self.assertTrue(artifact.same_entity_artifact)
        self.assertFalse(artifact.public_corroboration_supports_theory)

    def test_dhs_packet_and_export_language_avoid_restricted_phrases(self):
        candidate = self._dhs_candidate()
        packet = build_packet(candidate, strict_safety=True)
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = write_all([candidate], tmpdir, {"run_at": "2026-01-01T00:00:00Z"}, strict_safety=True)
            output_text = packet
            for key in ["high_priority_dhs_agency_file_review_md", "high_priority_agency_file_review_md"]:
                with open(paths[key], encoding="utf-8") as fh:
                    output_text += "\n" + fh.read()
        lowered = output_text.lower()
        for phrase in ["fraud confirmed", "confirms fraud", "guilty", "liable", "criminal", "corrupt"]:
            self.assertNotIn(phrase, lowered)


# ---------------------------------------------------------------------------
# Test 11: hardened false-positive controls
# ---------------------------------------------------------------------------
class TestReviewerHardening(unittest.TestCase):
    def _relationship_evidence(
        self,
        *,
        candidate_id="CADMUS-1",
        prime_uei="J12XM5J2C1R4",
        sub_uei="J12XM5J2C1R4",
        source="USASpending",
        scope="relationship_specific",
        basis="relationship_context",
        note="External USAspending record references the candidate relationship.",
    ):
        return [
            {
                "candidate_id": candidate_id,
                "evidence_origin": "external_checked_source",
                "matched": "True",
                "source_name": source,
                "subject_role": "prime",
                "subject_name": "CADMUS CONCOURSE JV, LLC",
                "subject_uei": prime_uei,
                "relationship_label": "CADMUS CONCOURSE JV, LLC -> CADMUS CONCOURSE JV LLC",
                "corroboration_scope": scope,
                "match_basis": basis,
                "tier_relevance": "high",
                "url": "https://www.usaspending.gov/award/CONT_AWD_TEST/",
                "raw_reference": "CONT_AWD_TEST",
                "note": note,
                "notes": note,
                "title": "CADMUS CONCOURSE JV, LLC | CONT_AWD_TEST",
            },
            {
                "candidate_id": candidate_id,
                "evidence_origin": "external_checked_source",
                "matched": "True",
                "source_name": source,
                "subject_role": "subawardee",
                "subject_name": "CADMUS CONCOURSE JV LLC",
                "subject_uei": sub_uei,
                "relationship_label": "CADMUS CONCOURSE JV, LLC -> CADMUS CONCOURSE JV LLC",
                "corroboration_scope": scope,
                "match_basis": basis,
                "tier_relevance": "high",
                "url": "https://www.usaspending.gov/award/CONT_AWD_TEST/",
                "raw_reference": "CONT_AWD_TEST",
                "note": note,
                "notes": note,
                "title": "CADMUS CONCOURSE JV LLC | CONT_AWD_TEST",
            },
        ]

    def _cadmus_rc(self, evidence=None) -> ReviewCandidate:
        rc = ReviewCandidate(
            candidate_id="CADMUS-1",
            entity_name="CADMUS CONCOURSE JV, LLC -> CADMUS CONCOURSE JV LLC",
            uei="J12XM5J2C1R4",
            candidate_type="relationship",
            anomaly_score=100,
            tier_after_suggested="Tier 2 - public-source corroboration found, requires analyst review",
            external_corroboration_found=True,
            strongest_corroboration_scope="relationship_specific",
            tier2_eligible_evidence_count=2,
            relationship_match_found=True,
            exact_award_match_found=False,
            anomaly_context_match_found=False,
            false_positive_risk="low",
            benign_explanation_supported=False,
            flags_fired="same_prime_and_sub_uei; data_quality_warning",
            unresolved_questions="Address validation unresolved.",
            evidence_records=evidence or self._relationship_evidence(),
        )
        return rc

    def test_same_uei_same_normalized_name_usaspending_only_blocks_tier2(self):
        rc = self._cadmus_rc()
        apply_rules(rc)
        self.assertNotEqual(rc.review_bucket, "tier2_ready")
        self.assertEqual(rc.review_status, "possible_benign")
        self.assertEqual(rc.false_positive_risk, "high")
        self.assertTrue(rc.benign_explanation_supported)
        self.assertEqual(rc.recommended_label, "Likely same-UEI / self-reference data artifact")
        self.assertIn("same-UEI prime/subawardee", rc.unresolved_questions)

    def test_cadmus_like_case_becomes_possible_benign(self):
        rc = self._cadmus_rc()
        apply_rules(rc)
        self.assertIn(rc.review_bucket, {"tier3_corroborated", "tier3_contract_only"})
        self.assertEqual(rc.review_status, "possible_benign")
        self.assertFalse(rc.relationship_match_found)

    def test_same_uei_different_name_blocks_tier2_without_enforcement_evidence(self):
        evidence = self._relationship_evidence(sub_uei="SAMEUEI12345")
        for row in evidence:
            row["subject_uei"] = "SAMEUEI12345"
            row["relationship_label"] = "PRIME ALPHA LLC -> BETA SERVICES LLC"
        rc = ReviewCandidate(
            candidate_id="SAME-DIFF",
            entity_name="PRIME ALPHA LLC -> BETA SERVICES LLC",
            uei="SAMEUEI12345",
            candidate_type="relationship",
            anomaly_score=90,
            tier_after_suggested="Tier 2 - public-source corroboration found, requires analyst review",
            external_corroboration_found=True,
            strongest_corroboration_scope="relationship_specific",
            tier2_eligible_evidence_count=2,
            relationship_match_found=True,
            false_positive_risk="low",
            evidence_records=evidence,
        )
        apply_rules(rc)
        self.assertNotEqual(rc.review_bucket, "tier2_ready")
        self.assertEqual(rc.recommended_label, "Same-UEI identity-resolution issue")
        self.assertIn(rc.false_positive_risk, {"medium", "high"})

    def test_duplicated_evidence_counted_once(self):
        records = self._relationship_evidence()
        deduped = deduplicate_records(records + [dict(records[0]), dict(records[1])])
        self.assertEqual(len(deduped), 1)

    def test_relationship_specific_usaspending_only_needs_different_ueis(self):
        evidence = self._relationship_evidence(prime_uei="PRIMEUEI1111", sub_uei="SUBUEI222222")
        for row in evidence:
            row["relationship_label"] = "PRIME LLC -> SUB LLC"
            row["subject_name"] = "PRIME LLC" if row["subject_role"] == "prime" else "SUB LLC"
        rc = ReviewCandidate(
            candidate_id="DIFF-UEI",
            entity_name="PRIME LLC -> SUB LLC",
            candidate_type="relationship",
            anomaly_score=90,
            tier_after_suggested="Tier 2 - public-source corroboration found, requires analyst review",
            external_corroboration_found=True,
            strongest_corroboration_scope="relationship_specific",
            relationship_match_found=True,
            false_positive_risk="low",
            evidence_records=evidence,
        )
        apply_rules(rc)
        self.assertEqual(rc.review_bucket, "tier2_ready")

    def test_high_priority_agency_file_review_created_and_ranks_cleaner_candidate(self):
        artifact = self._cadmus_rc()
        clean = ReviewCandidate(
            candidate_id="CLEAN-1",
            entity_name="PRIME LLC -> SUB LLC",
            candidate_type="relationship",
            anomaly_score=100,
            amount_at_issue=2_000_000,
            amount_at_issue_source="test.subaward_amount",
            materiality_threshold=1_000_000,
            meets_materiality_threshold=True,
            materiality_reason="Test amount meets threshold.",
            tier_after_suggested="Tier 2 - public-source corroboration found, requires analyst review",
            false_positive_risk="low",
            exact_award_match_found=True,
            anomaly_context_match_found=True,
            external_corroboration_found=True,
            is_dhs_linked=True,
            dhs_component="TSA",
            dhs_link_reason="Test DHS linkage.",
            agency_name="Department of Homeland Security",
            subagency_name="Transportation Security Administration",
            evidence_records=[
                {
                    "candidate_id": "CLEAN-1",
                    "evidence_origin": "external_checked_source",
                    "matched": "True",
                    "source_name": "USASpending",
                    "corroboration_scope": "award_specific",
                    "match_basis": "award_id_exact",
                    "tier_relevance": "high",
                    "url": "https://www.usaspending.gov/award/CONT_AWD_CLEAN/",
                    "raw_reference": "CONT_AWD_CLEAN",
                    "note": "External source record exactly matches the candidate award and supports anomaly-context review.",
                },
                {
                    "candidate_id": "CLEAN-1",
                    "evidence_origin": "external_checked_source",
                    "matched": "True",
                    "source_name": "USASpending",
                    "corroboration_scope": "anomaly_relevant",
                    "match_basis": "anomaly_context",
                    "tier_relevance": "high",
                    "url": "https://www.usaspending.gov/award/CONT_AWD_CLEAN/",
                    "raw_reference": "CONT_AWD_CLEAN",
                    "note": "External source record is tied to the candidate award and anomaly context.",
                },
            ],
        )
        apply_rules(artifact)
        apply_rules(clean)
        clean.load_bearing_claim_identified = True
        clean.load_bearing_claim_text = "J&A states prior exact services."
        clean.load_bearing_claim_type = "incumbent_or_prior_performance_claim"
        clean.load_bearing_claim_corrob_status = "uncorroborated"
        clean.vendor_capability_mismatch = True
        clean.capability_gap_score = 70
        clean.negative_searches_documented = True
        clean.negative_search_sources = ["usaspending_prime_awards", "usaspending_subawards_ffata", "industry_registry"]
        clean.ardent_style_stack_score = 85
        clean.high_confidence_public_record_case = True
        clean.recommended_review_label = "high_priority_agency_file_review_candidate"
        clean.confidence_band = "very_high_public_record_only"
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = write_all([artifact, clean], tmpdir, {"run_at": "2026-01-01T00:00:00Z"})
            self.assertIn("high_priority_agency_file_review_csv", paths)
            hp_csv = os.path.join(tmpdir, "high_priority_agency_file_review.csv")
            self.assertTrue(os.path.exists(hp_csv))
            with open(hp_csv, newline="", encoding="utf-8") as fh:
                rows = list(csv.DictReader(fh))
            self.assertTrue(rows)
            self.assertEqual(rows[0]["candidate_id"], "CLEAN-1")

    def test_hardened_output_language_avoids_forbidden_phrases(self):
        rc = self._cadmus_rc()
        apply_rules(rc)
        packet = build_packet(rc)
        lowered = packet.lower()
        for phrase in ["fraud confirmed", "confirms fraud", "guilty", "liable"]:
            self.assertNotIn(phrase, lowered)


class TestArdentStyleMethodology(unittest.TestCase):
    def _read_csv(self, path: str) -> list[dict[str, str]]:
        with open(path, newline="", encoding="utf-8") as fh:
            return list(csv.DictReader(fh))

    def _negative(self, source_type: str, source_name: str, note: str) -> dict:
        return {
            "candidate_id": "ARDENT-1",
            "source_type": source_type,
            "source_name": source_name,
            "evidence_origin": "external_checked_source",
            "status": "checked_no_match",
            "matched": False,
            "evidence_type": "no_match",
            "note": note,
            "notes": note,
        }

    def _ardent_rc(self) -> ReviewCandidate:
        rc = ReviewCandidate(
            candidate_id="ARDENT-1",
            entity_name="DHS PRIME LLC -> ARDENT-LIKE SUB LLC",
            candidate_type="relationship",
            anomaly_score=100,
            amount_at_issue=30_000_000,
            amount_at_issue_source="test.subaward_amount",
            materiality_threshold=1_000_000,
            meets_materiality_threshold=True,
            is_dhs_linked=True,
            dhs_component="CBP",
            agency_name="Department of Homeland Security",
            subagency_name="Customs and Border Protection",
            false_positive_risk="low",
            tier_after_suggested="Tier 2 - public-source corroboration found, requires analyst review",
            flags_fired="sole_source; limited_competition; alternate_source; sam_posting_deficiency; capability_mismatch",
            why_flagged_plain_english="Sole-source J&A says prior exact services while a public forecast contradicts incumbent claim.",
            raw={
                "operating_reality_flags": "no_relevant_public_capability_found; company_website_missing_or_thin; headcount_publicly_observed_under_5",
                "website_signal_status": "no_website_found",
                "capability_alignment_score": "20",
                "linkedin_manual_headcount_observed": "1-5",
                "possible_innocent_explanations": "Small private vendor with limited public web presence.",
            },
            evidence_records=[
                self._negative("usaspending_prime_awards", "USASpending", "No prior federal prime contracts found."),
                self._negative("usaspending_subawards_ffata", "USASpending", "No FFATA subaward records found."),
                self._negative("industry_registry", "Industry Registry", "Required industry registry was checked and not found."),
                {
                    "candidate_id": "ARDENT-1",
                    "source_type": "sam_justification_attachment",
                    "source_name": "SAM.gov",
                    "evidence_origin": "external_checked_source",
                    "status": "matched",
                    "matched": True,
                    "evidence_type": "public_record_contradiction",
                    "contradiction_type": "agency_forecast_vs_justification",
                    "note": "Public forecast contradicts the J&A incumbent/prior exact-services claim.",
                    "notes": "Public forecast contradicts the J&A incumbent/prior exact-services claim.",
                    "url": "https://sam.gov/example",
                },
            ],
        )
        apply_rules(rc)
        return rc

    def test_ardent_style_case_becomes_high_confidence_public_record_case(self):
        rc = self._ardent_rc()
        self.assertTrue(rc.high_confidence_public_record_case)
        self.assertEqual(rc.recommended_review_label, "high_priority_agency_file_review_candidate")
        self.assertEqual(rc.confidence_band, "very_high_public_record_only")
        self.assertIn("UNSUPPORTED_LOAD_BEARING_CLAIM", rc.ardent_style_reason_codes)
        self.assertIn("PUBLIC_RECORD_CONTRADICTION", rc.ardent_style_reason_codes)
        packet = build_packet(rc, strict_safety=True)
        self.assertIn("Confirmed via Public Records", packet)
        self.assertIn("Hypothesis Only", packet)
        self.assertIn("Not Found Despite Searching", packet)
        for phrase in ["confirmed fraud", "fraudster", "criminal", "guilty", "illegal scheme"]:
            self.assertNotIn(phrase, packet.lower())

    def test_generic_web_presence_false_positive_does_not_support_theory(self):
        rc = ReviewCandidate(
            candidate_id="GENERIC-WEB",
            entity_name="GENERIC WEB LLC",
            anomaly_score=80,
            is_dhs_linked=True,
            amount_at_issue=5_000_000,
            materiality_threshold=1_000_000,
            tier_after_suggested="Tier 2",
            false_positive_risk="low",
            evidence_records=[
                {
                    "candidate_id": "GENERIC-WEB",
                    "source_name": "Web search",
                    "evidence_origin": "external_checked_source",
                    "matched": True,
                    "evidence_type": "web_presence",
                    "corroboration_scope": "identity_only",
                    "match_basis": "normalized_name_with_award_context",
                    "tier_relevance": "low",
                    "note": "Company website found.",
                    "url": "https://example.test",
                },
                {
                    "candidate_id": "GENERIC-WEB",
                    "source_name": "SAM.gov",
                    "evidence_origin": "external_checked_source",
                    "matched": True,
                    "evidence_type": "entity_registration",
                    "corroboration_scope": "identity_only",
                    "match_basis": "uei_exact",
                    "tier_relevance": "low",
                    "note": "Generic SAM registration found.",
                    "url": "https://sam.gov/example",
                },
            ],
        )
        apply_rules(rc)
        self.assertFalse(rc.public_corroboration_supports_theory)
        self.assertFalse(rc.high_confidence_public_record_case)

    def test_negative_searches_only_include_checked_sources(self):
        rc = ReviewCandidate(
            candidate_id="NEGATIVE-1",
            entity_name="NEGATIVE LLC",
            evidence_records=[
                self._negative("usaspending_prime_awards", "USASpending", "No prior federal contracts found."),
            ],
        )
        apply_rules(rc)
        self.assertEqual(len(rc.not_found_despite_searching), 1)
        self.assertIn("usaspending_prime_awards", rc.not_found_despite_searching[0])
        self.assertIn("state_license_or_registry", rc.source_checklist_missing)
        self.assertFalse(any("state_license_or_registry" in item for item in rc.not_found_despite_searching))

    def test_strong_benign_explanation_blocks_high_priority_label(self):
        rc = self._ardent_rc()
        rc.evidence_records = [record for record in rc.evidence_records if record.get("evidence_type") != "public_record_contradiction"]
        rc.public_record_contradiction_found = False
        rc.public_record_contradiction_type = ""
        rc.public_record_contradiction_summary = ""
        rc.contradiction_sources = []
        rc.why_flagged_plain_english = "Sole-source J&A says prior exact services; loaded values may reflect an order/modification mismatch."
        rc.raw["possible_innocent_explanations"] = "IDV delivery order value mismatch explains the loaded prime/subaward difference for an established vendor."
        apply_rules(rc)
        self.assertTrue(rc.benign_explanation_supported)
        self.assertNotEqual(rc.recommended_review_label, "high_priority_agency_file_review_candidate")

    def test_dhs_and_materiality_exports(self):
        high = self._ardent_rc()
        non_dhs = self._ardent_rc()
        non_dhs.candidate_id = "NON-DHS-ARDENT"
        non_dhs.is_dhs_linked = False
        below = self._ardent_rc()
        below.candidate_id = "BELOW-ARDENT"
        below.amount_at_issue = 999_999
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = write_all([high, non_dhs, below], tmpdir, {"run_at": "2026-01-01T00:00:00Z"})
            high_rows = self._read_csv(paths["high_priority_agency_file_review_csv"])
            dhs_rows = self._read_csv(paths["high_priority_dhs_agency_file_review_csv"])
            queue_rows = self._read_csv(paths["reviewer_queue"])
        self.assertEqual([row["candidate_id"] for row in high_rows], ["ARDENT-1"])
        self.assertEqual([row["candidate_id"] for row in dhs_rows], ["ARDENT-1"])
        self.assertIn("BELOW-ARDENT", [row["candidate_id"] for row in queue_rows])

    def test_language_safety_for_high_priority_outputs(self):
        rc = self._ardent_rc()
        with tempfile.TemporaryDirectory() as tmpdir:
            paths = write_all([rc], tmpdir, {"run_at": "2026-01-01T00:00:00Z"}, strict_safety=True)
            text = ""
            for key in ["high_priority_agency_file_review_md", "high_priority_dhs_agency_file_review_md", "ardent_style_methodology_summary_md"]:
                with open(paths[key], encoding="utf-8") as fh:
                    text += "\n" + fh.read()
        lowered = text.lower()
        for phrase in ["confirmed fraud", "fraudster", "criminal", "guilty", "illegal scheme"]:
            self.assertNotIn(phrase, lowered)


if __name__ == "__main__":
    unittest.main()
