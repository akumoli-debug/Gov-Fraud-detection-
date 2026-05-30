"""Bound additive signal scores and explain final routing gates."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from src.reviewer.latent_signal_extractors import clean_text


@dataclass(frozen=True)
class NormalizedScore:
    raw_signal_score: int
    final_score_0_100: int
    gate_status: str
    route_explanation: str


def normalize_score(
    raw_score: Any,
    *,
    route: str,
    official_sources: Any = 0,
    hard_contradictions: Any = 0,
    independent_factors: Any = 0,
    strong_benign: bool = False,
    source_complete: bool = True,
    known_public_case: bool = False,
) -> NormalizedScore:
    """Return a bounded product score plus a conservative gate explanation."""

    raw = max(0, _int(raw_score))
    bounded = min(raw, 100)
    official = _int(official_sources)
    hard = _int(hard_contradictions)
    factors = _int(independent_factors)
    route_text = clean_text(route) or "public_gap_only"

    if known_public_case:
        return NormalizedScore(raw, min(bounded, 39), "excluded_known_public_case", "Known public case exclusion keeps this out of the triage queue.")
    if not source_complete:
        return NormalizedScore(raw, min(bounded, 59), "source_incomplete_hold", "Source completeness is insufficient for a final public-record route.")
    if strong_benign or route_text == "benign_explanation_confirmed":
        return NormalizedScore(raw, min(bounded, 39), "benign_explanation_confirmed", "Source-backed benign support caps the candidate below review promotion.")
    if route_text == "high_public_record_concern":
        if bounded >= 80 and official >= 2 and factors >= 4:
            return NormalizedScore(raw, bounded, "high_gate_satisfied", "80+ bounded score with multiple official/quasi-official sources and independent source-backed factors.")
        return NormalizedScore(raw, min(bounded, 79), "high_gate_not_satisfied", _blocked_reason(bounded, official, factors, high=True))
    if route_text == "elevated_public_record_concern":
        if bounded >= 60 and official >= 1:
            return NormalizedScore(raw, min(bounded, 79), "elevated_gate_satisfied", "60+ bounded score with official/quasi-official concern evidence.")
        return NormalizedScore(raw, min(bounded, 59), "elevated_gate_not_satisfied", _blocked_reason(bounded, official, factors, high=False))
    if route_text == "agency_file_needed_not_publicly_confirmable":
        if official or hard or factors >= 2:
            return NormalizedScore(raw, min(bounded, 79), "agency_file_needed_public_incomplete", "Unresolved contradiction potential exists, but loaded public records do not satisfy elevated/high gates.")
        return NormalizedScore(raw, min(bounded, 59), "agency_file_needed_metadata_limited", "Agency-file route is limited because public evidence is incomplete and official support is not present.")
    if route_text == "public_gap_only":
        return NormalizedScore(raw, min(bounded, 59), "public_gap_only_missing_evidence_or_context", "Loaded records show missing evidence or context without a source-backed contradiction.")
    return NormalizedScore(raw, min(bounded, 59), "unrecognized_route_capped", "Unrecognized route label was capped below review promotion.")


def bounded_score_for_gate(raw_score: Any) -> int:
    """Bound the additive score before it is passed to route normalization."""

    return min(max(_int(raw_score), 0), 100)


def _blocked_reason(score: int, official: int, factors: int, *, high: bool) -> str:
    missing: list[str] = []
    if high and score < 80:
        missing.append("bounded score below 80")
    if not high and score < 60:
        missing.append("bounded score below 60")
    if high and official < 2:
        missing.append("fewer than two official/quasi-official sources")
    if not high and official < 1:
        missing.append("no official/quasi-official concern evidence")
    if high and factors < 4:
        missing.append("fewer than four independent source-backed factors")
    return "; ".join(missing) or "hard gate not satisfied"


def _int(value: Any) -> int:
    try:
        return int(float(clean_text(value) or 0))
    except ValueError:
        return 0
