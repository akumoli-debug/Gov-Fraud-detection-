"""
Tests for the automated public evidence review layer.

Covers:
  1. Confirmed clean relationship with matching subaward amount
  2. Amount mismatch / data-quality issue
  3. Public capability evidence found
  4. No capability evidence found but no contradiction
  5. Negative searches completed with no hits
  6. Contradiction hit increases priority
  7. Offline mode does not treat unsearched sources as negative evidence
  8. TET/Borealis fixed false-positive remains downgraded, not high priority
"""

from __future__ import annotations

import os
import sys
import unittest

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from src.reviewer.evidence_scoring import (
    compute_scores,
    score_award_linkage,
    score_amount_provenance,
    score_capability_support,
    score_negative_search_coverage,
    score_contradiction,
    score_benign_explanation,
    score_public_gap,
    compute_overall_priority,
    EvidenceScores,
)
from src.reviewer.review_decisions import (
    assign_label,
    make_review_decision,
    LABEL_DESCRIPTIONS,
    LABEL_NEXT_STEPS,
)
from src.reviewer.negative_searches import (
    NegativeSearchResult,
    summarize_negative_searches,
    NOT_CHECKED_STATUSES,
)
from src.reviewer.auto_public_review import (
    review_one_candidate,
    compute_summary_stats,
    select_top_10,
)
from src.reviewer.public_search import skipped_sources


# ---------------------------------------------------------------------------
# Shared fixtures
# ---------------------------------------------------------------------------

def _live_matched_record(source_name: str, role: str, confidence: str = "high") -> dict:
    return {
        "source_name": source_name,
        "evidence_role": role,
        "status": "checked",
        "matched": True,
        "confidence": confidence,
        "snippet": "Matched record",
        "notes": "",
        "url": f"https://example.com/{source_name}",
        "query": "test",
        "subject_role": "",
        "subject_name": "",
        "retrieved_at": "2026-01-01T00:00:00+00:00",
    }


def _live_no_match_record(source_name: str, role: str) -> dict:
    return {
        "source_name": source_name,
        "evidence_role": role,
        "status": "checked",
        "matched": False,
        "confidence": "none",
        "snippet": "",
        "notes": "No match",
        "url": "",
        "query": "test",
        "subject_role": "",
        "subject_name": "",
        "retrieved_at": "2026-01-01T00:00:00+00:00",
    }


def _offline_record(source_name: str, role: str) -> dict:
    return {
        "source_name": source_name,
        "evidence_role": role,
        "status": "offline_search_url_generated",
        "matched": False,
        "confidence": "none",
        "snippet": "",
        "notes": "Offline mode",
        "url": "https://example.com/search",
        "query": "test",
        "subject_role": "",
        "subject_name": "",
        "retrieved_at": "2026-01-01T00:00:00+00:00",
    }


def _skipped_record(source_name: str, role: str) -> dict:
    return {
        "source_name": source_name,
        "evidence_role": role,
        "status": "skipped_missing_client",
        "matched": False,
        "confidence": "none",
        "snippet": "",
        "notes": "Client not available",
        "url": "",
        "query": "test",
        "subject_role": "",
        "subject_name": "",
        "retrieved_at": "2026-01-01T00:00:00+00:00",
    }


def _neg_result(source_name: str, checked: bool, matched: bool, hit_type: str = "no_hit") -> NegativeSearchResult:
    status = "checked" if checked else "offline_search_url_generated"
    return NegativeSearchResult(
        source_name=source_name,
        query="Test Entity",
        status=status,
        matched=matched and checked,
        hit_type=hit_type,
        evidence_summary="",
        retrieved_at="2026-01-01T00:00:00+00:00",
    )


def _clean_neg_summary() -> dict:
    return {
        "sources_checked_count": 6,
        "sources_not_checked_count": 0,
        "total_sources_attempted": 6,
        "hit_count": 0,
        "hit_types": [],
        "sources_checked": ["GAO", "CourtListener", "Oversight.gov", "SAM.gov", "DHS OIG", "Debarment web"],
        "sources_not_checked": [],
        "has_any_hit": False,
        "has_exclusion_or_debarment_hit": False,
        "has_litigation_hit": False,
        "has_gao_protest_hit": False,
        "has_dhs_oig_hit": False,
        "has_oversight_mention": False,
    }


def _offline_neg_summary() -> dict:
    return {
        "sources_checked_count": 0,
        "sources_not_checked_count": 6,
        "total_sources_attempted": 6,
        "hit_count": 0,
        "hit_types": [],
        "sources_checked": [],
        "sources_not_checked": ["GAO", "CourtListener", "Oversight.gov", "SAM.gov", "DHS OIG", "Debarment web"],
        "has_any_hit": False,
        "has_exclusion_or_debarment_hit": False,
        "has_litigation_hit": False,
        "has_gao_protest_hit": False,
        "has_dhs_oig_hit": False,
        "has_oversight_mention": False,
    }


# ---------------------------------------------------------------------------
# Test 1: Clean relationship — matching subaward amount
# ---------------------------------------------------------------------------

class TestCleanRelationship(unittest.TestCase):
    """Confirmed clean relationship with matching prime award and subaward."""

    def setUp(self):
        self.evidence = [
            _live_matched_record("USASpending", "prime_award", confidence="high"),
            _live_matched_record("USASpending", "subaward_ffata", confidence="medium"),
            _live_matched_record("SAM.gov", "sam_entity_registration", confidence="high"),
            _live_matched_record("Web search", "capability_evidence", confidence="low"),
            _live_matched_record("Web search", "capability_evidence", confidence="low"),
            _live_matched_record("Web search", "capability_evidence", confidence="low"),
        ]
        # Give each capability record a distinct query so breadth is detected
        self.evidence[3]["query"] = "capability statement federal"
        self.evidence[4]["query"] = "federal contract past performance"
        self.evidence[5]["query"] = "government contractor"

        self.neg_summary = _clean_neg_summary()

    def test_award_linkage_high(self):
        score = score_award_linkage(self.evidence)
        self.assertGreaterEqual(score, 7.0, "Matched prime + subaward should score high on award linkage")

    def test_amount_provenance_clean(self):
        score = score_amount_provenance(
            "clean_reconciled", "subaward_relationship_amount", 500_000.0, 500_000.0,
        )
        self.assertGreaterEqual(score, 8.0, "Clean reconciliation with exact subaward amount should score ≥8")

    def test_capability_support_high(self):
        score = score_capability_support(self.evidence)
        self.assertGreaterEqual(score, 7.0, "Three distinct capability queries matched should score ≥7")

    def test_no_contradiction(self):
        score = score_contradiction(self.evidence, self.neg_summary)
        self.assertEqual(score, 0.0)

    def test_label_basic_relationship(self):
        scores = compute_scores(
            self.evidence, self.neg_summary,
            amount_reconciliation_status="clean_reconciled",
            amount_at_issue_source="subaward_relationship_amount",
            amount_at_issue=500_000.0,
            subaward_amount=500_000.0,
            anomaly_score=0.3,
        )
        label = assign_label(scores)
        self.assertIn(label, {
            "public_records_support_basic_relationship",
            "downgrade_public_records_support_benign_explanation",
        }, f"Clean relationship should not be high-priority; got {label}")

    def test_priority_below_50(self):
        scores = compute_scores(
            self.evidence, self.neg_summary,
            amount_reconciliation_status="clean_reconciled",
            amount_at_issue_source="subaward_relationship_amount",
            amount_at_issue=500_000.0,
            subaward_amount=500_000.0,
            anomaly_score=0.3,
        )
        self.assertLess(scores.overall_review_priority_score, 50.0,
                        "Clean relationship with capability evidence should have priority < 50")


# ---------------------------------------------------------------------------
# Test 2: Amount mismatch / data-quality issue
# ---------------------------------------------------------------------------

class TestAmountMismatch(unittest.TestCase):
    """Amount mismatch or missing provenance drives data-quality label."""

    def test_amount_provenance_warning(self):
        score = score_amount_provenance(
            "amount_mismatch_warning", "entity_aggregate", 5_000_000.0, 500_000.0,
        )
        self.assertLessEqual(score, 4.0, "Mismatch warning should score ≤4")

    def test_amount_provenance_missing(self):
        score = score_amount_provenance("missing_provenance", "", 0.0, 0.0)
        self.assertLessEqual(score, 2.0)

    def test_data_quality_label(self):
        evidence = [
            _live_no_match_record("USASpending", "prime_award"),
        ]
        neg_summary = _clean_neg_summary()
        scores = compute_scores(
            evidence, neg_summary,
            amount_reconciliation_status="amount_mismatch_warning",
            amount_at_issue_source="entity_aggregate",
            amount_at_issue=5_000_000.0,
            subaward_amount=500_000.0,
            anomaly_score=0.5,
        )
        label = assign_label(scores, amount_reconciliation_status="amount_mismatch_warning")
        self.assertIn(label, {
            "amount_or_award_linkage_data_quality_issue",
            "public_record_gap_agency_file_needed",
            "unresolved_public_evidence_deeper_review_needed",
        }, f"Amount mismatch should not produce contradiction or downgrade label; got {label}")


# ---------------------------------------------------------------------------
# Test 3: Public capability evidence found
# ---------------------------------------------------------------------------

class TestCapabilityFound(unittest.TestCase):
    """When capability evidence is found, capability score should be meaningful."""

    def test_capability_found_raises_score(self):
        evidence = [
            _live_matched_record("USASpending", "prime_award"),
            _live_matched_record("Web search", "capability_evidence"),
            _live_matched_record("Web search", "capability_evidence"),
        ]
        evidence[1]["query"] = "capability statement"
        evidence[2]["query"] = "past performance"
        score = score_capability_support(evidence)
        self.assertGreaterEqual(score, 5.0)

    def test_capability_reduces_overall_priority(self):
        evidence_with_cap = [
            _live_matched_record("USASpending", "prime_award"),
            *[
                {**_live_matched_record("Web search", "capability_evidence"), "query": f"query_{i}"}
                for i in range(3)
            ],
        ]
        evidence_without_cap = [
            _live_matched_record("USASpending", "prime_award"),
        ]
        neg = _clean_neg_summary()
        scores_with = compute_scores(evidence_with_cap, neg, anomaly_score=0.5)
        scores_without = compute_scores(evidence_without_cap, neg, anomaly_score=0.5)
        self.assertLessEqual(
            scores_with.overall_review_priority_score,
            scores_without.overall_review_priority_score,
            "Capability evidence should reduce overall priority score",
        )


# ---------------------------------------------------------------------------
# Test 4: No capability evidence found — no contradiction
# ---------------------------------------------------------------------------

class TestNoCapabilityNoContradiction(unittest.TestCase):
    """
    No capability evidence found but no contradiction either.
    Should produce agency_file_needed or deeper_review, not contradiction label.
    """

    def test_no_cap_no_contradiction_label(self):
        evidence = [
            _live_no_match_record("Web search", "capability_evidence"),
            _live_no_match_record("SAM.gov", "sam_entity_registration"),
        ]
        neg = _clean_neg_summary()
        scores = compute_scores(evidence, neg, anomaly_score=0.5)
        self.assertEqual(scores.contradiction_score, 0.0)
        label = assign_label(scores)
        self.assertNotEqual(
            label, "public_record_contradiction_review_needed",
            "No hit + no contradiction should not produce contradiction label",
        )

    def test_no_cap_produces_gap_score(self):
        evidence = [
            _live_no_match_record("Web search", "capability_evidence"),
        ]
        cap_score = score_capability_support(evidence)
        self.assertLessEqual(cap_score, 2.0)

    def test_label_not_downgrade_when_evidence_missing(self):
        evidence = [
            _live_no_match_record("Web search", "capability_evidence"),
        ]
        neg = _clean_neg_summary()
        scores = compute_scores(evidence, neg, anomaly_score=0.4)
        label = assign_label(scores)
        self.assertNotEqual(
            label, "downgrade_public_records_support_benign_explanation",
            "Missing evidence alone should not produce a downgrade",
        )


# ---------------------------------------------------------------------------
# Test 5: Negative searches completed with no hits
# ---------------------------------------------------------------------------

class TestNegativeSearchesNoHits(unittest.TestCase):
    """All negative sources checked; none returned hits. Should not penalize candidate."""

    def setUp(self):
        self.results = [
            _neg_result("GAO", checked=True, matched=False),
            _neg_result("CourtListener", checked=True, matched=False),
            _neg_result("Oversight.gov", checked=True, matched=False),
            _neg_result("SAM.gov", checked=True, matched=False),
            _neg_result("DHS OIG web search", checked=True, matched=False),
            _neg_result("Debarment web search", checked=True, matched=False),
        ]

    def test_summary_no_hits(self):
        summary = summarize_negative_searches(self.results)
        self.assertEqual(summary["hit_count"], 0)
        self.assertFalse(summary["has_any_hit"])

    def test_coverage_score_high(self):
        summary = summarize_negative_searches(self.results)
        score = score_negative_search_coverage(summary)
        self.assertGreaterEqual(score, 8.0, "All sources checked should score ≥8")

    def test_contradiction_score_zero(self):
        summary = summarize_negative_searches(self.results)
        evidence = [_live_matched_record("USASpending", "prime_award")]
        score = score_contradiction(evidence, summary)
        self.assertEqual(score, 0.0)

    def test_clean_negative_does_not_raise_priority(self):
        summary = summarize_negative_searches(self.results)
        evidence = [_live_matched_record("USASpending", "prime_award")]
        scores = compute_scores(evidence, summary, anomaly_score=0.3)
        # Compare against offline version to show clean negative doesn't inflate score
        offline_summary = _offline_neg_summary()
        scores_offline = compute_scores(evidence, offline_summary, anomaly_score=0.3)
        # A clean negative should not dramatically raise the score vs offline
        self.assertAlmostEqual(
            scores.overall_review_priority_score,
            scores_offline.overall_review_priority_score,
            delta=15.0,
        )


# ---------------------------------------------------------------------------
# Test 6: Contradiction hit increases priority
# ---------------------------------------------------------------------------

class TestContradictionHit(unittest.TestCase):
    """A SAM exclusion or debarment hit should raise priority and produce contradiction label."""

    def _exclusion_neg_summary(self) -> dict:
        base = _clean_neg_summary()
        base["has_any_hit"] = True
        base["hit_count"] = 1
        base["hit_types"] = ["sam_exclusion"]
        base["has_exclusion_or_debarment_hit"] = True
        return base

    def test_contradiction_score_high_with_exclusion(self):
        neg = self._exclusion_neg_summary()
        evidence = [_live_matched_record("USASpending", "prime_award")]
        score = score_contradiction(evidence, neg)
        self.assertGreaterEqual(score, 7.0, "Exclusion hit should produce contradiction score ≥7")

    def test_label_is_contradiction_review(self):
        neg = self._exclusion_neg_summary()
        evidence = [_live_matched_record("USASpending", "prime_award")]
        scores = compute_scores(evidence, neg, anomaly_score=0.6)
        label = assign_label(scores)
        self.assertEqual(
            label, "public_record_contradiction_review_needed",
            f"Exclusion hit should produce contradiction label; got {label}",
        )

    def test_priority_higher_than_clean(self):
        neg_exclusion = self._exclusion_neg_summary()
        neg_clean = _clean_neg_summary()
        evidence = [_live_matched_record("USASpending", "prime_award")]
        scores_excl = compute_scores(evidence, neg_exclusion, anomaly_score=0.5)
        scores_clean = compute_scores(evidence, neg_clean, anomaly_score=0.5)
        self.assertGreater(
            scores_excl.overall_review_priority_score,
            scores_clean.overall_review_priority_score,
            "Exclusion contradiction should raise overall priority",
        )

    def test_contradiction_label_description_present(self):
        self.assertIn("contradiction", LABEL_DESCRIPTIONS.get(
            "public_record_contradiction_review_needed", ""
        ).lower())


# ---------------------------------------------------------------------------
# Test 7: Offline mode — unsearched sources not treated as negative
# ---------------------------------------------------------------------------

class TestOfflineModeNotNegative(unittest.TestCase):
    """
    Offline mode returns search-URL stubs.  These must never be treated as
    negative evidence (i.e., they must not raise contradiction_score or
    produce a gap-based penalisation for sources that were simply not queried).
    """

    def test_offline_status_in_not_checked(self):
        self.assertIn("offline_search_url_generated", NOT_CHECKED_STATUSES)
        self.assertIn("skipped_missing_client", NOT_CHECKED_STATUSES)
        self.assertIn("not_checked_offline", NOT_CHECKED_STATUSES)

    def test_offline_neg_results_not_hits(self):
        results = [
            _neg_result("GAO", checked=False, matched=False),
            _neg_result("CourtListener", checked=False, matched=False),
        ]
        summary = summarize_negative_searches(results)
        self.assertEqual(summary["hit_count"], 0)
        self.assertFalse(summary["has_any_hit"])

    def test_offline_neg_not_checked_counted(self):
        results = [
            _neg_result("GAO", checked=False, matched=False),
            _neg_result("CourtListener", checked=False, matched=False),
        ]
        summary = summarize_negative_searches(results)
        self.assertEqual(summary["sources_checked_count"], 0)
        self.assertEqual(summary["sources_not_checked_count"], 2)

    def test_offline_neg_coverage_score_zero(self):
        results = [_neg_result(s, checked=False, matched=False) for s in ["GAO", "CourtListener", "Oversight"]]
        summary = summarize_negative_searches(results)
        score = score_negative_search_coverage(summary)
        self.assertEqual(score, 0.0, "Offline sources score zero coverage — not negative evidence")

    def test_offline_records_in_skipped_sources(self):
        records = [_offline_record("GAO", "negative_gao_protest")]
        s = skipped_sources(records)
        self.assertIn("GAO", s)

    def test_offline_does_not_raise_contradiction(self):
        evidence = [_offline_record("GAO", "negative_gao_protest")]
        neg = _offline_neg_summary()
        score = score_contradiction(evidence, neg)
        self.assertEqual(score, 0.0, "Offline records must not produce contradiction score")

    def test_offline_public_gap_not_penalized_heavily(self):
        evidence = [
            _offline_record("USASpending", "prime_award"),
            _offline_record("SAM.gov", "sam_entity_registration"),
        ]
        neg = _offline_neg_summary()
        scores = compute_scores(evidence, neg, anomaly_score=0.3)
        # Public gap should be low when evidence is offline (not confirmed missing)
        self.assertLessEqual(
            scores.public_gap_score, 3.0,
            "Offline-only evidence should produce low public_gap_score (not confirmed missing)",
        )


# ---------------------------------------------------------------------------
# Test 8: TET/Borealis false-positive stays downgraded
# ---------------------------------------------------------------------------

class TestTetBorealisFalsePositive(unittest.TestCase):
    """
    The TET (Totally Expedient Technologies) / Borealis fixed false-positive
    should remain downgraded by the automated reviewer.  A same-entity artifact
    or strong benign explanation should not become high priority.
    """

    def _tet_scores(self) -> EvidenceScores:
        """Simulate a TET-like same-entity artifact with benign explanation."""
        evidence = [
            _live_matched_record("USASpending", "prime_award"),
            _live_matched_record("SAM.gov", "sam_entity_registration"),
        ]
        neg = _clean_neg_summary()
        return compute_scores(
            evidence, neg,
            amount_reconciliation_status="clean_reconciled",
            amount_at_issue_source="subaward_relationship_amount",
            amount_at_issue=100_000.0,
            subaward_amount=100_000.0,
            benign_explanation_strength="strong",
            benign_explanation_supported=True,
            same_entity_artifact=True,
            same_uei_relationship=True,
            anomaly_score=0.4,
        )

    def test_benign_score_high(self):
        scores = self._tet_scores()
        self.assertGreaterEqual(scores.benign_explanation_score, 7.0)

    def test_contradiction_score_zero(self):
        scores = self._tet_scores()
        self.assertEqual(scores.contradiction_score, 0.0)

    def test_label_is_downgrade(self):
        scores = self._tet_scores()
        label = assign_label(scores, same_entity_artifact=True)
        self.assertEqual(
            label, "downgrade_public_records_support_benign_explanation",
            f"Same-entity artifact with strong benign explanation should be downgraded; got {label}",
        )

    def test_priority_below_40(self):
        scores = self._tet_scores()
        self.assertLess(
            scores.overall_review_priority_score, 40.0,
            "False-positive/same-entity artifact should have priority < 40",
        )

    def test_downgraded_not_in_top3_when_contradiction_present(self):
        """Downgraded candidates should sort below contradiction candidates."""
        downgraded = {
            "automated_review_label": "downgrade_public_records_support_benign_explanation",
            "overall_review_priority_score": 35.0,
            "candidate_id": "tet-001",
            "prime_name": "TET",
            "subawardee_name": "TET SUB",
        }
        contradiction = {
            "automated_review_label": "public_record_contradiction_review_needed",
            "overall_review_priority_score": 60.0,
            "candidate_id": "con-001",
            "prime_name": "ACME PRIME",
            "subawardee_name": "ACME SUB",
        }
        rows = [downgraded, contradiction]
        top = select_top_10(rows)
        self.assertEqual(top[0]["candidate_id"], "con-001",
                         "Contradiction candidate should rank above downgraded")


# ---------------------------------------------------------------------------
# Test 9: Summary statistics
# ---------------------------------------------------------------------------

class TestSummaryStats(unittest.TestCase):
    def test_stats_count_labels(self):
        rows = [
            {"automated_review_label": "downgrade_public_records_support_benign_explanation", "sources_skipped": ""},
            {"automated_review_label": "downgrade_public_records_support_benign_explanation", "sources_skipped": ""},
            {"automated_review_label": "public_record_contradiction_review_needed", "sources_skipped": "SAM.gov"},
            {"automated_review_label": "public_record_gap_agency_file_needed", "sources_skipped": ""},
        ]
        stats = compute_summary_stats(rows)
        self.assertEqual(stats["downgraded"], 2)
        self.assertEqual(stats["contradiction_review"], 1)
        self.assertEqual(stats["agency_file_needed"], 1)

    def test_stats_skipped_sources_collected(self):
        rows = [
            {"automated_review_label": "unresolved_public_evidence_deeper_review_needed",
             "sources_skipped": "SAM.gov; GAO"},
        ]
        stats = compute_summary_stats(rows)
        self.assertIn("SAM.gov", stats["sources_skipped_unique"])
        self.assertIn("GAO", stats["sources_skipped_unique"])


# ---------------------------------------------------------------------------
# Test 10: Offline end-to-end candidate review
# ---------------------------------------------------------------------------

class TestOfflineEndToEnd(unittest.TestCase):
    """
    Run review_one_candidate in offline mode with a synthetic candidate row.
    Result should be produced without network calls and without crashing.
    """

    def _candidate_row(self) -> dict:
        return {
            "candidate_id": "test-offline-001",
            "candidate_type": "relationship",
            "prime_name": "ACME FEDERAL SOLUTIONS LLC",
            "subawardee_name": "TECHCO SUBS INC",
            "prime_uei": "ABCDEF123456",
            "subawardee_uei": "XYZ987654321",
            "matched_prime_piid": "70CDT022C00001",
            "prime_award_unique_key": "CONT_AWD_70CDT022C00001_7009_-NONE-_-NONE-",
            "amount_at_issue": "1500000",
            "amount_at_issue_source": "subaward_relationship_amount",
            "amount_reconciliation_status": "clean_reconciled",
            "subaward_amount": "1500000",
            "anomaly_score": "0.6",
            "is_dhs_linked": "True",
            "benign_explanation_strength": "none",
            "benign_explanation_supported": "False",
            "same_entity_artifact": "False",
            "same_uei_relationship": "False",
        }

    def test_offline_review_produces_result(self):
        row = self._candidate_row()
        result, jsonl, neg_rows = review_one_candidate(row, offline=True)
        self.assertEqual(result["candidate_id"], "test-offline-001")
        self.assertIn("automated_review_label", result)
        self.assertIn(result["automated_review_label"], {
            "downgrade_public_records_support_benign_explanation",
            "public_records_support_basic_relationship",
            "public_record_gap_agency_file_needed",
            "public_record_contradiction_review_needed",
            "amount_or_award_linkage_data_quality_issue",
            "unresolved_public_evidence_deeper_review_needed",
        })

    def test_offline_has_evidence_records(self):
        row = self._candidate_row()
        result, jsonl, neg_rows = review_one_candidate(row, offline=True)
        self.assertGreater(result["evidence_count"], 0)
        self.assertGreater(len(jsonl), 0)

    def test_offline_has_neg_rows(self):
        row = self._candidate_row()
        result, jsonl, neg_rows = review_one_candidate(row, offline=True)
        self.assertGreater(len(neg_rows), 0)

    def test_offline_sources_skipped_noted(self):
        row = self._candidate_row()
        result, jsonl, neg_rows = review_one_candidate(row, offline=True)
        # In offline mode all sources are not-checked but the result should note this
        self.assertIn("recommended_next_step", result)
        self.assertTrue(len(result["recommended_next_step"]) > 0)

    def test_offline_result_does_not_call_network(self):
        """Verify offline mode does not attempt live HTTP calls by monkey-patching urllib."""
        import urllib.request
        original_urlopen = urllib.request.urlopen

        calls = []

        def fake_urlopen(*args, **kwargs):
            calls.append(args)
            raise AssertionError("urlopen called in offline mode")

        urllib.request.urlopen = fake_urlopen
        try:
            row = self._candidate_row()
            review_one_candidate(row, offline=True)
        finally:
            urllib.request.urlopen = original_urlopen

        self.assertEqual(calls, [], "No live HTTP calls should be made in offline mode")


if __name__ == "__main__":
    unittest.main()
