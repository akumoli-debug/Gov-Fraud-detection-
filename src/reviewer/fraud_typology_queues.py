"""Build typology-specific public-source review queues."""

from __future__ import annotations

import re
from collections import defaultdict
from statistics import median
from typing import Any, Iterable

from src.reviewer.latent_signal_extractors import (
    clean_text,
    first,
    infer_scope_category,
    norm_name,
    parse_amount,
    parse_bool,
)
from src.reviewer.public_record_contradictions import (
    ELIGIBILITY_CONTRADICTION_TERMS,
    INACTIVE_STATUS_TERMS,
    concern_evidence_items,
    days_between,
    direct_entity_names,
    is_official_or_quasi,
    item_text,
    parse_date,
    raw_key_text,
    raw_text,
    source_reference,
    state_registry_url,
)


TYPOLOGIES = [
    "false_certification_or_setaside_mismatch",
    "state_registration_contradiction",
    "pass_through_or_subcontracting_mismatch",
    "competition_modification_pattern",
    "naics_psc_capability_contradiction",
    "adverse_affiliate_or_shared_control_network",
    "price_or_quantity_outlier",
]

SET_ASIDE_TERMS = (
    "small business",
    "8(a)",
    "8a",
    "hubzone",
    "sdvosb",
    "service-disabled",
    "wosb",
    "woman owned",
    "women owned",
    "abilityone",
    "jwod",
    "anc",
    "alaska native",
    "nho",
    "native hawaiian",
    "tribal",
    "indian tribe",
)

LIMITED_COMPETITION_TERMS = (
    "not competed",
    "not available for competition",
    "only one source",
    "sole source",
    "one source",
    "one offer",
    "urgent",
    "follow-on",
    "bridge",
)

REGULATED_SCOPE_TERMS = (
    "medical",
    "health",
    "nurse",
    "clinical",
    "security guard",
    "protective",
    "aviation",
    "aircraft",
    "maritime",
    "vessel",
    "ship",
    "laboratory",
    "environmental",
    "hazardous",
    "explosive",
    "firearm",
    "utility",
)

THIN_ENTITY_TERMS = (
    "thin",
    "new entity",
    "newly formed",
    "limited history",
    "weak capability",
    "capability gap",
    "no relevant capability",
)


def concern(
    typology: str,
    factor: str,
    points: int,
    evidence: str,
    source: str,
    *,
    official: bool = False,
    hard: bool = False,
    gap_only: bool = False,
    thin_only: bool = False,
) -> dict[str, Any]:
    return {
        "typology": typology,
        "factor": factor,
        "score_delta": points,
        "evidence": clean_text(evidence),
        "source_reference": clean_text(source),
        "official_or_quasi": bool(official),
        "hard_public_contradiction": bool(hard),
        "gap_only": bool(gap_only),
        "thin_footprint_only": bool(thin_only),
    }


def _has_set_aside(candidate: dict[str, Any]) -> bool:
    text = " ".join(
        clean_text(v)
        for v in (
            candidate.get("set_aside"),
            raw_key_text(candidate, ("set_aside", "business_type", "socio", "sba", "sam", "solicitation")),
        )
    ).lower()
    return any(term in text for term in SET_ASIDE_TERMS)


def _limited_competition(candidate: dict[str, Any]) -> bool:
    raw = candidate.get("_raw") or {}
    text = " ".join(
        clean_text(v)
        for v in (
            candidate.get("extent_competed"),
            candidate.get("solicitation_procedures"),
            candidate.get("number_of_offers"),
            raw.get("sole_source_or_no_bid_flag"),
            raw.get("flag_sole_source"),
            raw.get("flag_not_competed"),
            raw.get("flag_one_offer"),
            raw.get("flags_fired"),
        )
    ).lower()
    offers = parse_amount(candidate.get("number_of_offers"))
    return offers == 1 or parse_bool(raw.get("flag_one_offer")) or any(term in text for term in LIMITED_COMPETITION_TERMS)


def _vague_description(candidate: dict[str, Any]) -> bool:
    desc = clean_text(candidate.get("award_description")).lower()
    return not desc or len(desc) < 30 or desc in {"support services", "professional services", "services", "equipment", "supplies"}


def _mod_growth(candidate: dict[str, Any]) -> float:
    raw = candidate.get("_raw") or {}
    current = parse_amount(
        first(
            raw,
            "current_total_value_of_award",
            "potential_total_value_of_award",
            "best_available_value",
            "prime_current_total_value_of_award",
        )
        or candidate.get("amount_at_issue")
    )
    original = parse_amount(
        first(
            raw,
            "base_exercised_options_val",
            "base_and_exercised_options_value",
            "federal_action_obligation",
            "total_dollars_obligated",
            "original_obligation",
            "base_obligation",
        )
    )
    if not current or not original:
        return 0.0
    return current / original if current >= original else original / current


def _formation_date(candidate: dict[str, Any]) -> Any:
    raw = candidate.get("_raw") or {}
    return parse_date(
        first(
            raw,
            "incorporation_date",
            "formation_date",
            "registration_date",
            "entity_start_date",
            "sam_initial_registration_date",
        )
    )


def _state_status_text(candidate: dict[str, Any], evidence_records: list[dict[str, Any]]) -> tuple[str, str, bool]:
    raw_status = raw_key_text(candidate, ("state", "registry", "corporate", "registration", "standing", "status"))
    for item in concern_evidence_items(evidence_records):
        text = item_text(item)
        if any(term in text.lower() for term in INACTIVE_STATUS_TERMS):
            return text, source_reference(item), is_official_or_quasi(item)
    return raw_status, state_registry_url(candidate, evidence_records) or candidate.get("source_file", "local candidate row"), bool(state_registry_url(candidate, evidence_records))


def _queue_setaside(candidate: dict[str, Any], evidence_records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not _has_set_aside(candidate):
        return []
    out: list[dict[str, Any]] = []
    text = " ".join(item_text(item) for item in concern_evidence_items(evidence_records)).lower()
    raw = raw_key_text(candidate, ("sba", "sam", "set_aside", "business_type", "certif", "eligib", "size", "affiliation")).lower()
    if any(term in f"{text} {raw}" for term in ELIGIBILITY_CONTRADICTION_TERMS):
        out.append(
            concern(
                "false_certification_or_setaside_mismatch",
                "set_aside_or_sba_eligibility_contradiction",
                30,
                "Set-aside or socioeconomic award indicator appears with local/public eligibility contradiction terms.",
                candidate.get("source_file", "local candidate row"),
                official=True,
                hard=True,
            )
        )
    elif any(term in raw for term in ("not found", "no matching", "unresolved", "needs review")):
        out.append(
            concern(
                "false_certification_or_setaside_mismatch",
                "set_aside_eligibility_public_gap",
                10,
                "Set-aside indicator exists, but loaded records only identify unresolved eligibility checks.",
                candidate.get("source_file", "local candidate row"),
                gap_only=True,
            )
        )
    return out


def _queue_state(candidate: dict[str, Any], evidence_records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    status_text, source, official = _state_status_text(candidate, evidence_records)
    out: list[dict[str, Any]] = []
    if any(term in status_text.lower() for term in INACTIVE_STATUS_TERMS):
        out.append(
            concern(
                "state_registration_contradiction",
                "state_registration_inactive_during_award_or_performance",
                30,
                f"State/SAM/local registration status text requires review: {status_text[:220]}",
                source,
                official=official,
                hard=True,
            )
        )
    award_date = parse_date(candidate.get("award_date"))
    formation = _formation_date(candidate)
    gap = days_between(formation, award_date)
    if gap is not None and gap <= 180:
        out.append(
            concern(
                "state_registration_contradiction",
                "entity_formed_close_to_award_date",
                20,
                f"Formation/registration date appears within {gap} days of award date.",
                source,
                official=official,
            )
        )
    return out


def _queue_pass_through(candidate: dict[str, Any]) -> list[dict[str, Any]]:
    if candidate.get("candidate_type") != "relationship_subaward":
        return []
    sub_amount = parse_amount(candidate.get("subaward_amount") or candidate.get("amount_at_issue"))
    prime_total = parse_amount(candidate.get("same_award_prime_total"))
    ratio = (sub_amount / prime_total) if sub_amount and prime_total else 0.0
    raw = candidate.get("_raw") or {}
    text = " ".join(clean_text(raw.get(k)) for k in ("flags_fired", "why_flagged_plain_english", "workshare_review_needed", "pass_through_review_flag")).lower()
    shared = raw_key_text(candidate, ("address", "officer", "agent", "phone", "email")).lower()
    out: list[dict[str, Any]] = []
    if sub_amount >= 1_000_000 and (ratio >= 0.5 or "pass_through" in text or "core-work" in text or "core work" in text):
        out.append(
            concern(
                "pass_through_or_subcontracting_mismatch",
                "large_subaward_or_workshare_mismatch",
                25,
                f"Relationship amount uses subaward_amount ${sub_amount:,.2f}; ratio to loaded prime total is {ratio:.1%} where calculable.",
                candidate.get("source_file", "local USAspending/subaward row"),
                official=True,
            )
        )
    if any(term in shared for term in ("same address", "shared address", "same officer", "same registered agent", "same phone", "same email")):
        out.append(
            concern(
                "pass_through_or_subcontracting_mismatch",
                "prime_sub_shared_control_indicator",
                20,
                "Loaded relationship fields identify shared address, officer, registered agent, phone, or email context.",
                candidate.get("source_file", "local candidate row"),
                official=True,
            )
        )
    if any(term in text for term in THIN_ENTITY_TERMS) and _limited_competition(candidate):
        out.append(
            concern(
                "pass_through_or_subcontracting_mismatch",
                "thin_or_new_prime_limited_competition",
                20,
                "Loaded candidate text identifies thin/new prime context plus limited competition.",
                candidate.get("source_file", "local candidate row"),
                official=True,
                thin_only=True,
            )
        )
    return out


def _queue_competition(candidate: dict[str, Any]) -> list[dict[str, Any]]:
    if candidate.get("candidate_type") == "entity_profile" or not (candidate.get("piid") or candidate.get("contract_award_unique_key")):
        return []
    out: list[dict[str, Any]] = []
    limited = _limited_competition(candidate)
    vague = _vague_description(candidate)
    growth = _mod_growth(candidate)
    if limited and (growth >= 2.0 or parse_bool((candidate.get("_raw") or {}).get("flag_many_modifications"))):
        out.append(
            concern(
                "competition_modification_pattern",
                "large_modification_growth_plus_limited_competition",
                20,
                f"Competition fields indicate limited competition and modification/value growth is {growth:.1f}x where calculable.",
                candidate.get("source_file", "local award row"),
                official=True,
            )
        )
    if limited and vague and parse_amount(candidate.get("amount_at_issue")) >= 10_000_000:
        out.append(
            concern(
                "competition_modification_pattern",
                "limited_competition_vague_high_value_scope",
                15,
                "Limited competition appears with vague description on a high-value award.",
                candidate.get("source_file", "local award row"),
                official=True,
                gap_only=True,
            )
        )
    return out


def _queue_capability(candidate: dict[str, Any], evidence_records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if candidate.get("candidate_type") == "entity_profile" or not (candidate.get("piid") or candidate.get("contract_award_unique_key")):
        return []
    raw = candidate.get("_raw") or {}
    scope = infer_scope_category(candidate)
    text = " ".join(
        clean_text(v)
        for v in (
            candidate.get("award_description"),
            candidate.get("naics"),
            candidate.get("psc"),
            raw.get("capability_questions"),
            raw.get("public_records_needed"),
            raw.get("negative_searches_to_run"),
            raw.get("flags_fired"),
            raw.get("anomaly_categories"),
        )
    ).lower()
    if scope not in {"medical", "maritime", "energy", "security", "IT", "construction"} and not any(term in text for term in REGULATED_SCOPE_TERMS):
        return []
    concern_text = " ".join(item_text(item) for item in concern_evidence_items(evidence_records)).lower()
    if any(term in f"{text} {concern_text}" for term in ("license not found", "certification not found", "no matching license", "capability contradiction", "naics mismatch", "psc mismatch")):
        return [
            concern(
                "naics_psc_capability_contradiction",
                "regulated_scope_capability_or_license_contradiction",
                25,
                "Specialized or regulated scope has a source-backed capability, NAICS/PSC, or license contradiction signal.",
                candidate.get("source_file", "local candidate row"),
                official="license" in concern_text or "sam" in concern_text or "naics" in concern_text,
                hard="contradiction" in concern_text,
            )
        ]
    if "missing website" in text or "no website" in text:
        return [
            concern(
                "naics_psc_capability_contradiction",
                "specialized_scope_public_capability_gap",
                10,
                "Specialized scope has only a public capability gap in loaded fields; missing website alone cannot upgrade.",
                candidate.get("source_file", "local candidate row"),
                gap_only=True,
                thin_only=True,
            )
        ]
    return []


def _queue_adverse_affiliate(candidate: dict[str, Any], known_records: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    raw = candidate.get("_raw") or {}
    direct = direct_entity_names(candidate)
    relationship_text = raw_key_text(candidate, ("parent", "affiliate", "officer", "owner", "registered_agent", "agent", "address")).upper()
    out: list[dict[str, Any]] = []
    for record in known_records:
        names = {norm_name(record.get("entity_name")), norm_name(record.get("recipient_name"))}
        for alias in record.get("aliases") or []:
            names.add(norm_name(alias))
        names.discard("")
        if not names or names & direct:
            continue
        if any(len(name) > 8 and name in relationship_text for name in names):
            out.append(
                concern(
                    "adverse_affiliate_or_shared_control_network",
                    "official_or_quasi_adverse_affiliate_link",
                    25,
                    "Known public adverse-source entity appears in loaded parent, affiliate, officer, owner, registered-agent, or shared-control fields, distinct from direct recipient.",
                    clean_text(record.get("source_url") or record.get("official_source_url") or record.get("source_name")),
                    official=True,
                )
            )
            break
    return out


def _comparison_groups(candidates: list[dict[str, Any]]) -> dict[str, list[float]]:
    groups: dict[str, list[float]] = defaultdict(list)
    for candidate in candidates:
        amount = parse_amount(candidate.get("amount_at_issue"))
        if not amount:
            continue
        key = clean_text(candidate.get("psc"))[:2] or clean_text(candidate.get("naics"))[:3] or "unknown"
        groups[key].append(amount)
    return groups


def _queue_price(candidate: dict[str, Any], groups: dict[str, list[float]]) -> list[dict[str, Any]]:
    if candidate.get("candidate_type") == "entity_profile" or not (candidate.get("piid") or candidate.get("contract_award_unique_key")):
        return []
    amount = parse_amount(candidate.get("amount_at_issue"))
    key = clean_text(candidate.get("psc"))[:2] or clean_text(candidate.get("naics"))[:3] or "unknown"
    comps = groups.get(key) or []
    if len(comps) < 5 or not amount:
        return []
    med = median(comps)
    if med and amount >= med * 5 and _vague_description(candidate):
        return [
            concern(
                "price_or_quantity_outlier",
                "amount_outlier_plus_vague_scope",
                15,
                f"Award amount ${amount:,.2f} is at least 5x the loaded median ${med:,.2f} for comparable PSC/NAICS prefix {key}, with vague scope.",
                "local comparable award universe",
                official=True,
                gap_only=True,
            )
        ]
    return []


def queue_candidate(
    candidate: dict[str, Any],
    evidence_records: list[dict[str, Any]],
    known_records: Iterable[dict[str, Any]],
    amount_groups: dict[str, list[float]],
) -> dict[str, Any] | None:
    if not (candidate.get("piid") or candidate.get("contract_award_unique_key")):
        return None
    factors: list[dict[str, Any]] = []
    factors.extend(_queue_setaside(candidate, evidence_records))
    factors.extend(_queue_state(candidate, evidence_records))
    factors.extend(_queue_pass_through(candidate))
    factors.extend(_queue_competition(candidate))
    factors.extend(_queue_capability(candidate, evidence_records))
    factors.extend(_queue_adverse_affiliate(candidate, known_records))
    factors.extend(_queue_price(candidate, amount_groups))
    if not factors:
        return None
    typologies = sorted({factor["typology"] for factor in factors})
    return {
        "candidate_id": candidate.get("candidate_id", ""),
        "typologies": typologies,
        "primary_typology": typologies[0],
        "concern_factors": factors,
    }


def build_typology_queues(
    candidates: list[dict[str, Any]],
    evidence_by_candidate: dict[str, list[dict[str, Any]]],
    known_records: Iterable[dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    groups = _comparison_groups(candidates)
    queued: dict[str, dict[str, Any]] = {}
    for candidate in candidates:
        records = evidence_by_candidate.get(candidate.get("candidate_id", ""), [])
        hit = queue_candidate(candidate, records, known_records, groups)
        if hit:
            queued[candidate.get("candidate_id", "")] = hit
    return queued
