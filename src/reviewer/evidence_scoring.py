"""
Evidence scoring for automated public evidence review.

Produces a structured score with eight separate buckets (each 0–10) plus a
0–100 overall priority score.  Positive public evidence reduces priority;
clean amount provenance reduces data-quality concern; missing evidence alone
does not imply wrongdoing; actual contradictions increase priority.

Scores are intentionally conservative: they drive routing labels only, not
legal or fraud conclusions.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


# ---------------------------------------------------------------------------
# Score dataclass
# ---------------------------------------------------------------------------

@dataclass
class EvidenceScores:
    award_linkage_score: float = 0.0
    amount_provenance_score: float = 0.0
    capability_support_score: float = 0.0
    negative_search_coverage_score: float = 0.0
    contradiction_score: float = 0.0
    benign_explanation_score: float = 0.0
    public_gap_score: float = 0.0
    overall_review_priority_score: float = 0.0

    def to_dict(self) -> dict[str, float]:
        return {
            "award_linkage_score": round(self.award_linkage_score, 2),
            "amount_provenance_score": round(self.amount_provenance_score, 2),
            "capability_support_score": round(self.capability_support_score, 2),
            "negative_search_coverage_score": round(self.negative_search_coverage_score, 2),
            "contradiction_score": round(self.contradiction_score, 2),
            "benign_explanation_score": round(self.benign_explanation_score, 2),
            "public_gap_score": round(self.public_gap_score, 2),
            "overall_review_priority_score": round(self.overall_review_priority_score, 2),
        }


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

NOT_CHECKED_STATUSES = frozenset({
    "offline_search_url_generated",
    "skipped_missing_client",
    "skipped_missing_api_key",
    "not_checked_offline",
    "not_checked_missing_api_key",
})

BENIGN_STRENGTH_VALUE = {"none": 0, "weak": 2, "moderate": 5, "strong": 9}

CONTRADICTION_TERMS = {
    "exclusion", "excluded", "debarment", "debarred", "suspension", "suspended",
    "false claim", "settlement", "enforcement", "indictment", "fraud",
    "procurement integrity", "false certification",
}


def _is_live(record: dict) -> bool:
    return str(record.get("status", "")) not in NOT_CHECKED_STATUSES


def _is_matched_live(record: dict) -> bool:
    return _is_live(record) and bool(record.get("matched", False))


def _records_for_role(records: list[dict], role: str) -> list[dict]:
    return [r for r in records if str(r.get("evidence_role", "")) == role]


def _cap(value: float) -> float:
    return max(0.0, min(10.0, value))


# ---------------------------------------------------------------------------
# Individual score functions
# ---------------------------------------------------------------------------

def score_award_linkage(evidence_records: list[dict]) -> float:
    """
    How well does the award record link up in public sources?

    10 = prime award + subaward/FFATA both matched
     8 = prime award matched by exact PIID or UEI
     5 = prime award checked and returned a result (ambiguous)
     3 = prime award checked but no match
     0 = prime award not checked or skipped
    """
    prime_records = _records_for_role(evidence_records, "prime_award")
    sub_records = _records_for_role(evidence_records, "subaward_ffata")

    prime_live = [r for r in prime_records if _is_live(r)]
    sub_live = [r for r in sub_records if _is_live(r)]
    prime_matched = [r for r in prime_live if r.get("matched")]
    sub_matched = [r for r in sub_live if r.get("matched")]

    if not prime_live:
        return 0.0

    prime_high_conf = any(str(r.get("confidence", "")).lower() == "high" for r in prime_matched)
    prime_any_match = bool(prime_matched)
    sub_any_match = bool(sub_matched)

    if prime_high_conf and sub_any_match:
        return 10.0
    if prime_high_conf:
        return 8.0
    if prime_any_match and sub_any_match:
        return 7.0
    if prime_any_match:
        return 5.0
    # Checked but no match
    return 2.0


def score_amount_provenance(
    amount_reconciliation_status: str,
    amount_at_issue_source: str,
    amount_at_issue: float,
    subaward_amount: float,
) -> float:
    """
    How clean is the amount provenance?

    10 = reconciled, exact subaward_amount used, source fully tracked
     7 = subaward_amount used, reconciliation status clean
     5 = amount present, source tracked, minor warning
     3 = amount present but reconciliation warning
     1 = amount missing or unknown provenance
     0 = amount_reconciliation_status indicates data quality issue
    """
    status = str(amount_reconciliation_status or "").lower()
    source = str(amount_at_issue_source or "").lower()

    if "clean" in status or "reconciled" in status or "exact_match" in status:
        if "subaward" in source or "relationship" in source:
            return 10.0
        return 8.0
    if "subaward" in source and amount_at_issue > 0 and abs(amount_at_issue - subaward_amount) < 1.0:
        return 8.0
    if "warning" in status or "mismatch" in status:
        return 3.0
    if "data_quality" in status or "missing" in status:
        return 1.0
    if amount_at_issue > 0 and source:
        return 5.0
    if amount_at_issue > 0:
        return 3.0
    return 0.0


def score_capability_support(evidence_records: list[dict]) -> float:
    """
    How much public capability evidence was found for the subawardee?

    10 = multiple independent capability signals (website + past perf + contract refs)
     7 = clear website or capability statement found
     5 = some web presence but limited federal-specific evidence
     3 = minimal web presence, no capability statement
     0 = nothing found or not checked
    """
    cap_records = _records_for_role(evidence_records, "capability_evidence")
    live_cap = [r for r in cap_records if _is_live(r)]
    matched_cap = [r for r in live_cap if r.get("matched")]

    if not live_cap:
        return 0.0
    if not matched_cap:
        return 1.0

    # Count distinct matched queries to estimate evidence breadth
    distinct_queries = {str(r.get("query", "")) for r in matched_cap}
    if len(distinct_queries) >= 3:
        return 10.0
    if len(distinct_queries) == 2:
        return 7.0
    return 5.0


def score_negative_search_coverage(neg_summary: dict) -> float:
    """
    How many negative sources were actually checked (live)?

    10 = all 6 standard sources checked
     8 = 4–5 sources checked
     5 = 2–3 sources checked
     3 = 1 source checked
     0 = none checked (all offline or skipped)
    """
    checked = int(neg_summary.get("sources_checked_count", 0))
    if checked >= 6:
        return 10.0
    if checked >= 4:
        return 8.0
    if checked >= 2:
        return 5.0
    if checked >= 1:
        return 3.0
    return 0.0


def score_contradiction(
    evidence_records: list[dict],
    neg_summary: dict,
) -> float:
    """
    Are there actual public-record contradictions?

    High = enforcement hit, exclusion/debarment match, sustained protest
    Medium = oversight mention, litigation record
    Low = no contradiction found
    0 = no checked sources contradicted (may be offline, which does NOT count)
    """
    score = 0.0

    # Strong contradiction signals from negative searches
    if neg_summary.get("has_exclusion_or_debarment_hit"):
        score += 8.0
    if neg_summary.get("has_dhs_oig_hit"):
        score += 6.0
    if neg_summary.get("has_gao_protest_hit"):
        score += 4.0
    if neg_summary.get("has_litigation_hit"):
        score += 3.0
    if neg_summary.get("has_oversight_mention"):
        score += 2.0

    # Look for contradiction terms in any live matched evidence record
    for r in evidence_records:
        if not (_is_matched_live(r)):
            continue
        combined = " ".join([
            str(r.get("snippet", "")),
            str(r.get("notes", "")),
            str(r.get("title", "")),
        ]).lower()
        if any(term in combined for term in CONTRADICTION_TERMS):
            score += 2.0
            break  # count once

    return _cap(score)


def score_benign_explanation(
    benign_explanation_strength: str,
    benign_explanation_supported: bool,
    same_entity_artifact: bool,
    same_uei_relationship: bool,
    amount_provenance_score: float,
    award_linkage_score: float,
) -> float:
    """
    How strongly do public records support a benign explanation?

    High = strong benign support documented
    Medium = moderate benign support
    Low = no benign support

    Amount provenance and award linkage clean also contribute positively.
    """
    base = float(BENIGN_STRENGTH_VALUE.get(str(benign_explanation_strength).lower(), 0))

    if same_entity_artifact:
        base = max(base, 9.0)
    elif same_uei_relationship:
        base = max(base, 6.0)
    if benign_explanation_supported:
        base = max(base, 5.0)

    # Clean provenance adds confidence in the relationship
    if amount_provenance_score >= 8:
        base += 1.0
    if award_linkage_score >= 8:
        base += 1.0

    return _cap(base)


def score_public_gap(
    evidence_records: list[dict],
    neg_summary: dict,
    capability_support_score: float,
    award_linkage_score: float,
) -> float:
    """
    How much of the expected public record is missing?

    High gap = key sources checked but entity not found; no capability evidence; no award linkage.
    Low gap = entity found in SAM, USASpending, and has capability evidence.

    Missing evidence alone does not imply wrongdoing. This score is used for
    "agency_file_needed" routing, not for fraud labeling.
    """
    score = 0.0

    # SAM entity not found
    sam_records = [
        r for r in evidence_records
        if str(r.get("evidence_role", "")) == "sam_entity_registration" and _is_live(r)
    ]
    if sam_records and not any(r.get("matched") for r in sam_records):
        score += 3.0
    elif not sam_records:
        score += 1.0  # not checked, not a gap

    # No capability evidence found (when capability was actually checked)
    cap_live = [
        r for r in evidence_records
        if str(r.get("evidence_role", "")) == "capability_evidence" and _is_live(r)
    ]
    if cap_live and capability_support_score <= 1.0:
        score += 3.0
    elif not cap_live:
        score += 1.0  # offline, not a confirmed gap

    # No award linkage
    if award_linkage_score <= 2.0:
        prime_live = [
            r for r in evidence_records
            if str(r.get("evidence_role", "")) == "prime_award" and _is_live(r)
        ]
        if prime_live:
            score += 3.0
        else:
            score += 1.0  # not checked, not a confirmed gap

    return _cap(score)


# ---------------------------------------------------------------------------
# Overall priority score
# ---------------------------------------------------------------------------

def compute_overall_priority(
    anomaly_score: float,
    scores: EvidenceScores,
    is_dhs_linked: bool,
    amount_at_issue: float,
    contradiction_score: float,
) -> float:
    """
    Compute 0–100 overall review priority score.

    Positive public evidence REDUCES priority.
    Clean provenance REDUCES data-quality concern.
    Actual contradictions INCREASE priority.
    Missing evidence alone does NOT increase priority.
    """
    # Normalise anomaly to 0–1
    anomaly = anomaly_score if anomaly_score <= 1.0 else anomaly_score / 100.0

    base = anomaly * 50.0  # up to 50 pts from anomaly

    # Contradiction is the strongest upward pressure
    base += contradiction_score * 4.0  # up to +40

    # Public gap adds mild upward pressure (agency file needed, not fraud signal)
    base += scores.public_gap_score * 1.5  # up to +15

    # Downward pressure from positive evidence
    base -= scores.benign_explanation_score * 4.0  # up to -40
    base -= scores.capability_support_score * 1.5  # up to -15
    base -= scores.award_linkage_score * 1.0        # up to -10
    base -= scores.amount_provenance_score * 0.5    # up to -5

    # DHS-linked + high dollar adds modest boost
    if is_dhs_linked and amount_at_issue >= 1_000_000:
        base += 5.0
    if amount_at_issue >= 10_000_000:
        base += 5.0

    return max(0.0, min(100.0, round(base, 2)))


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def compute_scores(
    evidence_records: list[dict],
    neg_summary: dict,
    amount_reconciliation_status: str = "",
    amount_at_issue_source: str = "",
    amount_at_issue: float = 0.0,
    subaward_amount: float = 0.0,
    benign_explanation_strength: str = "none",
    benign_explanation_supported: bool = False,
    same_entity_artifact: bool = False,
    same_uei_relationship: bool = False,
    anomaly_score: float = 0.0,
    is_dhs_linked: bool = False,
) -> EvidenceScores:
    """Compute all scores and return a populated EvidenceScores."""
    s = EvidenceScores()

    s.award_linkage_score = _cap(score_award_linkage(evidence_records))
    s.amount_provenance_score = _cap(score_amount_provenance(
        amount_reconciliation_status, amount_at_issue_source,
        amount_at_issue, subaward_amount,
    ))
    s.capability_support_score = _cap(score_capability_support(evidence_records))
    s.negative_search_coverage_score = _cap(score_negative_search_coverage(neg_summary))
    s.contradiction_score = _cap(score_contradiction(evidence_records, neg_summary))
    s.benign_explanation_score = _cap(score_benign_explanation(
        benign_explanation_strength, benign_explanation_supported,
        same_entity_artifact, same_uei_relationship,
        s.amount_provenance_score, s.award_linkage_score,
    ))
    s.public_gap_score = _cap(score_public_gap(
        evidence_records, neg_summary, s.capability_support_score, s.award_linkage_score,
    ))
    s.overall_review_priority_score = compute_overall_priority(
        anomaly_score, s, is_dhs_linked, amount_at_issue, s.contradiction_score,
    )

    return s
