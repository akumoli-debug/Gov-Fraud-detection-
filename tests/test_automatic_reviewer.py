"""Tests for the automatic reviewer layer (src/reviewer/)."""

from __future__ import annotations

import json
import os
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
    compute_priority,
    assign_labels,
    apply_rules,
)
from src.reviewer.packet_builder import build_packet
from src.reviewer.exports import write_all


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
        # base 0.3 - benign 0.15 = 0.15
        self.assertLess(score, 0.25)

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
        self.assertLessEqual(score, 1.0)
        self.assertGreaterEqual(score, 0.0)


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

    def test_packet_strict_safety_blocks_restricted(self):
        rc = self._make_rc()
        rc.why_flagged_plain_english = "This is a fraudulent scheme."
        with self.assertRaises(Exception):
            build_packet(rc, strict_safety=True)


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
            self.assertIn("reviewer_index", paths)
            self.assertIn("run_manifest", paths)
            for path in paths.values():
                self.assertTrue(os.path.isfile(path), f"Missing: {path}")
            # Check packet was written
            packets_dir = os.path.join(tmpdir, "packets")
            self.assertTrue(os.path.isdir(packets_dir))
            packet_files = os.listdir(packets_dir)
            self.assertEqual(len(packet_files), 1)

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


if __name__ == "__main__":
    unittest.main()
