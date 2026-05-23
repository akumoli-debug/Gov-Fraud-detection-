"""Scoring rules for latent DHS public-evidence case hunting."""

from __future__ import annotations

from typing import Any


def _tier(score: int, benign_strength: str) -> str:
    if benign_strength in {"moderate", "strong"} and score < 80:
        return "downgrade_benign_explanation_supported"
    if score >= 80:
        return "latent_tier1_high_public_record_concern"
    if score >= 60:
        return "latent_tier2_elevated_public_record_concern"
    if score >= 40:
        return "latent_tier3_public_gap_only"
    return "latent_low_public_concern"


def score_latent_candidate(
    candidate: dict[str, Any],
    signals: dict[str, Any],
    benign: dict[str, Any],
    *,
    known_public_adverse: bool = False,
) -> dict[str, Any]:
    """Return a conservative 0-100 latent public-record concern score.

    Source/API failures do not increase score. Negative public searches reduce
    priority only as documentation that no public adverse case was found in the
    loaded public evidence; they are not proof of safety.
    """
    positives = list(signals.get("concern_factors") or [])
    public_summary = signals.get("public_evidence_summary") or {}
    score = sum(int(p.get("score_delta") or 0) for p in positives)
    negative_reasons: list[str] = []

    clean_linkage = bool(signals.get("clean_amount_provenance")) and bool(signals.get("amount_is_not_entity_aggregate"))
    if clean_linkage:
        score -= 25
        negative_reasons.append("clean official/local amount and award/subaward linkage")

    benign_strength = str(benign.get("benign_explanation_strength") or "none")
    supported = set(benign.get("supported_explanations") or [])
    if "8(a)" in supported or "Tribal 8(a)" in supported or "ANC" in supported or "NHO" in supported or "JV/mentor-protege relationship" in supported:
        score -= 20
        negative_reasons.append("strong set-aside/JV/tribal/ANC benign pathway")
    if benign_strength == "strong":
        score -= 20
        negative_reasons.append("strong benign explanation supported")
    elif benign_strength == "moderate":
        score -= 10
        negative_reasons.append("moderate benign explanation supported")

    benign_items = public_summary.get("benign_items") or []
    if any("sam" in str(item.get("claim_type", "")).lower() and item.get("supports_benign_explanation") for item in benign_items):
        score -= 20
        negative_reasons.append("active SAM or relevant NAICS support in public evidence")
    if any(str(item.get("claim_type", "")).lower() == "capability_fit" and item.get("supports_benign_explanation") for item in benign_items):
        score -= 20
        negative_reasons.append("credible website/capability/past-performance support")
    if any(str(item.get("claim_type", "")).lower() == "operating_footprint" and item.get("supports_benign_explanation") for item in benign_items):
        score -= 10
        negative_reasons.append("operating footprint supports scale")

    negative_count = len(public_summary.get("negative_searches_completed") or []) + len(public_summary.get("negative_items") or [])
    if negative_count:
        score -= 15
        negative_reasons.append("negative official/public searches documented with no relevant adverse hits")

    score = max(0, min(100, score))

    missing_only = positives and all(p.get("gap_only") for p in positives)
    thin_only = positives and all(p.get("thin_footprint_only") or p.get("gap_only") for p in positives)
    if missing_only:
        score = min(score, 50)
        negative_reasons.append("missing evidence alone capped below high concern")
    if thin_only:
        score = min(score, 60)
        negative_reasons.append("thin footprint alone capped below high concern")

    independent_factors = {str(p.get("factor")) for p in positives}
    official_factors = [p for p in positives if p.get("official_or_quasi")]
    has_hard_contradiction = any(p.get("factor") == "official_public_record_contradiction" for p in positives)
    high_requirements_met = (
        bool(signals.get("amount_over_1m"))
        and clean_linkage
        and not known_public_adverse
        and len(independent_factors) >= 4
        and len(official_factors) >= 2
        and benign_strength != "strong"
    )
    high_requirement_notes: list[str] = []
    if not signals.get("amount_over_1m"):
        high_requirement_notes.append("amount below threshold")
    if not clean_linkage:
        high_requirement_notes.append("clean amount linkage missing")
    if known_public_adverse:
        high_requirement_notes.append("known public adverse case excluded")
    if len(independent_factors) < 4:
        high_requirement_notes.append("fewer than 4 independent concern factors")
    if len(official_factors) < 2:
        high_requirement_notes.append("fewer than 2 official/quasi-official concern factors")
    if benign_strength == "strong":
        high_requirement_notes.append("strong benign explanation supported")

    if score >= 80 and not high_requirements_met:
        score = 79
    if score >= 90 and not has_hard_contradiction:
        score = 89
        high_requirement_notes.append("90+ requires a hard public contradiction")

    return {
        "latent_public_record_concern_score": int(score),
        "latent_public_record_concern_tier": _tier(int(score), benign_strength),
        "score_reasons": "; ".join([p.get("factor", "") for p in positives] + negative_reasons + high_requirement_notes),
        "positive_concern_factor_count": len(independent_factors),
        "official_or_quasi_concern_factor_count": len(official_factors),
        "known_public_adverse_case_found": known_public_adverse,
        "high_tier_requirements_met": high_requirements_met,
        "hard_public_contradiction_found": has_hard_contradiction,
        "negative_search_count": negative_count,
    }
