"""
Conservative routing label assignment for automated public evidence review.

Maps evidence scores to one of six routing labels. Never implies confirmed
wrongdoing.  Labels drive analyst workflow routing only; they are not findings.

Labels (conservative, defined in the task spec):
  downgrade_public_records_support_benign_explanation
  public_records_support_basic_relationship
  public_record_gap_agency_file_needed
  public_record_contradiction_review_needed
  amount_or_award_linkage_data_quality_issue
  unresolved_public_evidence_deeper_review_needed
"""

from __future__ import annotations

from typing import Any

from src.reviewer.evidence_scoring import EvidenceScores


# ---------------------------------------------------------------------------
# Human-readable descriptions for each label
# ---------------------------------------------------------------------------

LABEL_DESCRIPTIONS: dict[str, str] = {
    "downgrade_public_records_support_benign_explanation": (
        "Public records support a benign explanation for the flagged relationship. "
        "Candidate should be downgraded; no further escalation is recommended unless "
        "new contradicting evidence emerges."
    ),
    "public_records_support_basic_relationship": (
        "Public records confirm the basic existence of the prime-subawardee relationship "
        "and award linkage. No contradiction or public gap identified. Standard analyst "
        "review is sufficient."
    ),
    "public_record_gap_agency_file_needed": (
        "Public sources are insufficient to confirm or rule out the relationship pattern. "
        "Agency file review is needed before any further routing decision."
    ),
    "public_record_contradiction_review_needed": (
        "At least one public source returned a result that may contradict the expected "
        "relationship or entity pattern. Analyst review is needed to assess whether the "
        "contradiction is material."
    ),
    "amount_or_award_linkage_data_quality_issue": (
        "Amount provenance or award linkage has unresolved data-quality questions. "
        "Verify source fields and reconciliation status before further routing."
    ),
    "unresolved_public_evidence_deeper_review_needed": (
        "Public evidence is inconclusive. No clear benign explanation, no contradiction, "
        "and incomplete public record. Deeper research or agency file review is required."
    ),
}


LABEL_NEXT_STEPS: dict[str, str] = {
    "downgrade_public_records_support_benign_explanation": (
        "No escalation recommended. Document the public-record basis for the downgrade "
        "and retain for periodic review."
    ),
    "public_records_support_basic_relationship": (
        "Proceed with standard analyst review. No urgent escalation needed based on "
        "public sources alone."
    ),
    "public_record_gap_agency_file_needed": (
        "Request agency file: proposals, subcontracting plan, invoices, payment records, "
        "and contracting officer notes for this award. Do not escalate until agency file "
        "is reviewed."
    ),
    "public_record_contradiction_review_needed": (
        "Flag for immediate analyst attention. Retrieve the contradicting public source "
        "record (see evidence file). Do not treat as a final finding; validate against "
        "agency file before routing further."
    ),
    "amount_or_award_linkage_data_quality_issue": (
        "Resolve amount provenance fields (amount_at_issue_source, amount_at_issue_basis, "
        "amount_at_issue_award_key) and USASpending linkage before any analytical "
        "conclusion. This is a data-quality routing, not a risk escalation."
    ),
    "unresolved_public_evidence_deeper_review_needed": (
        "Run deeper public-source research queries (see deep_review_research_queries). "
        "Consider requesting agency file if public sources remain inconclusive after "
        "deeper search."
    ),
}


# ---------------------------------------------------------------------------
# Label assignment logic
# ---------------------------------------------------------------------------

def assign_label(
    scores: EvidenceScores,
    amount_reconciliation_status: str = "",
    benign_explanation_strength: str = "none",
    same_entity_artifact: bool = False,
) -> str:
    """
    Assign one routing label based on scores and context.

    Decision order (first matching rule wins):
    1. Contradiction strong → contradiction_review_needed
    2. Strong benign support + no contradiction → downgrade
    3. Data-quality amount/linkage issue → data_quality_issue
    4. Award + basic relationship confirmed, no gap → basic_relationship
    5. High public gap, low contradiction → agency_file_needed
    6. Everything else → deeper_review_needed
    """
    c = scores.contradiction_score
    b = scores.benign_explanation_score
    g = scores.public_gap_score
    al = scores.award_linkage_score
    ap = scores.amount_provenance_score
    cap = scores.capability_support_score

    # 1. Contradiction is the strongest upward signal
    if c >= 5.0:
        return "public_record_contradiction_review_needed"

    # 2. Strong benign support with no meaningful contradiction
    if b >= 7.0 and c <= 2.0:
        return "downgrade_public_records_support_benign_explanation"

    # 3. Same-entity artifact is always a downgrade if no contradiction
    if same_entity_artifact and c <= 3.0:
        return "downgrade_public_records_support_benign_explanation"

    # 4. Amount or award linkage data-quality issue
    reconciliation = str(amount_reconciliation_status or "").lower()
    has_reconciliation_issue = (
        "warning" in reconciliation or "mismatch" in reconciliation
        or "data_quality" in reconciliation or "missing" in reconciliation
    )
    if (ap <= 3.0 or al <= 2.0) and has_reconciliation_issue and c <= 3.0:
        return "amount_or_award_linkage_data_quality_issue"

    # 5. Moderate benign support + basic award linkage
    if b >= 4.0 and al >= 4.0 and c <= 2.0:
        return "public_records_support_basic_relationship"

    # 6. Basic relationship confirmed: award linked + no gap + no contradiction
    if al >= 5.0 and g <= 3.0 and c <= 2.0 and b <= 5.0:
        return "public_records_support_basic_relationship"

    # 7. High public gap: key things are missing but no contradiction
    if g >= 6.0 and c <= 3.0:
        return "public_record_gap_agency_file_needed"

    # 8. Mild contradiction + low capability (but below threshold 5.0)
    if c >= 3.0:
        return "public_record_contradiction_review_needed"

    # 9. Default: inconclusive
    return "unresolved_public_evidence_deeper_review_needed"


def strongest_public_support(
    scores: EvidenceScores,
    evidence_records: list[dict],
    neg_summary: dict,
    benign_explanation_strength: str,
) -> str:
    """Return a one-line description of the strongest positive public signal."""
    if scores.benign_explanation_score >= 7:
        return f"Benign explanation supported ({benign_explanation_strength} strength)"
    if scores.award_linkage_score >= 8:
        return "Prime award confirmed in USASpending with high confidence"
    if scores.capability_support_score >= 7:
        return "Multiple independent capability signals found in public web"
    if scores.award_linkage_score >= 5:
        return "Prime award located in USASpending"
    if scores.capability_support_score >= 5:
        return "Some web presence found for subawardee"
    return "No strong positive public signal identified"


def strongest_public_gap(
    scores: EvidenceScores,
    evidence_records: list[dict],
) -> str:
    """Return a one-line description of the most important missing evidence."""
    if scores.award_linkage_score <= 2:
        return "Prime award not found in USASpending (checked)"
    if scores.capability_support_score <= 1:
        cap_live = [
            r for r in evidence_records
            if str(r.get("evidence_role", "")) == "capability_evidence"
            and str(r.get("status", "")) not in {
                "offline_search_url_generated", "skipped_missing_client",
                "skipped_missing_api_key", "not_checked_offline",
            }
        ]
        if cap_live:
            return "No capability evidence found for subawardee (web checked)"
        return "Capability evidence not checked (offline or client unavailable)"
    sam_records = [
        r for r in evidence_records
        if str(r.get("evidence_role", "")) == "sam_entity_registration"
    ]
    sam_live = [r for r in sam_records if str(r.get("status", "")) == "checked"]
    if sam_live and not any(r.get("matched") for r in sam_live):
        return "Subawardee not found in SAM.gov entity registration (checked)"
    return "No critical public gap identified"


def strongest_public_contradiction(
    scores: EvidenceScores,
    neg_summary: dict,
) -> str:
    """Return a one-line description of the most significant contradiction, if any."""
    if neg_summary.get("has_exclusion_or_debarment_hit"):
        return "SAM exclusion or debarment/suspension record found"
    if neg_summary.get("has_dhs_oig_hit"):
        return "DHS OIG public mention found"
    if neg_summary.get("has_gao_protest_hit"):
        return "GAO bid protest mention found"
    if neg_summary.get("has_litigation_hit"):
        return "CourtListener litigation record found"
    if neg_summary.get("has_oversight_mention"):
        return "Oversight.gov mention found"
    if scores.contradiction_score >= 2.0:
        return "Minor contradiction signal in evidence text (requires analyst review)"
    return "No public contradiction found"


# ---------------------------------------------------------------------------
# Full decision record
# ---------------------------------------------------------------------------

def make_review_decision(
    scores: EvidenceScores,
    evidence_records: list[dict],
    neg_summary: dict,
    amount_reconciliation_status: str = "",
    benign_explanation_strength: str = "none",
    same_entity_artifact: bool = False,
) -> dict[str, Any]:
    """
    Return a complete decision record with label, explanations, and next step.
    """
    label = assign_label(
        scores,
        amount_reconciliation_status=amount_reconciliation_status,
        benign_explanation_strength=benign_explanation_strength,
        same_entity_artifact=same_entity_artifact,
    )
    return {
        "automated_review_label": label,
        "label_description": LABEL_DESCRIPTIONS.get(label, ""),
        "recommended_next_step": LABEL_NEXT_STEPS.get(label, ""),
        "strongest_public_support": strongest_public_support(
            scores, evidence_records, neg_summary, benign_explanation_strength,
        ),
        "strongest_public_gap": strongest_public_gap(scores, evidence_records),
        "strongest_public_contradiction": strongest_public_contradiction(scores, neg_summary),
    }
