"""Scoring rules for high-confidence DHS public-record concern cases."""

from __future__ import annotations

from typing import Any


OFFICIAL_ADVERSE_SOURCES = {
    "doj",
    "justice.gov",
    "dhs oig",
    "oig.dhs.gov",
    "oversight.gov",
    "sam exclusions",
    "sam.gov exclusions",
    "gao",
    "gao bid protest",
    "courtlistener",
    "federal court",
    "sba oha",
    "federal register",
}

DIRECT_MATCH_TYPES = {"exact_piid", "exact_uei", "exact_cage"}
STRONG_LINKAGE_MATCH_TYPES = {
    "exact_legal_name_with_component_hint",
    "strong_normalized_name_with_component_hint",
    "high_confidence_alias_component_description",
}
NAME_ONLY_MATCH_TYPES = {"exact_legal_name", "strong_normalized_name"}


def _b(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "y"}
    return bool(value)


def _source_is_official(hit: dict[str, Any]) -> bool:
    source = str(hit.get("source_type") or hit.get("source_name") or "").lower()
    url = str(hit.get("source_url") or hit.get("url") or "").lower()
    quality = str(hit.get("source_quality") or "").lower()
    if quality == "official":
        return True
    return any(token in source or token in url for token in OFFICIAL_ADVERSE_SOURCES)


def score_public_record_case(
    hit: dict[str, Any],
    match: dict[str, Any] | None,
    *,
    benign_evidence_count: int = 0,
    gap_only_signals: int = 0,
    thin_footprint_only: bool = False,
) -> dict[str, Any]:
    """Return score, tier, and explanation for one hit/match pair.

    Hard caps implement the workflow policy:
    - Missing evidence alone cannot exceed 50.
    - Thin footprint alone cannot exceed 60.
    - 80+ requires official adverse evidence or an official contradiction.
    - Name-only matches do not reach 80 without confirmation.
    """
    official = _source_is_official(hit)
    official_contradiction = _b(hit.get("official_public_contradiction"))
    adverse_type = str(hit.get("adverse_source_type") or "").lower()
    adverse = _b(hit.get("is_adverse")) or "official adverse" in adverse_type
    match_type = str((match or {}).get("match_type") or "")
    direct = match_type in DIRECT_MATCH_TYPES
    strong_linkage = match_type in STRONG_LINKAGE_MATCH_TYPES or _b((match or {}).get("strong_award_linkage"))
    name_only = match_type in NAME_ONLY_MATCH_TYPES
    manual = _b((match or {}).get("manual_review_required"))

    score = 0
    reasons: list[str] = []

    if official and adverse and (direct or strong_linkage):
        score = 88
        reasons.append("official adverse public evidence with strong DHS award/entity linkage")
    elif official and adverse and name_only:
        score = 70
        reasons.append("official adverse public evidence with name-only linkage requiring confirmation")
    elif official and adverse and match:
        score = 65
        reasons.append("official adverse public evidence with unresolved linkage")
    elif official_contradiction and match:
        score = 62
        reasons.append("official public-record contradiction with award/entity linkage")
    elif gap_only_signals:
        score = min(50, 25 + 8 * gap_only_signals)
        reasons.append("public-record gap signals only")
    elif thin_footprint_only:
        score = 45
        reasons.append("thin public operating footprint only")
    else:
        score = 0
        reasons.append("no official adverse evidence matched")

    if benign_evidence_count:
        reduction = min(25, 10 + 5 * (benign_evidence_count - 1))
        score = max(0, score - reduction)
        reasons.append(f"benign evidence lowered score by {reduction}")

    if not official and not official_contradiction:
        score = min(score, 79)
    if gap_only_signals and not official and not official_contradiction:
        score = min(score, 50)
    if thin_footprint_only and not official and not official_contradiction:
        score = min(score, 60)
    if name_only and score >= 80:
        score = 79
        reasons.append("name-only linkage capped below tier 1 pending confirmation")
    if manual and score >= 80:
        score = 79
        reasons.append("manual-review linkage capped below tier 1")

    if score >= 80:
        tier = "tier1_official_adverse_public_record"
    elif score >= 60:
        tier = "tier2_high_public_record_concern"
    elif score >= 40:
        tier = "tier3_public_gap_only"
    elif benign_evidence_count:
        tier = "downgrade_benign_supported"
    else:
        tier = "unresolved_needs_agency_file"

    return {
        "public_record_concern_score": int(score),
        "public_record_concern_tier": tier,
        "score_reasons": "; ".join(reasons),
    }
