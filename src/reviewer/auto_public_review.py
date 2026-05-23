"""
Automated public-evidence reviewer.

For each candidate from an input CSV, this module:
  1. Collects public evidence (USASpending, SAM, web, oversight)
  2. Runs the negative-search battery
  3. Computes structured evidence scores
  4. Produces a conservative routing label and evidence-backed decision

This module never produces a legal conclusion or fraud finding.  Its output is
a routing recommendation and evidence summary for human analyst review.

Offline mode
------------
When offline=True, all live network calls are replaced with search-URL stubs.
These stubs are labeled "offline_search_url_generated" and must NOT be treated
as negative evidence.  The scorer correctly assigns not_checked_offline to any
source that was not actually queried.

Output schema for each candidate result:
  - All CSV columns listed in the task spec
  - A JSONL evidence record list (one record per evidence item)
  - A negative-search row per candidate
"""

from __future__ import annotations

import csv
import json
import logging
import os
from datetime import datetime, timezone
from typing import Any

from src.reviewer.public_search import collect_all_evidence, skipped_sources
from src.reviewer.negative_searches import (
    run_negative_searches,
    summarize_negative_searches,
    NEGATIVE_SEARCH_SOURCES,
)
from src.reviewer.evidence_scoring import compute_scores, EvidenceScores
from src.reviewer.review_decisions import make_review_decision

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Input loading
# ---------------------------------------------------------------------------

def _str(row: dict, *keys: str, default: str = "") -> str:
    for k in keys:
        v = row.get(k)
        if v is not None and str(v).strip() not in ("", "nan", "None"):
            return str(v).strip()
    return default


def _float(row: dict, *keys: str) -> float:
    for k in keys:
        try:
            v = row.get(k)
            if v is not None and str(v).strip() not in ("", "nan", "None"):
                return float(v)
        except (ValueError, TypeError):
            pass
    return 0.0


def _bool(row: dict, key: str) -> bool:
    return str(row.get(key, "")).strip().lower() in ("true", "1", "yes", "y")


def load_candidates(csv_path: str, limit: int = 0) -> list[dict]:
    """Load candidate rows from input CSV."""
    if not os.path.exists(csv_path):
        raise FileNotFoundError(f"Input CSV not found: {csv_path}")
    rows: list[dict] = []
    with open(csv_path, encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            rows.append(dict(row))
            if limit and len(rows) >= limit:
                break
    logger.info("Loaded %d candidates from %s", len(rows), csv_path)
    return rows


# ---------------------------------------------------------------------------
# Evidence record → JSONL format
# ---------------------------------------------------------------------------

def _to_jsonl_record(
    candidate_id: str,
    record: dict,
) -> dict[str, Any]:
    """Convert a raw evidence record to the JSONL evidence schema."""
    return {
        "candidate_id": candidate_id,
        "evidence_type": str(record.get("evidence_type") or record.get("evidence_role") or ""),
        "source_name": str(record.get("source_name", "")),
        "source_url_or_reference": str(record.get("url") or record.get("raw_reference") or ""),
        "subject_name": str(record.get("subject_name", "")),
        "subject_role": str(record.get("subject_role", "")),
        "evidence_summary": str(record.get("snippet") or record.get("notes") or record.get("title") or ""),
        "supports_claim": bool(record.get("matched", False)) and str(record.get("status", "")) == "checked",
        "contradicts_claim": False,  # updated below if contradiction terms found
        "benign_explanation": str(record.get("evidence_role", "")) in {
            "sam_entity_registration", "capability_evidence",
        } and bool(record.get("matched", False)),
        "confidence": str(record.get("confidence", "none")),
        "retrieved_at": str(record.get("retrieved_at", "")),
        "source_status": str(record.get("status", "")),
    }


def _mark_contradictions(jsonl_records: list[dict], neg_summary: dict) -> None:
    """Mark JSONL records that come from contradiction-positive sources."""
    if not neg_summary.get("has_any_hit"):
        return
    contradiction_sources = {
        "GAO", "CourtListener", "Oversight.gov",
        "SAM.gov", "DHS OIG web search", "Debarment web search",
    }
    for r in jsonl_records:
        if r["source_name"] in contradiction_sources and r["supports_claim"]:
            r["contradicts_claim"] = True


# ---------------------------------------------------------------------------
# Per-candidate review
# ---------------------------------------------------------------------------

def review_one_candidate(
    row: dict,
    offline: bool = False,
    refresh: bool = False,
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    """
    Run automated public evidence review for one candidate row.

    Returns:
        result_row   — CSV result dict
        jsonl_recs   — list of JSONL evidence records
        neg_rows     — list of negative-search summary dicts
    """
    candidate_id = _str(row, "candidate_id")
    candidate_type = _str(row, "candidate_type")
    prime_name = _str(row, "prime_name", "prime_entity_name", "entity_name")
    subawardee_name = _str(row, "subawardee_name", "subawardee_entity_name")
    prime_uei = _str(row, "prime_uei", "prime_entity_uei")
    subawardee_uei = _str(row, "subawardee_uei", "subawardee_entity_uei", "entity_uei", "uei")
    piid = _str(row, "matched_prime_piid", "prime_award_piid", "piid")
    award_key = _str(row, "prime_award_unique_key", "matched_prime_award_unique_key", "contract_award_unique_key")
    naics = _str(row, "naics_code", "prime_naics_code")
    amount_at_issue = _float(row, "amount_at_issue")
    subaward_amount = _float(row, "subaward_amount", "_subaward_amount")
    amount_at_issue_source = _str(row, "amount_at_issue_source")
    amount_reconciliation_status = _str(row, "amount_reconciliation_status")
    anomaly_score = _float(row, "anomaly_score")
    is_dhs_linked = _bool(row, "is_dhs_linked")
    deep_review_status = _str(row, "deep_review_status")
    benign_explanation_strength = _str(row, "benign_explanation_strength") or "none"
    benign_explanation_supported = _bool(row, "benign_explanation_supported")
    same_entity_artifact = _bool(row, "same_entity_artifact")
    same_uei_relationship = _bool(row, "same_uei_relationship")

    logger.info("Reviewing candidate %s (%s → %s)", candidate_id, prime_name, subawardee_name)

    # Step 1: Collect public evidence
    evidence_records = collect_all_evidence(
        candidate_id=candidate_id,
        prime_name=prime_name,
        prime_uei=prime_uei,
        subawardee_name=subawardee_name,
        subawardee_uei=subawardee_uei,
        piid=piid,
        award_key=award_key,
        naics=naics,
        offline=offline,
        refresh=refresh,
    )

    # Step 2: Run negative searches (focused on subawardee, fallback to prime)
    neg_entity = subawardee_name or prime_name
    neg_uei = subawardee_uei or prime_uei
    neg_results = run_negative_searches(
        candidate_id=candidate_id,
        entity_name=neg_entity,
        uei=neg_uei,
        piid=piid,
        offline=offline,
        refresh=refresh,
    )
    neg_summary = summarize_negative_searches(neg_results)

    # Step 3: Compute scores
    scores = compute_scores(
        evidence_records=evidence_records,
        neg_summary=neg_summary,
        amount_reconciliation_status=amount_reconciliation_status,
        amount_at_issue_source=amount_at_issue_source,
        amount_at_issue=amount_at_issue,
        subaward_amount=subaward_amount,
        benign_explanation_strength=benign_explanation_strength,
        benign_explanation_supported=benign_explanation_supported,
        same_entity_artifact=same_entity_artifact,
        same_uei_relationship=same_uei_relationship,
        anomaly_score=anomaly_score,
        is_dhs_linked=is_dhs_linked,
    )

    # Step 4: Make routing decision
    decision = make_review_decision(
        scores=scores,
        evidence_records=evidence_records,
        neg_summary=neg_summary,
        amount_reconciliation_status=amount_reconciliation_status,
        benign_explanation_strength=benign_explanation_strength,
        same_entity_artifact=same_entity_artifact,
    )

    # Step 5: Build JSONL evidence records
    jsonl_recs = [_to_jsonl_record(candidate_id, r) for r in evidence_records]
    _mark_contradictions(jsonl_recs, neg_summary)

    skipped = skipped_sources(evidence_records)
    neg_sources_completed = sorted({r.source_name for r in neg_results if r.is_checked})

    # Step 6: Assemble result row
    result_row: dict[str, Any] = {
        "candidate_id": candidate_id,
        "candidate_type": candidate_type,
        "prime_name": prime_name,
        "subawardee_name": subawardee_name,
        "matched_prime_piid": piid,
        "amount_at_issue": amount_at_issue,
        "amount_at_issue_source": amount_at_issue_source,
        "amount_reconciliation_status": amount_reconciliation_status,
        "deep_review_status": deep_review_status,
        **scores.to_dict(),
        "automated_review_label": decision["automated_review_label"],
        "strongest_public_support": decision["strongest_public_support"],
        "strongest_public_gap": decision["strongest_public_gap"],
        "strongest_public_contradiction": decision["strongest_public_contradiction"],
        "negative_searches_completed": "; ".join(neg_sources_completed),
        "recommended_next_step": decision["recommended_next_step"],
        "evidence_count": len(evidence_records),
        "source_urls_or_refs": "; ".join(
            filter(None, [str(r.get("url") or r.get("raw_reference") or "") for r in evidence_records[:5]])
        ),
        "sources_skipped": "; ".join(skipped) if skipped else "",
    }

    # Negative-search summary rows (one per candidate, per source)
    neg_rows = []
    for neg_r in neg_results:
        neg_row = neg_r.to_dict()
        neg_row["candidate_id"] = candidate_id
        neg_row["subawardee_name"] = subawardee_name
        neg_row["prime_name"] = prime_name
        neg_rows.append(neg_row)

    return result_row, jsonl_recs, neg_rows


# ---------------------------------------------------------------------------
# Batch review
# ---------------------------------------------------------------------------

def review_candidates(
    rows: list[dict],
    offline: bool = False,
    refresh: bool = False,
) -> tuple[list[dict], list[dict], list[dict]]:
    """
    Run automated review for all candidate rows.

    Returns (result_rows, all_jsonl_recs, all_neg_rows).
    """
    result_rows: list[dict] = []
    all_jsonl: list[dict] = []
    all_neg: list[dict] = []

    for i, row in enumerate(rows, 1):
        try:
            result, jsonl, neg = review_one_candidate(row, offline=offline, refresh=refresh)
            result_rows.append(result)
            all_jsonl.extend(jsonl)
            all_neg.extend(neg)
        except Exception as exc:
            candidate_id = str(row.get("candidate_id", f"row_{i}"))
            logger.error("Error reviewing candidate %s: %s", candidate_id, exc, exc_info=True)
            # Produce a minimal error result so the pipeline continues
            result_rows.append({
                "candidate_id": candidate_id,
                "candidate_type": str(row.get("candidate_type", "")),
                "prime_name": str(row.get("prime_name", "")),
                "subawardee_name": str(row.get("subawardee_name", "")),
                "automated_review_label": "unresolved_public_evidence_deeper_review_needed",
                "recommended_next_step": f"Review failed due to error: {exc}",
                "overall_review_priority_score": 0.0,
                "evidence_count": 0,
                "sources_skipped": "all_sources_skipped_due_to_error",
            })

    return result_rows, all_jsonl, all_neg


# ---------------------------------------------------------------------------
# Label-level statistics
# ---------------------------------------------------------------------------

def compute_summary_stats(result_rows: list[dict]) -> dict[str, Any]:
    label_counts: dict[str, int] = {}
    for row in result_rows:
        label = str(row.get("automated_review_label", "unknown"))
        label_counts[label] = label_counts.get(label, 0) + 1

    skipped_sources_all: list[str] = []
    for row in result_rows:
        s = str(row.get("sources_skipped", ""))
        if s:
            skipped_sources_all.extend([x.strip() for x in s.split(";") if x.strip()])

    return {
        "total_candidates": len(result_rows),
        "label_counts": label_counts,
        "downgraded": label_counts.get("downgrade_public_records_support_benign_explanation", 0),
        "agency_file_needed": label_counts.get("public_record_gap_agency_file_needed", 0),
        "contradiction_review": label_counts.get("public_record_contradiction_review_needed", 0),
        "basic_relationship_confirmed": label_counts.get("public_records_support_basic_relationship", 0),
        "data_quality_issue": label_counts.get("amount_or_award_linkage_data_quality_issue", 0),
        "deeper_review_needed": label_counts.get("unresolved_public_evidence_deeper_review_needed", 0),
        "sources_skipped_unique": sorted(set(skipped_sources_all)),
    }


# ---------------------------------------------------------------------------
# Top-10 re-ranking
# ---------------------------------------------------------------------------

def select_top_10(result_rows: list[dict]) -> list[dict]:
    """
    Re-rank candidates after automated review and return top 10.

    Ranking order:
      1. Contradiction-review labels (highest priority)
      2. Unresolved deeper-review
      3. Agency-file-needed
      4. Basic relationship / downgraded (lowest priority)
    Within each group, sort by overall_review_priority_score descending.
    """
    LABEL_RANK = {
        "public_record_contradiction_review_needed": 0,
        "unresolved_public_evidence_deeper_review_needed": 1,
        "amount_or_award_linkage_data_quality_issue": 2,
        "public_record_gap_agency_file_needed": 3,
        "public_records_support_basic_relationship": 4,
        "downgrade_public_records_support_benign_explanation": 5,
    }

    def sort_key(row: dict) -> tuple:
        label = str(row.get("automated_review_label", ""))
        rank = LABEL_RANK.get(label, 3)
        priority = float(row.get("overall_review_priority_score", 0) or 0)
        return (rank, -priority)

    sorted_rows = sorted(result_rows, key=sort_key)
    return sorted_rows[:10]
