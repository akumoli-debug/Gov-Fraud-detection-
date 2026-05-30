"""Normalize legacy review routes into the v1 public-source triage labels."""

from __future__ import annotations

from typing import Any

from src.reviewer.latent_signal_extractors import clean_text


FINAL_ROUTES = {
    "high_public_record_concern",
    "elevated_public_record_concern",
    "agency_file_needed_not_publicly_confirmable",
    "public_gap_only",
    "benign_explanation_confirmed",
    "excluded_known_public_case",
    "source_incomplete_hold",
}

LEGACY_ROUTE_MAP = {
    "public_record_contradiction": "high_public_record_concern",
    "procurement_integrity_review_candidate": "high_public_record_concern",
    "high_public_record_concern": "high_public_record_concern",
    "elevated_public_record_concern": "elevated_public_record_concern",
    "agency_file_needed": "agency_file_needed_not_publicly_confirmable",
    "agency_file_needed_not_publicly_confirmable": "agency_file_needed_not_publicly_confirmable",
    "deeper_research_needed": "agency_file_needed_not_publicly_confirmable",
    "source_incomplete": "source_incomplete_hold",
    "source_incomplete_hold": "source_incomplete_hold",
    "excluded_known_public_case": "excluded_known_public_case",
    "known_public_adverse_case": "excluded_known_public_case",
    "confirmed_benign_explanation": "benign_explanation_confirmed",
    "benign_explanation_confirmed": "benign_explanation_confirmed",
    "public_source_followup_benign_support_present": "benign_explanation_confirmed",
    "tier3_contract_only": "public_gap_only",
    "latent_low_public_concern": "public_gap_only",
    "low_public_concern": "public_gap_only",
    "confirmed_public_record_gap": "public_gap_only",
    "public_gap_only": "public_gap_only",
}


def normalize_route(
    route: Any,
    *,
    score: int | float | str | None = None,
    official_sources: int | float | str | None = None,
    hard_contradictions: int | float | str | None = None,
    independent_factors: int | float | str | None = None,
    strong_benign: bool = False,
    source_complete: bool = True,
    known_public_case: bool = False,
) -> str:
    """Return one of the final v1 route labels.

    Numeric gates preserve the hardened review standard: metadata-only or
    unsupported routes cannot be normalized upward into high/elevated concern.
    """

    if known_public_case:
        return "excluded_known_public_case"
    if not source_complete:
        return "source_incomplete_hold"
    if strong_benign:
        return "benign_explanation_confirmed"

    text = clean_text(route).lower()
    mapped = LEGACY_ROUTE_MAP.get(text, text)
    if mapped in {"high_public_record_concern", "elevated_public_record_concern"}:
        score_num = _num(score)
        official_num = _num(official_sources)
        hard_num = _num(hard_contradictions)
        factors_num = _num(independent_factors)
        if mapped == "high_public_record_concern":
            if score_num >= 80 and official_num >= 2 and factors_num >= 4:
                return "high_public_record_concern"
            if score_num >= 60 and official_num >= 1:
                return "elevated_public_record_concern"
            return "agency_file_needed_not_publicly_confirmable" if official_num or hard_num else "public_gap_only"
        if score_num >= 60 and official_num >= 1:
            return "elevated_public_record_concern"
        return "agency_file_needed_not_publicly_confirmable" if official_num or hard_num else "public_gap_only"
    if mapped in FINAL_ROUTES:
        return mapped
    if text in {"", "none", "no_route"}:
        return "public_gap_only"
    return "agency_file_needed_not_publicly_confirmable"


def normalize_row_route(row: dict[str, Any]) -> str:
    """Normalize a row that may contain fields from any legacy workflow."""

    route = (
        row.get("final_route")
        or row.get("ardent_style_route")
        or row.get("freshness_route")
        or row.get("resolver_route")
        or row.get("fraud_indicator_route")
        or row.get("route")
    )
    score = row.get("final_score") or row.get("ardent_overlay_score") or row.get("freshness_overlay_score") or row.get("fraud_indicator_score")
    official = (
        row.get("official_or_quasi_source_count")
        or row.get("official_or_quasi_contradiction_source_count")
        or row.get("audited_official_concern_source_count")
        or row.get("official_or_quasi_concern_factor_count")
    )
    hard = row.get("hard_official_contradiction_count") or row.get("audited_hard_public_contradiction_count") or row.get("hard_public_contradiction_found")
    factors = row.get("independent_factor_count") or row.get("independent_concern_factor_count") or row.get("positive_concern_factor_count")
    strong_benign = clean_text(row.get("strong_benign_explanation") or row.get("benign_explanation_strength")).lower() in {"yes", "strong"}
    source_complete = clean_text(row.get("source_complete")).lower() not in {"no", "false", "0"}
    known_public = clean_text(row.get("known_public_adverse_case_found")).lower() in {"yes", "true", "1"}
    return normalize_route(
        route,
        score=score,
        official_sources=official,
        hard_contradictions=hard,
        independent_factors=factors,
        strong_benign=strong_benign,
        source_complete=source_complete,
        known_public_case=known_public,
    )


def _num(value: Any) -> float:
    text = clean_text(value)
    if not text:
        return 0.0
    if text.lower() in {"yes", "true"}:
        return 1.0
    try:
        return float(text)
    except ValueError:
        return 0.0
