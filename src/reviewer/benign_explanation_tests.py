"""Benign explanation tests for latent DHS public-evidence leads."""

from __future__ import annotations

import re
from typing import Any

from src.reviewer.latent_signal_extractors import clean_text, parse_bool


BENIGN_EXPLANATIONS = [
    "8(a)",
    "Tribal 8(a)",
    "ANC",
    "NHO",
    "SDVOSB",
    "HUBZone",
    "WOSB",
    "AbilityOne",
    "utility/regulated-provider",
    "emergency/disaster context",
    "incumbent/bridge",
    "specialized maritime/aviation/medical/IT contractor",
    "parent/subsidiary capability",
    "JV/mentor-protege relationship",
]


def _evidence_text(candidate: dict[str, Any], evidence_records: list[dict[str, Any]]) -> str:
    chunks: list[str] = []
    raw = candidate.get("_raw") or {}
    for value in (
        candidate.get("set_aside"),
        candidate.get("award_description"),
        candidate.get("naics"),
        candidate.get("psc"),
        raw.get("flags_fired"),
        raw.get("flag_groups_hit"),
        raw.get("why_flagged_plain_english"),
        raw.get("false_positive_risk"),
        raw.get("innocent_explanations_to_test"),
        raw.get("benign_explanations_to_test"),
        raw.get("sba_dsbs_status"),
        raw.get("sam_entity_status"),
        raw.get("claimed_client_partner_check"),
        raw.get("usaspending_full_history"),
        raw.get("fpds_crosscheck"),
    ):
        chunks.append(clean_text(value))
    for rec in evidence_records:
        chunks.append(clean_text(rec.get("bottom_line")))
        chunks.append(clean_text(rec.get("recommended_tier")))
        for item in rec.get("evidence_items") or []:
            if not isinstance(item, dict):
                continue
            if item.get("supports_benign_explanation"):
                chunks.append(clean_text(item.get("finding")))
                chunks.append(clean_text(item.get("source_title")))
    return " ".join(chunks).lower()


def test_benign_explanations(candidate: dict[str, Any], evidence_records: list[dict[str, Any]]) -> dict[str, Any]:
    """Return explicit benign-explanation support tests for a candidate."""
    text = _evidence_text(candidate, evidence_records)
    raw = candidate.get("_raw") or {}
    support: dict[str, tuple[bool, str]] = {}

    support["8(a)"] = (bool(re.search(r"\b8\s*\(?a\)?\b", text)), "8(a) or SBA 8(a) terms appear in set-aside, SAM, FPDS, or public evidence.")
    support["Tribal 8(a)"] = (bool(re.search(r"\btribal|tribally|indian tribe|native\b", text)) and support["8(a)"][0], "Tribal/native and 8(a) terms appear together in loaded evidence.")
    support["ANC"] = (bool(re.search(r"\banc\b|alaska native", text)), "ANC or Alaska Native terms appear in loaded evidence.")
    support["NHO"] = (bool(re.search(r"\bnho\b|native hawaiian", text)), "NHO or Native Hawaiian terms appear in loaded evidence.")
    support["SDVOSB"] = (bool(re.search(r"\bsdvosb\b|service.disabled veteran", text)), "SDVOSB terms appear in loaded evidence.")
    support["HUBZone"] = (bool(re.search(r"\bhubzone\b", text)), "HUBZone terms appear in loaded evidence.")
    support["WOSB"] = (bool(re.search(r"\bwosb\b|woman.owned|women.owned", text)), "WOSB or woman-owned terms appear in loaded evidence.")
    support["AbilityOne"] = (bool(re.search(r"\babilityone\b|jwod", text)), "AbilityOne/JWOD terms appear in loaded evidence.")
    support["utility/regulated-provider"] = (bool(re.search(r"\butility\b|regulated provider|tariff|electric|water|gas service", text)), "Utility or regulated-provider context appears in loaded evidence.")
    support["emergency/disaster context"] = (bool(re.search(r"\bemergency\b|disaster|hurricane|response|relief", text)), "Emergency, disaster, or response context appears in award or public evidence.")
    support["incumbent/bridge"] = (bool(re.search(r"\bincumbent\b|bridge contract|follow.on|continuity", text)), "Incumbent, bridge, follow-on, or continuity terms appear in loaded evidence.")
    support["specialized maritime/aviation/medical/IT contractor"] = (bool(re.search(r"\bmaritime|marine|aviation|aircraft|medical|health|software|cyber|information technology|polar security cutter|cutter\b", text)), "Specialized domain capability appears in award scope or public evidence.")
    support["parent/subsidiary capability"] = (bool(re.search(r"\bparent\b|subsidiary|affiliate|family of companies|federal group", text)), "Parent, subsidiary, affiliate, or family-of-companies support appears in loaded evidence.")
    support["JV/mentor-protege relationship"] = (bool(re.search(r"\bjv\b|joint venture|mentor.?protege|mentor.?prot", text)) or parse_bool(raw.get("legal_structure_innocent_explanation_flag")), "JV, joint venture, mentor-protege, or legal-structure benign pathway appears in loaded evidence.")

    rows: list[dict[str, Any]] = []
    supported_labels: list[str] = []
    for label in BENIGN_EXPLANATIONS:
        found, evidence = support[label]
        if found:
            supported_labels.append(label)
        rows.append(
            {
                "candidate_id": candidate.get("candidate_id", ""),
                "entity": candidate.get("recipient_or_prime", ""),
                "piid": candidate.get("piid", ""),
                "explanation": label,
                "support_found": "yes" if found else "no",
                "unresolved": "no" if found else "yes",
                "evidence": evidence if found else "No loaded public support found for this benign explanation.",
            }
        )

    strong_labels = {"8(a)", "Tribal 8(a)", "ANC", "NHO", "AbilityOne", "JV/mentor-protege relationship", "parent/subsidiary capability"}
    moderate_labels = {"SDVOSB", "HUBZone", "WOSB", "utility/regulated-provider", "incumbent/bridge", "specialized maritime/aviation/medical/IT contractor", "emergency/disaster context"}
    if any(label in supported_labels for label in strong_labels):
        strength = "strong"
    elif any(label in supported_labels for label in moderate_labels):
        strength = "moderate"
    elif supported_labels:
        strength = "weak"
    else:
        strength = "none"

    return {
        "candidate_id": candidate.get("candidate_id", ""),
        "benign_explanation_supported": bool(supported_labels),
        "benign_explanation_strength": strength,
        "supported_explanations": supported_labels,
        "benign_explanation_summary": "; ".join(supported_labels) if supported_labels else "No strong benign explanation found in loaded public evidence.",
        "rows": rows,
    }
