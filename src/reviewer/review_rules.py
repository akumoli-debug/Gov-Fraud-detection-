"""Bucket assignment, priority scoring, and label generation for ReviewCandidate."""

from __future__ import annotations

from .models import ReviewCandidate
from .benign_explanations import parse_explanations, review_status_from_explanations


# ---------------------------------------------------------------------------
# Bucket assignment
# ---------------------------------------------------------------------------

def _tier_number(tier_str: str) -> str:
    """Extract '2' or '3' (or '') from a full tier label like 'Tier 2 - ...' or bare '2'."""
    t = str(tier_str).strip()
    if t in ("2", "3"):
        return t
    tl = t.lower()
    if "tier 2" in tl or "tier2" in tl:
        return "2"
    if "tier 3" in tl or "tier3" in tl:
        return "3"
    return ""


def assign_bucket(rc: ReviewCandidate) -> str:
    """
    Assign a review bucket based on tier and corroboration signals.

    Buckets:
      tier2_ready           — tier_after_suggested == Tier 2 with external corroboration
      tier3_corroborated    — tier 3 with identity corroboration
      tier3_contract_only   — tier 3, no external corroboration
      low_priority          — low anomaly score and no corroboration
    """
    tier = _tier_number(rc.tier_after_suggested)
    ext = rc.external_corroboration_found
    scope = str(rc.strongest_corroboration_scope).strip().lower()

    if tier == "2" and ext:
        return "tier2_ready"

    if tier == "2":
        # Tier 2 suggested but not externally corroborated yet
        return "tier3_corroborated"

    if tier == "3":
        tier_label = str(rc.tier_after_suggested).lower()
        identity_corroborated = "identity corroborated" in tier_label or "corroborated" in tier_label
        if ext or identity_corroborated or scope in ("award_specific", "entity_award_profile", "uei_exact", "award_history_only"):
            return "tier3_corroborated"
        if rc.anomaly_score < 0.25 and not ext:
            return "low_priority"
        return "tier3_contract_only"

    # Default: no tier signal
    if rc.anomaly_score < 0.15:
        return "low_priority"
    return "tier3_contract_only"


# ---------------------------------------------------------------------------
# Priority scoring
# ---------------------------------------------------------------------------

def compute_priority(rc: ReviewCandidate) -> float:
    """
    Compute a 0–1 priority score for reviewer queue ordering.

    Base: anomaly_score * 0.6
    Adjustments (additive, capped at 1.0):
      +0.25 if tier2_ready bucket
      +0.15 if tier3_corroborated bucket
      +0.10 if exact_award_match_found
      +0.10 if anomaly_context_match_found
      +0.08 if relationship_match_found
      +0.05 if tier2_eligible_evidence_count >= 2
      -0.15 if benign_explanation_supported
      -0.10 if false_positive_risk == "high"
    """
    score = rc.anomaly_score * 0.6

    bucket = rc.review_bucket
    if bucket == "tier2_ready":
        score += 0.25
    elif bucket == "tier3_corroborated":
        score += 0.15

    if rc.exact_award_match_found:
        score += 0.10
    if rc.anomaly_context_match_found:
        score += 0.10
    if rc.relationship_match_found:
        score += 0.08
    if rc.tier2_eligible_evidence_count >= 2:
        score += 0.05

    if rc.benign_explanation_supported:
        score -= 0.15
    if str(rc.false_positive_risk).strip().lower() == "high":
        score -= 0.10

    return max(0.0, min(1.0, round(score, 4)))


# ---------------------------------------------------------------------------
# Labels and next steps
# ---------------------------------------------------------------------------

_BUCKET_LABELS: dict[str, str] = {
    "tier2_ready": "Public-source risk indicator — tier escalation warranted",
    "tier3_corroborated": "Public-source risk indicator — identity corroborated, contract-data review required",
    "tier3_contract_only": "Contract-data anomaly — public-source identity not yet corroborated",
    "low_priority": "Low-priority contract-data anomaly — analyst discretion",
}

_BUCKET_NEXT_STEPS: dict[str, str] = {
    "tier2_ready": "Escalate to Tier 2 review; request award file and subrecipient documentation.",
    "tier3_corroborated": "Review award file for anomaly context; corroborate via additional public sources before escalation.",
    "tier3_contract_only": "Verify entity identity via SAM.gov/USASpending; review award file for anomaly context.",
    "low_priority": "Queue for periodic review; no immediate escalation recommended.",
}


def assign_labels(rc: ReviewCandidate) -> tuple[str, str]:
    """Return (recommended_label, recommended_next_step) for this candidate."""
    label = _BUCKET_LABELS.get(rc.review_bucket, "Requires analyst review")
    next_step = _BUCKET_NEXT_STEPS.get(rc.review_bucket, "Review award file and public sources.")
    return label, next_step


# ---------------------------------------------------------------------------
# Full rule application
# ---------------------------------------------------------------------------

def apply_rules(rc: ReviewCandidate) -> ReviewCandidate:
    """Apply all rules in place; return the same (mutated) ReviewCandidate."""
    rc.review_bucket = assign_bucket(rc)

    benign_info = parse_explanations(rc.raw)
    rc.review_status = review_status_from_explanations(
        benign_info, rc.external_corroboration_found
    )

    rc.priority_score = compute_priority(rc)
    rc.recommended_label, rc.recommended_next_step = assign_labels(rc)
    return rc
