"""Bucket assignment, priority scoring, and label generation for ReviewCandidate."""

from __future__ import annotations

import re

from .models import ReviewCandidate
from .benign_explanations import (
    evaluate_benign_explanations,
    parse_explanations,
    review_status_from_explanations,
)
from .ardent_methodology import apply_ardent_methodology

LEGAL_SUFFIXES = {
    "llc",
    "l l c",
    "inc",
    "incorporated",
    "corp",
    "corporation",
    "co",
    "company",
    "ltd",
    "limited",
    "lp",
    "llp",
    "pllc",
}
TIER2_SCOPES = {"relationship_specific", "anomaly_context_specific", "contradiction_or_enforcement"}
TIER2_BASES = {"award_id_exact", "relationship_context", "anomaly_context"}
HIGH_SEVERITY_SOURCES = {"sam.gov", "sam exclusions", "sam_exclusions", "courtlistener", "gao", "doj", "oig", "doj/oig", "oversight.gov"}
HIGH_SEVERITY_TERMS = {
    "exclusion",
    "excluded",
    "debar",
    "debarment",
    "suspension",
    "suspended",
    "litigation",
    "court",
    "settlement",
    "enforcement",
    "procurement integrity",
    "false certification",
    "certification",
    "set-aside",
    "size standard",
}
BENIGN_STRENGTH_ORDER = {"none": 0, "weak": 1, "moderate": 2, "strong": 3}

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


def _truthy(value: object) -> bool:
    return str(value or "").strip().lower() in {"true", "1", "yes", "y"}


def _text(*values: object) -> str:
    return " ".join(str(v or "") for v in values)


def _norm_name(value: object) -> str:
    text = str(value or "").lower().replace("&", " and ")
    text = re.sub(r"[^a-z0-9]+", " ", text)
    tokens = [tok for tok in text.split() if tok not in LEGAL_SUFFIXES]
    return " ".join(tokens)


def _norm_address(value: object) -> str:
    text = str(value or "").lower()
    text = re.sub(r"[^a-z0-9]+", " ", text)
    replacements = {
        "street": "st",
        "avenue": "ave",
        "road": "rd",
        "suite": "ste",
        "floor": "fl",
    }
    tokens = [replacements.get(tok, tok) for tok in text.split()]
    return " ".join(tokens)


def _near_same_name(left: str, right: str) -> bool:
    a = _norm_name(left)
    b = _norm_name(right)
    if not a or not b:
        return False
    if a == b:
        return True
    compact_a = a.replace(" ", "")
    compact_b = b.replace(" ", "")
    if compact_a == compact_b:
        return True
    if compact_a and compact_b and (compact_a in compact_b or compact_b in compact_a):
        shorter = min(len(compact_a), len(compact_b))
        longer = max(len(compact_a), len(compact_b))
        return shorter / longer >= 0.86
    return False


def _split_relationship_label(label: str) -> tuple[str, str]:
    if "->" not in str(label or ""):
        return "", ""
    left, right = str(label).split("->", 1)
    return left.strip(), right.strip()


def _note(record: dict) -> str:
    return str(record.get("note") or record.get("notes") or "").strip()


def _record_source(record: dict) -> str:
    return str(record.get("source_name") or record.get("source") or "").strip().lower()


def _record_reference(record: dict) -> str:
    return str(record.get("url") or record.get("raw_reference") or record.get("official_source_id") or "").strip()


def is_external_record(record: dict) -> bool:
    source = _record_source(record)
    return bool(source) and str(record.get("evidence_origin", "")).strip() == "external_checked_source"


def is_public_match_record(record: dict) -> bool:
    return bool(_truthy(record.get("matched")) and is_external_record(record) and _record_reference(record) and _note(record))


def evidence_scope_category(record: dict) -> str:
    """Classify what a public-source evidence record actually corroborates."""
    if not is_public_match_record(record):
        return "none"
    if has_high_severity_external_evidence([record]):
        return "contradiction_or_enforcement"

    scope = str(record.get("corroboration_scope", "")).strip().lower()
    basis = str(record.get("match_basis", "")).strip().lower()
    etype = str(record.get("evidence_type", "")).strip().lower()

    if scope in {"anomaly_relevant", "anomaly_context_specific"} or basis == "anomaly_context":
        return "anomaly_context_specific"
    if scope == "relationship_specific" or basis == "relationship_context":
        return "relationship_specific"
    if scope == "award_specific" or basis == "award_id_exact":
        return "award_presence_only"
    if etype in {"entity_registration", "entity_award_profile", "award_history"} or basis in {"uei_exact", "normalized_name_with_award_context"}:
        return "entity_presence_only"
    if scope in {"award_history_only", "entity_award_profile", "uei_exact"}:
        return "entity_presence_only"
    return "entity_presence_only"


def is_tier2_eligible_record(record: dict) -> bool:
    category = evidence_scope_category(record)
    return bool(
        is_public_match_record(record)
        and category in TIER2_SCOPES
        and str(record.get("tier_relevance", "")).strip().lower() in {"medium", "high"}
    )


def has_high_severity_external_evidence(records: list[dict]) -> bool:
    for record in records:
        source = _record_source(record)
        if not (_truthy(record.get("matched")) and is_external_record(record) and source in HIGH_SEVERITY_SOURCES):
            continue
        combined = _text(
            record.get("evidence_type"),
            record.get("match_basis"),
            record.get("corroboration_scope"),
            record.get("title"),
            record.get("snippet"),
            record.get("note"),
            record.get("notes"),
        ).lower()
        if any(term in combined for term in HIGH_SEVERITY_TERMS):
            return True
    return False


def _extract_relationship_identity(rc: ReviewCandidate) -> None:
    left, right = _split_relationship_label(rc.entity_name)
    if left and not rc.prime_entity_name:
        rc.prime_entity_name = left
    if right and not rc.subawardee_entity_name:
        rc.subawardee_entity_name = right

    for record in rc.evidence_records:
        role = str(record.get("subject_role", "")).strip().lower()
        name = str(record.get("subject_name", "")).strip()
        uei = str(record.get("subject_uei", "")).strip()
        if role == "prime":
            rc.prime_entity_name = rc.prime_entity_name or name
            rc.prime_uei = rc.prime_uei or uei
            rc.prime_address = rc.prime_address or str(record.get("subject_address") or record.get("address") or "").strip()
        elif role in {"subawardee", "subrecipient"}:
            rc.subawardee_entity_name = rc.subawardee_entity_name or name
            rc.subawardee_uei = rc.subawardee_uei or uei
            rc.subawardee_address = rc.subawardee_address or str(record.get("subject_address") or record.get("address") or "").strip()

    identifiers = [part.strip() for part in str(rc.raw.get("candidate_relationship_identifiers_used", "")).split(";") if part.strip()]
    uei_like = [part for part in identifiers if re.fullmatch(r"[A-Z0-9]{12}", part)]
    if not rc.prime_uei and uei_like:
        rc.prime_uei = uei_like[0]
    if not rc.subawardee_uei and len(uei_like) >= 2:
        rc.subawardee_uei = uei_like[-1]
    if not rc.subawardee_uei and rc.uei and rc.candidate_type == "relationship":
        rc.subawardee_uei = rc.uei


def detect_identity_artifacts(rc: ReviewCandidate) -> None:
    _extract_relationship_identity(rc)
    same_uei = bool(rc.prime_uei and rc.subawardee_uei and rc.prime_uei == rc.subawardee_uei)
    same_name = _near_same_name(rc.prime_entity_name, rc.subawardee_entity_name)
    rc.same_uei_relationship = same_uei
    rc.same_entity_artifact = same_uei and same_name
    rc.same_uei_different_name = same_uei and not same_name


def _data_quality_unresolved(rc: ReviewCandidate) -> bool:
    text = _text(rc.flag_groups_hit, rc.flags_fired, rc.why_flagged_plain_english, rc.unresolved_questions).lower()
    return "data_quality" in text or "data quality" in text


def _source_set(records: list[dict]) -> set[str]:
    return {_record_source(r) for r in records if _record_source(r)}


def _evidence_scope_counts(records: list[dict]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for record in records:
        category = evidence_scope_category(record)
        if category == "none":
            continue
        counts[category] = counts.get(category, 0) + 1
    return counts


def _recompute_corroboration_flags(rc: ReviewCandidate, eligible: list[dict]) -> None:
    public_matches = [record for record in rc.evidence_records if is_public_match_record(record)]
    rc.evidence_scope_counts = _evidence_scope_counts(public_matches)
    rc.tier2_eligible_evidence_count = len(eligible)
    rc.exact_award_match_found = any(evidence_scope_category(r) == "award_presence_only" and str(r.get("match_basis", "")).strip().lower() == "award_id_exact" for r in public_matches)
    rc.relationship_match_found = any(evidence_scope_category(r) == "relationship_specific" for r in public_matches)
    rc.anomaly_context_match_found = any(evidence_scope_category(r) == "anomaly_context_specific" for r in public_matches)
    enforcement_found = any(evidence_scope_category(r) == "contradiction_or_enforcement" for r in public_matches)
    rc.public_corroboration_found = bool(public_matches)
    rc.public_corroboration_supports_theory = bool(eligible)
    rc.external_corroboration_found = rc.public_corroboration_supports_theory
    if enforcement_found:
        rc.strongest_corroboration_scope = "contradiction_or_enforcement"
    elif rc.anomaly_context_match_found:
        rc.strongest_corroboration_scope = "anomaly_context_specific"
    elif rc.relationship_match_found:
        rc.strongest_corroboration_scope = "relationship_specific"
    elif rc.exact_award_match_found:
        rc.strongest_corroboration_scope = "award_presence_only"
    elif public_matches:
        rc.strongest_corroboration_scope = "entity_presence_only"
    elif not eligible:
        rc.strongest_corroboration_scope = "none"


def _tier2_allowed(rc: ReviewCandidate, eligible: list[dict]) -> bool:
    if not eligible:
        return False
    high_severity = has_high_severity_external_evidence(rc.evidence_records)
    if (rc.same_entity_artifact or rc.same_uei_different_name) and not high_severity:
        return False
    if not rc.public_corroboration_supports_theory:
        return False
    if BENIGN_STRENGTH_ORDER.get(rc.benign_explanation_strength, 0) >= BENIGN_STRENGTH_ORDER["moderate"] and not high_severity:
        return False
    if rc.benign_explanation_supported and not high_severity:
        return False
    if _data_quality_unresolved(rc) and not high_severity and not (rc.exact_award_match_found and rc.anomaly_context_match_found):
        return False

    sources = _source_set(eligible)
    usaspending_only = sources <= {"usaspending"}
    if usaspending_only:
        if rc.same_uei_relationship:
            return False
        if rc.relationship_match_found and rc.prime_uei and rc.subawardee_uei and rc.prime_uei != rc.subawardee_uei and not rc.benign_explanation_supported:
            return True
        if rc.exact_award_match_found and rc.anomaly_context_match_found:
            return True
        return False

    if rc.exact_award_match_found and rc.anomaly_context_match_found:
        return True
    if high_severity:
        return True
    if rc.relationship_match_found and rc.prime_uei and rc.subawardee_uei and rc.prime_uei != rc.subawardee_uei and not rc.benign_explanation_supported:
        return True
    return False


def assign_bucket(rc: ReviewCandidate) -> str:
    """
    Assign a review bucket based on tier and corroboration signals.

    Buckets:
      tier2_ready           — tier_after_suggested == Tier 2 with external corroboration
      tier3_corroborated    — tier 3 with identity corroboration
      tier3_contract_only   — tier 3, no external corroboration
      low_priority          — low anomaly score and no corroboration
    """
    if getattr(rc, "same_entity_artifact", False) and not (
        has_high_severity_external_evidence(rc.evidence_records) and rc.public_corroboration_supports_theory
    ):
        return "tier3_corroborated" if rc.external_corroboration_found else "tier3_contract_only"
    if getattr(rc, "same_uei_different_name", False) and not (
        has_high_severity_external_evidence(rc.evidence_records) and rc.public_corroboration_supports_theory
    ):
        return "tier3_corroborated" if rc.external_corroboration_found else "tier3_contract_only"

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
        if ext or identity_corroborated or scope in ("award_specific", "entity_award_profile", "uei_exact", "award_history_only", "entity_presence_only", "award_presence_only"):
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
    Compute a 0–100 priority score for reviewer queue ordering.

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
    anomaly = rc.anomaly_score if rc.anomaly_score <= 1 else rc.anomaly_score / 100
    score = anomaly * 60

    bucket = rc.review_bucket
    if bucket == "tier2_ready":
        score += 20
    elif bucket == "tier3_corroborated":
        score += 10

    if rc.exact_award_match_found:
        score += 8
    if rc.anomaly_context_match_found:
        score += 10
    if rc.relationship_match_found:
        score += 5
    if rc.tier2_eligible_evidence_count >= 2:
        score += 4
    if rc.is_dhs_linked and rc.amount_at_issue >= rc.materiality_threshold >= 1_000_000:
        score += 5

    if rc.benign_explanation_supported:
        score -= 20
    if str(rc.false_positive_risk).strip().lower() == "high":
        score -= 20
    if rc.same_entity_artifact:
        score -= 35
    elif rc.same_uei_different_name:
        score -= 20

    return max(0.0, min(100.0, round(score, 2)))


def compute_high_suspicion_score(rc: ReviewCandidate) -> float:
    anomaly = rc.anomaly_score if rc.anomaly_score <= 1 else rc.anomaly_score / 100
    score = anomaly * 25
    if rc.is_dhs_linked:
        score += 12
    else:
        score -= 18
    if rc.amount_at_issue >= rc.materiality_threshold >= 1_000_000:
        score += 12
    if rc.exact_award_match_found:
        score += 18
    if rc.anomaly_context_match_found:
        score += 22
    if rc.relationship_match_found and rc.prime_uei and rc.subawardee_uei and rc.prime_uei != rc.subawardee_uei:
        score += 14
    if has_high_severity_external_evidence(rc.evidence_records):
        score += 28
    if "set_aside" in _text(rc.flag_groups_hit, rc.flags_fired).lower() or "eligibility" in _text(rc.flag_groups_hit, rc.flags_fired).lower():
        score += 8
    if any(term in _text(rc.flag_groups_hit, rc.flags_fired, rc.why_flagged_plain_english).lower() for term in ["limited", "sole source", "not competed", "one offer"]):
        score += 8
    if not rc.benign_explanation_supported and str(rc.false_positive_risk).lower() != "high":
        score += 8
    if rc.public_corroboration_supports_theory:
        score += 10
    if rc.amount_at_issue >= 10_000_000:
        score += 15
    elif rc.amount_at_issue >= 5_000_000:
        score += 10
    elif rc.amount_at_issue >= 1_000_000:
        score += 5

    if rc.same_uei_relationship:
        score -= 35
    if _near_same_name(rc.prime_entity_name, rc.subawardee_entity_name):
        score -= 18
    if rc.matched_source_count > 0 and rc.tier2_eligible_evidence_count == 0:
        score -= 12
    if rc.evidence_scope_counts.get("entity_presence_only", 0) and not rc.public_corroboration_supports_theory:
        score -= 12
    if rc.evidence_scope_counts.get("award_presence_only", 0) and not rc.anomaly_context_match_found:
        score -= 12
    if not rc.exact_award_match_found:
        score -= 10
    if not rc.anomaly_context_match_found:
        score -= 10
    if _data_quality_unresolved(rc):
        score -= 14
    if rc.benign_explanation_supported:
        score -= 22
    if str(rc.false_positive_risk).strip().lower() == "high":
        score -= 24
    if rc.amount_at_issue and rc.amount_at_issue < rc.materiality_threshold:
        score -= 8
    if not rc.amount_at_issue:
        score -= 12
    return max(0.0, min(100.0, round(score, 2)))


def priority_label(score: float) -> str:
    if score >= 70:
        return "High"
    if score >= 40:
        return "Medium"
    return "Low"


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
    if rc.same_entity_artifact:
        return (
            "Likely same-UEI / self-reference data artifact",
            "Validate raw source rows and the award file only if needed; do not escalate based only on relationship-specific USASpending corroboration.",
        )
    if rc.same_uei_different_name:
        return (
            "Same-UEI identity-resolution issue",
            "Resolve entity identity in source rows and agency file before considering any escalation.",
        )
    if rc.is_dhs_linked and rc.amount_at_issue >= rc.materiality_threshold >= 1_000_000 and not rc.public_corroboration_supports_theory:
        return (
            "DHS high-materiality anomaly requiring deeper public-source research",
            "Continue DHS public-source anomaly triage and request agency-file context before any tier escalation.",
        )
    label = _BUCKET_LABELS.get(rc.review_bucket, "Requires analyst review")
    next_step = _BUCKET_NEXT_STEPS.get(rc.review_bucket, "Review award file and public sources.")
    return label, next_step


def _append_unique(existing: str, addition: str) -> str:
    parts = [part.strip() for part in str(existing or "").split(";") if part.strip()]
    if addition not in parts:
        parts.append(addition)
    return "; ".join(parts)


def _build_key_reasons(rc: ReviewCandidate) -> list[str]:
    reasons: list[str] = []
    if rc.same_entity_artifact:
        reasons.append("same UEI and near-identical normalized relationship names")
    elif rc.same_uei_different_name:
        reasons.append("same UEI on both sides with materially different names")
    if rc.exact_award_match_found:
        reasons.append("external exact award match")
    if rc.relationship_match_found:
        reasons.append("external relationship-specific corroboration")
    if rc.anomaly_context_match_found:
        reasons.append("external anomaly-context corroboration")
    if rc.is_dhs_linked:
        reasons.append(f"DHS-linked contract ({rc.dhs_component or 'DHS component unresolved'})")
    if rc.meets_materiality_threshold:
        reasons.append(f"amount at issue meets ${rc.materiality_threshold:,.0f} threshold")
    if _data_quality_unresolved(rc):
        reasons.append("unresolved data-quality warning")
    if rc.benign_explanation_supported:
        reasons.append("possible benign explanation supported")
    if rc.high_confidence_public_record_case:
        reasons.append("Ardent-style high-confidence agency-file review candidate")
    if rc.ardent_style_reason_codes:
        reasons.extend(rc.ardent_style_reason_codes[:5])
    if not reasons:
        reasons.append("contract-data candidate requires source validation")
    return reasons


def _agency_file_questions(rc: ReviewCandidate) -> list[str]:
    questions = [
        "Review proposals, representations/certifications, invoices, payment records, subcontracting plans, contracting officer notes, emails, and award files before any conclusion.",
        "Validate whether public-source entity and award records refer to the same legal entity and award action.",
    ]
    if rc.same_uei_relationship:
        questions.append("Verify whether same-UEI prime/subawardee relationship is a reporting artifact or legally meaningful self-subaward.")
    if rc.same_uei_different_name:
        questions.append("Resolve whether same UEI represents one entity, affiliate reporting, source-system normalization, or a true separate counterparty issue.")
    if rc.exact_award_match_found or rc.relationship_match_found:
        questions.append("Compare the public-source award context to agency award-file records and subaward documentation.")
    if rc.is_dhs_linked:
        questions.append("Confirm DHS component, award office, funding office, source selection record, modifications, invoices, delivery records, and subcontracting-plan context in agency files.")
    if rc.deeper_research_needed:
        questions.append("Use the deeper public-source research plan to check for non-obvious procurement-integrity context before lowering priority.")
    return questions


def _identity_confidence(rc: ReviewCandidate) -> str:
    if rc.same_entity_artifact:
        return "high"
    if rc.same_uei_relationship:
        return "medium"
    if rc.prime_uei and rc.subawardee_uei:
        return "high"
    if rc.uei or rc.prime_entity_name or rc.subawardee_entity_name or rc.entity_name:
        return "medium"
    return "low"


def _methodology_stage(rc: ReviewCandidate, tier2_allowed: bool) -> str:
    if tier2_allowed:
        return "agency_file_review_candidate"
    if has_high_severity_external_evidence(rc.evidence_records):
        return "contradiction_or_enforcement_signal"
    if rc.anomaly_context_match_found:
        return "anomaly_context_corroborated"
    if rc.relationship_match_found and rc.public_corroboration_supports_theory:
        return "relationship_corroborated"
    if rc.public_corroboration_found:
        return "public_presence_only"
    if rc.is_dhs_linked and rc.amount_at_issue >= rc.materiality_threshold >= 1_000_000:
        return "identity_verified" if rc.identity_checked else "anomaly_only"
    if rc.identity_checked:
        return "identity_verified"
    return "anomaly_only"


def _methodology_failure_reason(rc: ReviewCandidate, eligible: list[dict], tier2_allowed: bool) -> str:
    if tier2_allowed:
        return ""
    if rc.same_entity_artifact:
        return "Same UEI and normalized same-name relationship detected; public evidence does not independently corroborate a suspicious theory."
    if rc.same_uei_different_name:
        return "Same UEI with materially different names requires identity resolution before Tier 2 consideration."
    if not rc.public_corroboration_found:
        return "No matched external public-source evidence survived source validation."
    if not rc.public_corroboration_supports_theory:
        return "Public evidence confirms only entity or award presence, not the suspicious theory."
    if rc.benign_explanation_supported:
        return "A possible benign explanation is supported strongly enough to block automatic Tier 2 escalation."
    if _data_quality_unresolved(rc):
        return "Unresolved data-quality warning remains before escalation."
    if not eligible:
        return "No deduplicated Tier-2-eligible external evidence remained after source and relevance checks."
    return "Public-source corroboration did not satisfy the Tier 2 methodology gate."


# ---------------------------------------------------------------------------
# Full rule application
# ---------------------------------------------------------------------------

def apply_rules(rc: ReviewCandidate) -> ReviewCandidate:
    """Apply all rules in place; return the same (mutated) ReviewCandidate."""
    rc.anomaly_detected = bool(
        rc.anomaly_score > 0
        or str(rc.flag_groups_hit or "").strip()
        or str(rc.flags_fired or "").strip()
        or str(rc.why_flagged_plain_english or "").strip()
    )
    detect_identity_artifacts(rc)
    rc.identity_checked = True
    rc.identity_confidence = _identity_confidence(rc)

    has_records = bool(rc.evidence_records)
    eligible = [record for record in rc.evidence_records if is_tier2_eligible_record(record)]
    if has_records:
        _recompute_corroboration_flags(rc, eligible)
    else:
        rc.public_corroboration_found = bool(rc.public_corroboration_found or rc.external_corroboration_found)

    forced_benign: list[tuple[str, str]] = []
    if rc.same_entity_artifact:
        forced_benign.extend([("same UEI", "strong"), ("same normalized legal name", "strong")])
    elif rc.same_uei_different_name:
        forced_benign.append(("same UEI", "moderate"))
    if rc.prime_address and rc.subawardee_address and _norm_address(rc.prime_address) == _norm_address(rc.subawardee_address):
        forced_benign.append(("shared registered-agent or business address", "moderate"))

    benign_eval = evaluate_benign_explanations(
        rc.raw,
        extra_text=_text(rc.possible_innocent_explanations, rc.unresolved_questions),
        forced_reasons=forced_benign,
    )
    rc.benign_explanations_tested = True
    rc.benign_explanation_strength = str(benign_eval["benign_explanation_strength"])
    rc.benign_explanation_reasons = list(benign_eval["benign_explanation_reasons"])
    if benign_eval["benign_explanation_supported"]:
        rc.benign_explanation_supported = True

    high_severity = has_high_severity_external_evidence(rc.evidence_records)
    if rc.same_entity_artifact:
        rc.benign_explanation_supported = True
        rc.benign_explanation_strength = "strong"
        rc.false_positive_risk = "high"
        rc.review_status = "possible_benign"
        if not high_severity:
            rc.tier_after_suggested = "Tier 3 - identity corroborated; anomaly unresolved"
            rc.relationship_match_found = False
            rc.anomaly_context_match_found = False
            rc.exact_award_match_found = False
            rc.external_corroboration_found = False
            rc.public_corroboration_supports_theory = False
            rc.tier2_eligible_evidence_count = 0
            rc.strongest_corroboration_scope = "entity_presence_only" if rc.public_corroboration_found or rc.matched_source_count else "none"
        rc.unresolved_questions = _append_unique(
            rc.unresolved_questions,
            "Verify whether same-UEI prime/subawardee relationship is a reporting artifact or legally meaningful self-subaward.",
        )
    elif rc.same_uei_different_name:
        rc.false_positive_risk = rc.false_positive_risk if str(rc.false_positive_risk).lower() in {"medium", "high"} else "medium"
        rc.review_status = "unresolved"
        if not high_severity:
            rc.tier_after_suggested = "Tier 3 - identity corroborated; anomaly unresolved"
            rc.relationship_match_found = False
            rc.external_corroboration_found = False
            rc.public_corroboration_supports_theory = False
            rc.tier2_eligible_evidence_count = 0
            if not rc.strongest_corroboration_scope or rc.strongest_corroboration_scope == "relationship_specific":
                rc.strongest_corroboration_scope = "entity_presence_only" if rc.public_corroboration_found or rc.matched_source_count else "none"

    tier2_allowed = _tier2_allowed(rc, eligible)
    if has_records and not tier2_allowed:
        if _tier_number(rc.tier_after_suggested) == "2":
            rc.tier_after_suggested = "Tier 3 - identity corroborated; anomaly unresolved" if rc.public_corroboration_found or rc.matched_source_count else "Tier 3 - contract-data candidate only"
        if rc.same_entity_artifact:
            rc.strongest_corroboration_scope = "entity_presence_only" if rc.public_corroboration_found or rc.matched_source_count else "none"
    elif tier2_allowed:
        rc.public_corroboration_supports_theory = True

    rc.review_bucket = assign_bucket(rc)

    if not rc.review_status:
        benign_info = parse_explanations(rc.raw)
        rc.review_status = review_status_from_explanations(
            benign_info, rc.external_corroboration_found
        )

    rc.reporter_methodology_stage = _methodology_stage(rc, tier2_allowed and rc.review_bucket == "tier2_ready")
    rc.methodology_failure_reason = _methodology_failure_reason(rc, eligible, tier2_allowed and rc.review_bucket == "tier2_ready")
    rc.agency_file_questions = _agency_file_questions(rc)
    rc.missing_agency_file_questions = list(rc.agency_file_questions)
    apply_ardent_methodology(rc, min_high_priority_amount=rc.materiality_threshold or 1_000_000.0)

    rc.priority_score = compute_priority(rc)
    rc.priority_label = priority_label(rc.priority_score)
    rc.high_suspicion_score = compute_high_suspicion_score(rc)
    rc.recommended_label, rc.recommended_next_step = assign_labels(rc)
    if rc.high_confidence_public_record_case:
        rc.recommended_label = "High-confidence public-source procurement-integrity concern"
        rc.recommended_next_step = "Treat as a high-priority agency-file review candidate; do not treat as a final finding."
    rc.key_reasons = _build_key_reasons(rc)
    return rc
