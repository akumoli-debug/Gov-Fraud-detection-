"""Entity-to-award resolution for DHS adverse-evidence review.

The resolver is intentionally conservative. Exact PIID, UEI, and CAGE matches
can support high-confidence linkage. Name-only and fuzzy matches are retained
for review but flagged as needing manual confirmation.
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import Any, Iterable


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
    "pa",
    "pc",
    "jv",
}


def clean_text(value: Any) -> str:
    return str(value or "").strip()


def normalize_name(name: str) -> str:
    text = clean_text(name).lower()
    text = text.replace("&", " and ")
    text = re.sub(r"[^a-z0-9]+", " ", text)
    parts = [p for p in text.split() if p not in LEGAL_SUFFIXES]
    return " ".join(parts)


def normalize_id(value: Any) -> str:
    return re.sub(r"[^A-Z0-9]", "", clean_text(value).upper())


def extract_piids(text: str) -> list[str]:
    """Return likely DHS PIID-like identifiers from free text."""
    candidates = re.findall(r"\b(?:70|HS)[A-Z0-9]{7,24}\b", clean_text(text).upper())
    return sorted(set(candidates))


def build_award_indexes(awards: Iterable[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    indexes: dict[str, dict[str, Any]] = {
        "piid": {},
        "award_key": {},
        "uei": {},
        "cage": {},
        "name": {},
        "awards": {},
    }
    awards_list: list[dict[str, Any]] = []
    for award in awards:
        awards_list.append(award)
        piid = normalize_id(award.get("piid"))
        if piid:
            indexes["piid"][piid] = award
        key = clean_text(award.get("contract_award_unique_key"))
        if key:
            indexes["award_key"][key] = award
        uei = normalize_id(award.get("recipient_uei"))
        if uei:
            indexes["uei"][uei] = award
        cage = normalize_id(award.get("recipient_cage"))
        if cage:
            indexes["cage"][cage] = award
        name = normalize_name(clean_text(award.get("recipient_name")))
        if name:
            indexes["name"].setdefault(name, award)
    indexes["awards"]["__all__"] = awards_list
    return indexes


def _hit_values(hit: dict[str, Any], *keys: str) -> list[str]:
    values: list[str] = []
    for key in keys:
        raw = hit.get(key)
        if isinstance(raw, list):
            values.extend(clean_text(v) for v in raw if clean_text(v))
        elif clean_text(raw):
            values.append(clean_text(raw))
    return values


def resolve_adverse_hit(
    hit: dict[str, Any],
    award_indexes: dict[str, dict[str, Any]],
) -> dict[str, Any] | None:
    """Resolve one adverse-source hit to one DHS award, if possible."""
    piid_values = _hit_values(hit, "piid", "award_id", "contract_number")
    piid_values.extend(extract_piids(" ".join(_hit_values(hit, "summary", "title", "source_text"))))
    for piid in piid_values:
        award = award_indexes["piid"].get(normalize_id(piid))
        if award:
            return {
                "award": award,
                "match_type": "exact_piid",
                "linkage_confidence": 0.99,
                "manual_review_required": False,
                "match_basis": f"Exact PIID match: {award.get('piid', '')}",
            }

    for uei in _hit_values(hit, "uei", "recipient_uei"):
        award = award_indexes["uei"].get(normalize_id(uei))
        if award:
            return {
                "award": award,
                "match_type": "exact_uei",
                "linkage_confidence": 0.95,
                "manual_review_required": False,
                "match_basis": f"Exact UEI match: {award.get('recipient_uei', '')}",
            }

    for cage in _hit_values(hit, "cage", "recipient_cage"):
        award = award_indexes["cage"].get(normalize_id(cage))
        if award:
            return {
                "award": award,
                "match_type": "exact_cage",
                "linkage_confidence": 0.92,
                "manual_review_required": False,
                "match_basis": f"Exact CAGE match: {award.get('recipient_cage', '')}",
            }

    names = _hit_values(hit, "entity_name", "recipient_name")
    names.extend(_hit_values(hit, "aliases"))
    component_hint = normalize_name(clean_text(hit.get("dhs_component") or hit.get("dhs_component_hint")))
    description_terms = [normalize_name(v) for v in _hit_values(hit, "contract_name", "award_description_keywords")]
    for name in names:
        normalized = normalize_name(name)
        award = award_indexes["name"].get(normalized)
        if award:
            strong_hint = _hint_matches_award(award, component_hint, description_terms)
            return {
                "award": award,
                "match_type": "exact_legal_name_with_component_hint" if strong_hint else "exact_legal_name",
                "linkage_confidence": 0.86 if strong_hint else 0.74,
                "manual_review_required": not strong_hint,
                "match_basis": f"Exact normalized name match: {name}",
                "strong_award_linkage": strong_hint,
            }

    for name in names:
        normalized = normalize_name(name)
        if not normalized or len(normalized) < 4:
            continue
        for award_name, award in award_indexes["name"].items():
            contains = normalized in award_name or award_name in normalized
            if contains and _hint_matches_award(award, component_hint, description_terms):
                return {
                    "award": award,
                    "match_type": "high_confidence_alias_component_description",
                    "linkage_confidence": 0.84,
                    "manual_review_required": False,
                    "match_basis": f"Alias/name contained in local award recipient with component or description hint: {name}",
                    "strong_award_linkage": True,
                }

    best_award: dict[str, Any] | None = None
    best_ratio = 0.0
    for name in names:
        normalized = normalize_name(name)
        if not normalized:
            continue
        for award_name, award in award_indexes["name"].items():
            ratio = SequenceMatcher(None, normalized, award_name).ratio()
            if ratio > best_ratio:
                best_ratio = ratio
                best_award = award
    if best_award and best_ratio >= 0.92:
        strong_hint = _hint_matches_award(best_award, component_hint, description_terms)
        return {
            "award": best_award,
            "match_type": "strong_normalized_name_with_component_hint" if strong_hint else "strong_normalized_name",
            "linkage_confidence": round(best_ratio * (0.9 if strong_hint else 0.7), 3),
            "manual_review_required": not strong_hint,
            "match_basis": f"Strong normalized name similarity: {best_ratio:.2f}",
            "strong_award_linkage": strong_hint,
        }

    return None


def _hint_matches_award(award: dict[str, Any], component_hint: str, description_terms: list[str]) -> bool:
    component = normalize_name(clean_text(award.get("dhs_component")))
    description = normalize_name(
        " ".join(
            [
                clean_text(award.get("award_description")),
                clean_text(award.get("naics")),
                clean_text(award.get("psc")),
            ]
        )
    )
    component_match = bool(component_hint and (component_hint in component or component in component_hint))
    if not component_match and component_hint and component:
        hint_tokens = set(component_hint.split())
        component_tokens = set(component.split())
        dhs_tokens = {"dhs", "homeland", "security", "fema", "cbp", "uscg", "coast", "guard", "uscis", "ice", "tsa", "cisa"}
        component_match = bool(hint_tokens & dhs_tokens and component_tokens & {"department", "homeland", "security", "federal", "emergency", "coast", "guard", "citizenship", "immigration", "customs", "border"})
    term_match = False
    for term in description_terms:
        if not term:
            continue
        words = [w for w in term.split() if len(w) > 3]
        if words and any(w in description for w in words):
            term_match = True
            break
    return component_match or term_match
