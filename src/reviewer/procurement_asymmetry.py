"""Procurement asymmetry features for freshness overlays."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

from src.reviewer.latent_signal_extractors import clean_text, first, parse_amount


PROCUREMENT_ASYMMETRY_FIELDS = [
    "candidate_id",
    "entity",
    "PIID",
    "extent_competed",
    "solicitation_procedures",
    "number_of_offers_received",
    "type_of_set_aside",
    "other_than_full_and_open_competition_flag",
    "sole_source_flag",
    "one_offer_flag",
    "no_bid_or_limited_competition_flag",
    "urgency_or_unusual_compelling_flag",
    "bridge_or_follow_on_flag",
    "letter_contract_flag",
    "ratification_flag",
    "modification_growth_ratio",
    "original_obligation",
    "current_total_obligation",
    "ceiling_growth_ratio",
    "large_modification_growth_after_sole_source_or_letter_contract",
]

SOLE_SOURCE_TERMS = ("sole source", "only one source", "one source", "not competed", "not available for competition")
LIMITED_TERMS = ("limited competition", "not competed", "not available for competition", "follow on", "authorized by statute")
URGENCY_TERMS = ("urgency", "urgent", "unusual and compelling", "emergency")
BRIDGE_TERMS = ("bridge", "follow-on", "follow on", "extension")
LETTER_TERMS = ("letter contract", "undefinitized", "undefinitized contract action")


def _flag_text(row: dict[str, Any]) -> str:
    return " ".join(
        clean_text(first(row, key) or row.get(key)).lower()
        for key in (
            "extent_competed",
            "extent_competed_first_non_empty",
            "solicitation_procedures",
            "solicitation_procedures_first_non_empty",
            "award_description",
            "prime_award_base_transaction_description",
            "score_reasons",
            "concern_factors_json",
            "flags_fired",
        )
    )


def _yn(value: bool) -> str:
    return "yes" if value else "no"


def _ratio(num: float, den: float) -> str:
    if not num or not den:
        return ""
    return f"{num / max(den, 1):.2f}"


def build_procurement_asymmetry_features(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for candidate in candidates:
        text = _flag_text(candidate)
        offers = first(candidate, "number_of_offers", "number_of_offers_received")
        one_offer = offers == "1" or "one offer" in text
        sole = any(term in text for term in SOLE_SOURCE_TERMS) or clean_text(candidate.get("extent_competed")).upper() == "NOT COMPETED"
        limited = any(term in text for term in LIMITED_TERMS)
        urgent = any(term in text for term in URGENCY_TERMS)
        bridge = any(term in text for term in BRIDGE_TERMS)
        letter = any(term in text for term in LETTER_TERMS)
        ratification = "ratification" in text
        current = parse_amount(first(candidate, "current_total_obligation", "current_total_value_of_award", "amount_at_issue"))
        original = parse_amount(first(candidate, "original_obligation", "base_exercised_options_val", "base_and_all_options_value"))
        ceiling = parse_amount(first(candidate, "potential_total_value_of_award", "same_award_prime_total"))
        mod_ratio = current / max(original, 1) if current and original else 0.0
        ceiling_ratio = ceiling / max(original, 1) if ceiling and original else 0.0
        large_mod = mod_ratio >= 2 or ceiling_ratio >= 2 or "large_modification_growth" in text
        rows.append(
            {
                "candidate_id": candidate.get("candidate_id", ""),
                "entity": candidate.get("entity", ""),
                "PIID": candidate.get("piid", ""),
                "extent_competed": first(candidate, "extent_competed", "extent_competed_first_non_empty"),
                "solicitation_procedures": first(candidate, "solicitation_procedures", "solicitation_procedures_first_non_empty"),
                "number_of_offers_received": offers,
                "type_of_set_aside": first(candidate, "set_aside", "type_of_set_aside", "type_of_set_aside_first_non_empty"),
                "other_than_full_and_open_competition_flag": _yn(sole or limited),
                "sole_source_flag": _yn(sole),
                "one_offer_flag": _yn(one_offer),
                "no_bid_or_limited_competition_flag": _yn(sole or limited or one_offer),
                "urgency_or_unusual_compelling_flag": _yn(urgent),
                "bridge_or_follow_on_flag": _yn(bridge),
                "letter_contract_flag": _yn(letter),
                "ratification_flag": _yn(ratification),
                "modification_growth_ratio": f"{mod_ratio:.2f}" if mod_ratio else "",
                "original_obligation": f"{original:.2f}" if original else "",
                "current_total_obligation": f"{current:.2f}" if current else "",
                "ceiling_growth_ratio": f"{ceiling_ratio:.2f}" if ceiling_ratio else "",
                "large_modification_growth_after_sole_source_or_letter_contract": _yn(large_mod and (sole or letter)),
            }
        )
    return rows


def write_procurement_asymmetry_features(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=PROCUREMENT_ASYMMETRY_FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
