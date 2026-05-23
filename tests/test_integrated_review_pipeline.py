from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

import pandas as pd


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from workflows.run_integrated_review_pipeline import (
    SAFETY_DISCLAIMER,
    amount_reconciliation_summary,
    export_corrected_review_candidates,
    final_priority_score,
    route_review_results,
    source_coverage_summary,
    write_final_summary_markdown,
)


def _auto_row(candidate_id: str, label: str, score: float = 50, amount: float = 2_000_000, status: str = "ok") -> dict:
    return {
        "candidate_id": candidate_id,
        "candidate_type": "relationship",
        "prime_name": f"Prime {candidate_id}",
        "subawardee_name": f"Sub {candidate_id}",
        "matched_prime_piid": f"70TEST{candidate_id}",
        "amount_at_issue": amount,
        "amount_at_issue_source": "subaward_amount",
        "amount_reconciliation_status": status,
        "overall_review_priority_score": score,
        "automated_review_label": label,
        "strongest_public_support": "support",
        "strongest_public_gap": "gap",
        "strongest_public_contradiction": "contradiction",
        "negative_searches_completed": "GAO; CourtListener",
        "recommended_next_step": "review",
        "sources_skipped": "",
        "evidence_count": 1,
    }


class IntegratedReviewPipelineTests(unittest.TestCase):
    def test_final_routing_counts_from_mock_auto_review_labels(self) -> None:
        rows = [
            _auto_row("c1", "public_record_contradiction_review_needed"),
            _auto_row("c2", "public_record_gap_agency_file_needed"),
            _auto_row("c3", "amount_or_award_linkage_data_quality_issue"),
            _auto_row("c4", "downgrade_public_records_support_benign_explanation"),
            _auto_row("c5", "public_records_support_basic_relationship"),
            _auto_row("c6", "unresolved_public_evidence_deeper_review_needed"),
        ]
        _top, queues = route_review_results(rows)
        self.assertEqual(len(queues["public_record_contradiction_review_needed"]), 1)
        self.assertEqual(len(queues["public_record_gap_agency_file_needed"]), 1)
        self.assertEqual(len(queues["amount_or_award_linkage_data_quality_issue"]), 1)
        self.assertEqual(len(queues["downgrade_public_records_support_benign_explanation"]), 1)
        self.assertEqual(len(queues["public_records_support_basic_relationship"]), 1)
        self.assertEqual(len(queues["unresolved_public_evidence_deeper_review_needed"]), 1)

    def test_contradiction_candidates_rank_above_gap_candidates(self) -> None:
        rows = [
            _auto_row("gap", "public_record_gap_agency_file_needed", score=95),
            _auto_row("contradiction", "public_record_contradiction_review_needed", score=10),
        ]
        top, _queues = route_review_results(rows)
        self.assertEqual(top[0]["candidate_id"], "contradiction")

    def test_data_quality_candidates_are_routed_out_of_substantive_review(self) -> None:
        rows = [
            _auto_row("dq", "amount_or_award_linkage_data_quality_issue", score=100),
            _auto_row("gap", "public_record_gap_agency_file_needed", score=10),
        ]
        top, queues = route_review_results(rows)
        self.assertEqual(len(queues["amount_or_award_linkage_data_quality_issue"]), 1)
        self.assertEqual([row["candidate_id"] for row in top], ["gap"])

    def test_downgraded_benign_candidates_are_not_in_final_top_10(self) -> None:
        rows = [_auto_row(f"d{i}", "downgrade_public_records_support_benign_explanation", score=100) for i in range(12)]
        rows.append(_auto_row("unresolved", "unresolved_public_evidence_deeper_review_needed", score=1))
        top, _queues = route_review_results(rows)
        self.assertEqual([row["candidate_id"] for row in top], ["unresolved"])

    def test_relationship_amounts_use_subaward_amount(self) -> None:
        candidates = pd.DataFrame(
            [
                {
                    "candidate_id": "relationship-valid",
                    "candidate_type": "relationship",
                    "prime_award_unique_key": "CONT_AWD_70TEST25F0001_7000_-NONE-_-NONE-",
                    "prime_awardee_name": "Prime LLC",
                    "subawardee_name": "Sub LLC",
                    "subaward_amount": "1200000",
                    "best_available_prime_value": "5000000",
                    "amount_at_issue": "5000000",
                    "amount_at_issue_award_key": "CONT_AWD_70TEST25F0001_7000_-NONE-_-NONE-",
                }
            ]
        )
        selected, warnings = export_corrected_review_candidates(candidates, min_amount=None)
        self.assertEqual(float(selected["amount_at_issue"].iloc[0]), 1_200_000.0)
        self.assertEqual(selected["amount_at_issue_source"].iloc[0], "subaward_amount")
        self.assertIn("same-award prime total", warnings["warning"].iloc[0])

    def test_entity_aggregates_are_excluded_from_relationship_queue(self) -> None:
        candidates = pd.DataFrame(
            [
                {
                    "candidate_id": "entity",
                    "candidate_type": "entity",
                    "entity_name": "Aggregate LLC",
                    "award_count": "3",
                    "total_dollars": "9000000",
                },
                {
                    "candidate_id": "rel",
                    "candidate_type": "relationship",
                    "prime_award_unique_key": "AWARD-1",
                    "prime_awardee_name": "Prime LLC",
                    "subawardee_name": "Sub LLC",
                    "subaward_amount": "2000000",
                },
            ]
        )
        selected, _warnings = export_corrected_review_candidates(candidates, relationship_only=True, min_amount=None)
        self.assertEqual(selected["candidate_id"].tolist(), ["rel"])

    def test_amount_reconciliation_mismatch_lowers_priority(self) -> None:
        clean = _auto_row("clean", "public_record_gap_agency_file_needed", score=50, status="ok")
        mismatch = _auto_row("mismatch", "public_record_gap_agency_file_needed", score=50, status="mismatch")
        self.assertEqual(final_priority_score(clean) - final_priority_score(mismatch), 40)

    def test_integrated_summary_markdown_contains_safety_disclaimer(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "summary.md"
            top, queues = route_review_results([_auto_row("gap", "public_record_gap_agency_file_needed")])
            write_final_summary_markdown(
                path,
                candidates_considered=1,
                candidates_reviewed=1,
                selected_candidates=pd.DataFrame(),
                queues=queues,
                top_candidates=top,
                amount_summary={"candidates_checked": 1, "warnings": 0, "mismatches": 0, "unresolved": 0, "corrected": 0},
                coverage_summary={"negative_search_rows": 0, "negative_searches_checked": 0, "offline_search_urls_generated": 0, "all_sources_attempted": True, "skipped_sources": []},
                run_at="2026-05-21T00:00:00Z",
                offline=False,
            )
            self.assertIn(SAFETY_DISCLAIMER, path.read_text(encoding="utf-8"))

    def test_offline_mode_does_not_turn_skipped_sources_into_negative_findings(self) -> None:
        rows = [_auto_row("offline", "unresolved_public_evidence_deeper_review_needed", score=20)]
        top, _queues = route_review_results(rows)
        coverage = source_coverage_summary(
            rows,
            [
                {"candidate_id": "offline", "source_name": "GAO", "status": "offline_search_url_generated"},
                {"candidate_id": "offline", "source_name": "CourtListener", "status": "offline_search_url_generated"},
            ],
        )
        self.assertEqual(top[0]["automated_review_label"], "unresolved_public_evidence_deeper_review_needed")
        self.assertEqual(coverage["offline_search_urls_generated"], 2)
        self.assertFalse(coverage["all_sources_attempted"])
        self.assertEqual(coverage["skipped_sources"], [])

    def test_known_fixed_tet_borealis_candidate_is_not_promoted(self) -> None:
        candidates = pd.DataFrame(
            [
                {
                    "candidate_id": "relationship-tet-borealis",
                    "candidate_type": "relationship",
                    "prime_awardee_name": "BOREALIS ENTERPRISES LLC",
                    "subawardee_name": "TET TITAN ELECTRIC TEXAS LLC",
                    "prime_award_unique_key": "CONT_AWD_70B01C23C00000130_7014_-NONE-_-NONE-",
                    "subaward_amount": "330750",
                    "best_available_prime_value": "5000000",
                    "amount_at_issue": "24907591.63",
                    "amount_at_issue_source": "entity_aggregate",
                    "amount_at_issue_award_key": "CONT_AWD_70B01C23C00000142_7014_-NONE-_-NONE-",
                    "amount_at_issue_piid": "70B01C23C00000142",
                }
            ]
        )
        selected, warnings = export_corrected_review_candidates(candidates, min_amount=1_000_000)
        summary = amount_reconciliation_summary(candidates, warnings)
        self.assertTrue(selected.empty)
        self.assertEqual(summary["mismatches"], 1)


if __name__ == "__main__":
    unittest.main()
