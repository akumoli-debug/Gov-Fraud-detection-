"""Conservative scoring for typology-first public-source leads."""

from __future__ import annotations

from typing import Any

from src.reviewer.latent_signal_extractors import clean_text, first
from src.reviewer.public_record_contradictions import benign_evidence_items, negative_search_items


SOURCE_BACKED_BENIGN_TERMS = (
    "8(a)",
    "tribal",
    "alaska native",
    "native hawaiian",
    "anc",
    "nho",
    "abilityone",
    "mentor-protege",
    "mentor protege",
    "joint venture",
    "incumbent",
    "bridge",
    "follow-on",
    "oem",
    "authorized reseller",
    "sam active",
    "active sam",
    "relevant naics",
)


def _source_backed_benign_context(candidate: dict[str, Any], supported: set[str]) -> bool:
    raw = candidate.get("_raw") or {}
    source_text = " ".join(
        clean_text(value)
        for value in (
            candidate.get("set_aside"),
            candidate.get("award_description"),
            first(raw, "sba_dsbs_status"),
            first(raw, "sam_entity_status"),
            first(raw, "claimed_client_partner_check"),
            first(raw, "usaspending_full_history"),
            first(raw, "fpds_crosscheck"),
        )
    ).lower()
    if supported & {"8(a)", "Tribal 8(a)", "ANC", "NHO", "AbilityOne", "JV/mentor-protege relationship"}:
        return any(term in source_text for term in SOURCE_BACKED_BENIGN_TERMS)
    if supported & {"incumbent/bridge", "utility/regulated-provider", "emergency/disaster context", "specialized maritime/aviation/medical/IT contractor"}:
        return any(term in source_text for term in ("incumbent", "bridge", "follow-on", "utility", "emergency", "disaster", "hurricane", "maritime", "aviation", "medical", "software", "cyber"))
    return False


def _route(score: int, benign_strength: str) -> str:
    if benign_strength == "strong" and score < 60:
        return "benign_explanation_confirmed"
    if score >= 80:
        return "high_public_record_concern"
    if score >= 60:
        return "elevated_public_record_concern"
    if score >= 40:
        return "public_gap_only"
    if benign_strength == "strong":
        return "benign_explanation_confirmed"
    return "public_gap_only"


def score_indicator_candidate(
    candidate: dict[str, Any],
    queue_hit: dict[str, Any],
    benign: dict[str, Any],
    evidence_records: list[dict[str, Any]],
    *,
    known_public_adverse: bool = False,
) -> dict[str, Any]:
    factors = list(queue_hit.get("concern_factors") or [])
    score = sum(int(factor.get("score_delta") or 0) for factor in factors)
    reasons = [str(factor.get("factor")) for factor in factors]
    negative_reasons: list[str] = []

    benign_strength = str(benign.get("benign_explanation_strength") or "none")
    supported = set(benign.get("supported_explanations") or [])
    benign_items = benign_evidence_items(evidence_records)
    source_backed_benign = bool(benign_items) or _source_backed_benign_context(candidate, supported)
    effective_benign_strength = benign_strength if source_backed_benign else "none"
    if benign_strength != "none" and not source_backed_benign:
        negative_reasons.append("benign explanations listed for testing were not treated as source-backed support")

    if effective_benign_strength == "strong":
        score -= 45
        negative_reasons.append("strong source-backed benign explanation")
    elif effective_benign_strength == "moderate":
        score -= 25
        negative_reasons.append("moderate source-backed benign explanation")
    elif effective_benign_strength == "weak":
        score -= 10
        negative_reasons.append("weak benign explanation support")

    if source_backed_benign and supported & {"8(a)", "Tribal 8(a)", "ANC", "NHO", "AbilityOne", "JV/mentor-protege relationship"}:
        score -= 20
        negative_reasons.append("source-backed set-aside, JV, tribal, ANC, NHO, AbilityOne, or mentor-protege explanation")
    if source_backed_benign and supported & {"incumbent/bridge", "specialized maritime/aviation/medical/IT contractor", "utility/regulated-provider", "emergency/disaster context"}:
        score -= 25
        negative_reasons.append("incumbent, specialty vendor, regulated provider, utility, emergency, or disaster explanation")

    if benign_items:
        score -= 20
        negative_reasons.append("loaded public evidence supports capability, SAM/NAICS, incumbent, or specialty-vendor explanation")

    negative_items = negative_search_items(evidence_records)
    if negative_items:
        score -= 10
        negative_reasons.append("negative public adverse searches completed with no public adverse case found")

    score = max(0, min(100, score))

    independent = {str(f.get("factor")) for f in factors}
    official_factors = [f for f in factors if f.get("official_or_quasi")]
    hard_public_contradiction = any(f.get("hard_public_contradiction") for f in factors)
    only_missing_or_gap = bool(factors) and all(f.get("gap_only") for f in factors)
    only_thin = bool(factors) and all(f.get("thin_footprint_only") or f.get("gap_only") for f in factors)
    only_price_outlier = bool(factors) and all(f.get("typology") == "price_or_quantity_outlier" for f in factors)
    no_official_concern = not official_factors
    typologies = set(queue_hit.get("typologies") or [])

    caps: list[str] = []
    if only_missing_or_gap:
        score = min(score, 49)
        caps.append("missing evidence or public gap alone capped at 49")
    if only_thin:
        score = min(score, 49)
        caps.append("thin public footprint alone capped at 49")
    if no_official_concern:
        score = min(score, 59)
        caps.append("no official/quasi-official concern source capped at 59")
    if only_price_outlier and len(independent) < 2:
        score = min(score, 49)
        caps.append("price or quantity outlier requires an additional concern factor above public-gap routing")
    if typologies == {"competition_modification_pattern"} and len(official_factors) < 2:
        score = min(score, 69)
        caps.append("competition/modification pattern cannot exceed elevated concern without another official/quasi-official concern factor")
    if effective_benign_strength == "strong":
        score = min(score, 39)
        caps.append("strong benign explanation caps route at benign or agency-file-needed")

    clean_linkage = bool(candidate.get("piid") or candidate.get("contract_award_unique_key")) and candidate.get("amount_reconciliation_status", "").lower() not in {"mismatch", "unresolved"}
    high_gate_met = (
        clean_linkage
        and not known_public_adverse
        and len(independent) >= 4
        and len(official_factors) >= 2
        and effective_benign_strength != "strong"
    )
    if score >= 80 and not high_gate_met:
        score = 79
        caps.append("80+ requires clean award/amount linkage, no known public adverse case, four independent concern factors, two official/quasi-official concern factors, and no strong benign explanation")
    if score >= 90 and not hard_public_contradiction:
        score = 89
        caps.append("90+ requires a hard public contradiction")

    return {
        "fraud_indicator_score": int(score),
        "fraud_indicator_route": _route(int(score), effective_benign_strength),
        "positive_concern_factor_count": len(independent),
        "official_or_quasi_concern_factor_count": len(official_factors),
        "hard_public_contradiction_found": hard_public_contradiction,
        "high_tier_requirements_met": high_gate_met and int(score) >= 80,
        "known_public_adverse_case_found": known_public_adverse,
        "negative_search_count": len(negative_items),
        "benign_explanation_strength": effective_benign_strength,
        "benign_explanation_summary": benign.get("benign_explanation_summary", "") if source_backed_benign else "No source-backed benign explanation found in loaded public evidence.",
        "score_reasons": "; ".join(reasons + negative_reasons + caps),
    }
