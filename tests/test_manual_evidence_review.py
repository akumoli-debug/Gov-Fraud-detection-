from __future__ import annotations

import sys
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from workflows.run_manual_evidence_review import _score_candidate


def _candidate(**overrides):
    row = {
        "candidate_id": "candidate-1",
        "recipient_name": "Example Vendor LLC",
        "award_id": "CONT_AWD_TEST",
        "amount_at_issue": "2000000",
        "dhs_component": "DHS",
    }
    row.update(overrides)
    return row


def _reviewer(**overrides):
    row = {
        "candidate_id": "candidate-1",
        "entity_name": "Example Vendor LLC",
        "is_dhs_linked": "True",
        "amount_at_issue": "2000000",
        "false_positive_risk": "low",
    }
    row.update(overrides)
    return row


def _finding(**overrides):
    row = {
        "candidate_id": "candidate-1",
        "research_question": "Example Vendor LLC capability claim",
        "source_type": "court_record",
        "source_name": "Court docket",
        "source_url": "",
        "search_performed": "True",
        "finding_type": "public_record_contradiction",
        "finding_summary": "Public record conflicts with a load-bearing claim.",
        "supports_suspicious_theory": "True",
        "supports_benign_explanation": "",
        "contradiction_found": "True",
        "capability_mismatch_found": "",
        "negative_search_documented": "",
        "procurement_process_issue_found": "",
        "reliability": "high",
        "reviewer_notes": "",
    }
    row.update(overrides)
    return row


def _score(rows, reviewer=None):
    return _score_candidate(_candidate(), reviewer or _reviewer(), rows, 1_000_000)


class ManualEvidenceReviewTests(unittest.TestCase):
    def test_blank_rows_do_not_count(self):
        scored = _score([{"candidate_id": "candidate-1"}])
        self.assertEqual(scored["manual_evidence_rows_counted"], 0)
        self.assertEqual(scored["manual_review_label"], "deeper_research_needed")
        self.assertIn("no search_performed rows", scored["hard_blockers"])

    def test_search_performed_false_rows_do_not_count(self):
        scored = _score([_finding(search_performed="False")])
        self.assertEqual(scored["manual_evidence_rows_counted"], 0)
        self.assertEqual(scored["manual_review_label"], "deeper_research_needed")

    def test_rows_without_source_are_blocked(self):
        scored = _score([_finding(source_name="", source_url="")])
        self.assertEqual(scored["manual_evidence_rows_counted"], 0)
        self.assertEqual(scored["manual_review_label"], "deeper_research_needed")
        self.assertIn("no public source URL or source name", scored["hard_blockers"])

    def test_one_contradiction_promotes_only_to_public_record_case(self):
        scored = _score([_finding()])
        self.assertEqual(scored["manual_evidence_rows_counted"], 1)
        self.assertEqual(scored["manual_review_label"], "public_record_contradiction_case")

    def test_high_priority_requires_full_manual_stack(self):
        rows = [
            _finding(
                source_type="court_record",
                source_name="Court docket",
                finding_type="public_record_contradiction",
                contradiction_found="True",
                reliability="high",
            ),
            _finding(
                source_type="state_license_or_registry",
                source_name="State licensing registry",
                finding_type="required_registration_absent",
                finding_summary="No license registration found for the load-bearing capability claim.",
                contradiction_found="",
                negative_search_documented="True",
                reliability="medium",
            ),
        ]
        scored = _score(rows)
        self.assertEqual(scored["manual_review_label"], "high_priority_agency_file_review_candidate")
        self.assertEqual(scored["independent_public_source_count"], 2)

    def test_strong_benign_evidence_prevents_promotion(self):
        rows = [
            _finding(),
            _finding(
                source_type="sam_entity",
                source_name="SAM.gov",
                finding_type="benign_explanation_supported",
                finding_summary="Registration record supports a benign explanation.",
                supports_suspicious_theory="",
                supports_benign_explanation="True",
                contradiction_found="",
                reliability="high",
            ),
        ]
        scored = _score(rows)
        self.assertEqual(scored["manual_review_label"], "deeper_research_needed")
        self.assertTrue(scored["strong_benign_explanation_found"])

    def test_same_uei_blocker_prevents_promotion(self):
        scored = _score([_finding()], reviewer=_reviewer(false_positive_risk="same UEI self-reference artifact"))
        self.assertEqual(scored["manual_review_label"], "deeper_research_needed")
        self.assertLessEqual(scored["manual_evidence_stack_score"], 30)
        self.assertIn("same UEI/self-reference/name-normalization artifact", scored["hard_blockers"])

    def test_duplicate_usaspending_only_evidence_prevents_high_priority(self):
        rows = [
            _finding(
                source_type="usaspending",
                source_name="USASpending award profile",
                finding_type="public_record_contradiction",
                reliability="high",
            ),
            _finding(
                source_type="usaspending",
                source_url="https://www.usaspending.gov/award/example",
                source_name="",
                finding_type="required_registration_absent",
                finding_summary="No registration-related support for the load-bearing claim.",
                contradiction_found="",
                negative_search_documented="True",
                reliability="medium",
            ),
        ]
        scored = _score(rows)
        self.assertNotEqual(scored["manual_review_label"], "high_priority_agency_file_review_candidate")
        self.assertIn("only USAspending duplicate evidence", scored["hard_blockers"])


if __name__ == "__main__":
    unittest.main()
