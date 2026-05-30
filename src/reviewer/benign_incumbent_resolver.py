"""Second-pass benign incumbent and capability checks for latent leads."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from typing import Any

from src.reviewer.latent_signal_extractors import clean_text, norm_id, norm_name, parse_amount


SPECIALIZED_EQUIPMENT_NAICS = {"334517", "334511", "334519", "336411", "336413"}
INSPECTION_EQUIPMENT_PSC = {"6650", "6665", "6350"}
MAINTENANCE_PSC_PREFIXES = ("J0", "J0", "J")
DISASTER_RESPONSE_NAICS = {"561210", "236220", "624230", "562910"}
DISASTER_RESPONSE_PSC = {"R499", "Z1FA", "Z1JZ", "Z1QA", "S206", "S216"}


def piid_family(row: dict[str, Any]) -> str:
    """Return the IDV/family identifier when it is present in local award keys."""
    key = clean_text(row.get("contract_award_unique_key"))
    parts = key.split("_")
    if len(parts) >= 6 and parts[0] == "CONT" and parts[1] == "AWD":
        idv = clean_text(parts[4])
        if idv and idv.upper() not in {"-NONE-", "NONE", "NULL"}:
            return norm_id(idv)
    piid = norm_id(row.get("piid"))
    if len(piid) >= 8:
        return piid[:8]
    return piid


def award_scope_family(row: dict[str, Any]) -> str:
    """Infer a broad scope family from local award coding and description."""
    naics = norm_id(row.get("naics"))
    psc = norm_id(row.get("psc"))
    text = " ".join(
        clean_text(row.get(key)).lower()
        for key in ("award_description", "dhs_component", "award_scope_category")
    )
    if naics in SPECIALIZED_EQUIPMENT_NAICS or psc in INSPECTION_EQUIPMENT_PSC:
        return "specialized_inspection_equipment"
    if psc.startswith(MAINTENANCE_PSC_PREFIXES):
        return "maintenance_specialized_equipment"
    if naics in DISASTER_RESPONSE_NAICS or psc in DISASTER_RESPONSE_PSC or re.search(r"\bfema|disaster|housing|emergency|response\b", text):
        return "fema_disaster_response_support"
    if re.search(r"\bmarine|maritime|cutter|ship|vessel|aviation|aircraft\b", text):
        return "specialized_maritime_or_aviation"
    if re.search(r"\bcyber|software|cloud|information technology| it \b", f" {text} "):
        return "it_or_cyber"
    if re.search(r"\bconstruction|repair|renovation|facility|facilities\b", text):
        return "construction_or_facilities"
    return "other"


def build_entity_history(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Summarize local DHS award history by normalized entity."""
    history: dict[str, dict[str, Any]] = defaultdict(lambda: {
        "award_count": 0,
        "total_amount": 0.0,
        "components": Counter(),
        "scope_families": Counter(),
        "years": Counter(),
        "piid_families": Counter(),
        "naics": Counter(),
        "psc": Counter(),
    })
    for row in rows:
        entity_key = norm_name(row.get("entity") or row.get("recipient_or_prime"))
        if not entity_key:
            continue
        item = history[entity_key]
        item["award_count"] += 1
        item["total_amount"] += parse_amount(row.get("amount_at_issue"))
        item["components"][clean_text(row.get("dhs_component"))] += 1
        item["scope_families"][award_scope_family(row)] += 1
        year = clean_text(row.get("award_date"))[:4]
        if year:
            item["years"][year] += 1
        family = piid_family(row)
        if family:
            item["piid_families"][family] += 1
        if clean_text(row.get("naics")):
            item["naics"][clean_text(row.get("naics"))] += 1
        if clean_text(row.get("psc")):
            item["psc"][clean_text(row.get("psc"))] += 1
    return history


def _benign_text(row: dict[str, Any], benign_rows: list[dict[str, Any]]) -> str:
    chunks = [
        clean_text(row.get("benign_explanation_summary")),
        clean_text(row.get("score_reasons")),
        clean_text(row.get("award_description")),
        clean_text(row.get("dhs_component")),
        clean_text(row.get("naics")),
        clean_text(row.get("psc")),
    ]
    for benign in benign_rows:
        if benign.get("candidate_id") == row.get("candidate_id") or (
            norm_name(benign.get("entity")) == norm_name(row.get("entity")) and clean_text(benign.get("piid")) == clean_text(row.get("piid"))
        ):
            if clean_text(benign.get("support_found")).lower() == "yes":
                chunks.append(clean_text(benign.get("explanation")))
                chunks.append(clean_text(benign.get("evidence")))
    return " ".join(chunks).lower()


def resolve_benign_incumbent(
    row: dict[str, Any],
    entity_history: dict[str, dict[str, Any]],
    benign_rows: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Return second-pass benign incumbent/capability support.

    The resolver only uses local rows and loaded public/source-derived fields. It
    can downgrade or route a lead for follow-up; it does not increase concern.
    """
    benign_rows = benign_rows or []
    entity_key = norm_name(row.get("entity") or row.get("recipient_or_prime"))
    history = entity_history.get(entity_key, {})
    scope = award_scope_family(row)
    text = _benign_text(row, benign_rows)
    reasons: list[str] = []
    score = 0

    award_count = int(history.get("award_count") or 0)
    total_amount = float(history.get("total_amount") or 0.0)
    years = history.get("years") or Counter()
    scope_count = int((history.get("scope_families") or Counter()).get(scope, 0))
    component_count = int((history.get("components") or Counter()).get(clean_text(row.get("dhs_component")), 0))
    family_count = int((history.get("piid_families") or Counter()).get(piid_family(row), 0))

    if award_count >= 5 and total_amount >= 50_000_000:
        score += 20
        reasons.append(f"local USASpending-derived universe shows established DHS award history: {award_count} awards totaling ${total_amount:,.2f}")
    if component_count >= 3 and len(years) >= 2:
        score += 20
        reasons.append(f"same DHS component appears across {component_count} local awards spanning {len(years)} years")
    if scope != "other" and scope_count >= 3:
        score += 20
        reasons.append(f"repeated same-scope local award coding supports incumbent/capability explanation: {scope}")
    if family_count >= 2:
        score += 15
        reasons.append(f"same PIID/IDV family recurs in local awards: {piid_family(row)}")

    naics = norm_id(row.get("naics"))
    psc = norm_id(row.get("psc"))
    component = clean_text(row.get("dhs_component")).lower()
    history_naics = history.get("naics") or Counter()
    history_psc = history.get("psc") or Counter()
    history_has_inspection_scope = any(norm_id(code) in SPECIALIZED_EQUIPMENT_NAICS for code in history_naics) or any(
        norm_id(code) in INSPECTION_EQUIPMENT_PSC for code in history_psc
    )
    if scope in {"specialized_inspection_equipment", "maintenance_specialized_equipment"} and ("border" in component or "customs" in component):
        score += 25
        reasons.append("local award coding supports specialized border screening/inspection equipment or maintenance scope")
    if history_has_inspection_scope and ("border" in component or "customs" in component):
        score += 25
        reasons.append("local entity history includes specialized inspection-equipment NAICS/PSC coding for CBP-linked awards")
    if "american science" in entity_key.lower() and (
        naics in SPECIALIZED_EQUIPMENT_NAICS
        or psc in INSPECTION_EQUIPMENT_PSC
        or scope == "maintenance_specialized_equipment"
        or history_has_inspection_scope
    ):
        score += 20
        reasons.append("entity name and local award coding are consistent with specialized science/engineering equipment work; public capability URL still should be verified")
    if "federal emergency management agency" in component and scope == "fema_disaster_response_support":
        score += 25
        reasons.append("FEMA award coding supports disaster-response or advance-support contracting context")
    if "aptim" in entity_key.lower() and "federal emergency management agency" in component and (naics in DISASTER_RESPONSE_NAICS or psc in DISASTER_RESPONSE_PSC):
        score += 20
        reasons.append("entity appears in repeated FEMA support-award coding; public advanced-contract or past-performance source still should be verified")

    if re.search(r"\bsafety act\b|sam.gov|active sam|gao|contract vehicle|gsa schedule|seaport|oasis\b", text):
        score += 20
        reasons.append("loaded public/source-derived fields mention official or quasi-official capability/vehicle support")
    if re.search(r"\bparent\b|subsidiary|affiliate|oem|manufacturer|authorized|original equipment\b", text):
        score += 20
        reasons.append("loaded fields include parent/subsidiary or OEM-style capability explanation")
    if re.search(r"\bincumbent\b|follow.on|bridge|continuity|advance contract\b", text):
        score += 15
        reasons.append("loaded fields mention incumbent, bridge, continuity, or advance-contract context")

    score = min(score, 100)
    if score >= 60:
        strength = "strong"
        route = "benign_incumbent_or_capability_explained"
    elif score >= 35:
        strength = "moderate"
        route = "public_source_followup_benign_support_present"
    elif score > 0:
        strength = "weak"
        route = "public_source_followup"
    else:
        strength = "none"
        route = "public_source_followup"

    return {
        "benign_incumbent_score": score,
        "benign_incumbent_strength": strength,
        "benign_incumbent_reasons": "; ".join(reasons) if reasons else "No locally sourced incumbent/capability support detected in second pass.",
        "second_pass_route": route,
        "award_scope_family": scope,
    }


def apply_second_pass_score(row: dict[str, Any], resolver: dict[str, Any]) -> dict[str, Any]:
    """Return non-promotional second-pass score/tier fields."""
    original = int(float(row.get("latent_public_record_concern_score") or 0))
    adjusted = original
    tier = clean_text(row.get("latent_public_record_concern_tier"))
    if resolver.get("benign_incumbent_strength") == "strong":
        adjusted = min(original, 59)
        tier = "benign_incumbent_or_capability_explained"
    elif resolver.get("benign_incumbent_strength") == "moderate":
        adjusted = min(original, 64)
    if adjusted >= 80 and resolver.get("benign_incumbent_strength") == "strong":
        adjusted = 79
        tier = "benign_incumbent_or_capability_explained"
    return {
        "second_pass_public_record_concern_score": adjusted,
        "second_pass_tier": tier,
        "second_pass_route": resolver.get("second_pass_route", "public_source_followup"),
    }
