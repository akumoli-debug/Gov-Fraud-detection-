"""DHS linkage detection for reviewer candidates."""

from __future__ import annotations

import re
from typing import Any

from .models import ReviewCandidate


AGENCY_FIELD_ALIASES: dict[str, list[str]] = {
    "agency_name": [
        "agency_name",
        "agencies",
        "awarding_agency",
        "awarding_agency_name",
        "prime_award_awarding_agency_name",
        "detail_prime_award_awarding_agency_name",
    ],
    "subagency_name": [
        "subagency_name",
        "awarding_sub_agency",
        "awarding_sub_agency_name",
        "awarding_subagency_name",
        "prime_award_awarding_sub_agency_name",
        "detail_prime_award_awarding_sub_agency_name",
    ],
    "awarding_office": [
        "awarding_office",
        "awarding_office_name",
        "prime_award_awarding_office_name",
        "detail_prime_award_awarding_office_name",
    ],
    "funding_agency": [
        "funding_agency",
        "funding_agency_name",
        "prime_award_funding_agency_name",
        "detail_prime_award_funding_agency_name",
    ],
    "funding_subagency": [
        "funding_subagency",
        "funding_sub_agency",
        "funding_sub_agency_name",
        "funding_subagency_name",
        "prime_award_funding_sub_agency_name",
        "detail_prime_award_funding_sub_agency_name",
    ],
    "parent_award_agency": [
        "parent_award_agency",
        "parent_award_awarding_agency",
        "parent_award_awarding_agency_name",
        "prime_award_parent_awarding_agency_name",
        "detail_prime_award_parent_awarding_agency_name",
    ],
}

DHS_COMPONENT_PATTERNS: list[tuple[str, list[str]]] = [
    ("DHS", ["Department of Homeland Security", "DHS"]),
    ("FEMA", ["Federal Emergency Management Agency", "FEMA"]),
    ("U.S. Coast Guard", ["U.S. Coast Guard", "US Coast Guard", "Coast Guard", "USCG"]),
    ("CBP", ["Customs and Border Protection", "CBP"]),
    ("ICE", ["Immigration and Customs Enforcement", "ICE"]),
    ("TSA", ["Transportation Security Administration", "TSA"]),
    ("CISA", ["Cybersecurity and Infrastructure Security Agency", "CISA"]),
    ("Secret Service", ["Secret Service", "USSS"]),
    ("FLETC", ["Federal Law Enforcement Training Centers", "FLETC"]),
    ("Science and Technology Directorate", ["Science and Technology Directorate", "S&T Directorate"]),
    ("CWMD", ["Countering Weapons of Mass Destruction Office", "CWMD"]),
]


def _clean(value: Any) -> str:
    return str(value or "").strip()


def _first_value(rows: list[dict[str, Any]], aliases: list[str]) -> str:
    alias_lut = {alias.lower(): alias for alias in aliases}
    for row in rows:
        lower_map = {str(key).lower(): key for key in row}
        for alias_lower in alias_lut:
            actual = lower_map.get(alias_lower)
            value = _clean(row.get(actual)) if actual is not None else ""
            if value and value.lower() not in {"nan", "none", "null"}:
                return value
    return ""


def _evidence_text(record: dict[str, Any]) -> str:
    return " ".join(
        _clean(record.get(field))
        for field in [
            "agency_name",
            "agencies",
            "awarding_agency",
            "awarding_agency_name",
            "subagency_name",
            "awarding_sub_agency",
            "awarding_sub_agency_name",
            "awarding_office",
            "awarding_office_name",
            "funding_agency",
            "funding_subagency",
            "title",
            "snippet",
            "note",
            "notes",
            "raw_reference",
        ]
    )


def _source_rows(rc: ReviewCandidate, supplemental_rows: dict[str, dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    rows = [rc.raw or {}]
    for label in ("master", "worklist"):
        row = (supplemental_rows or {}).get(label, {})
        if row:
            rows.append(row)
    rows.extend(rc.evidence_records or [])
    return rows


def _contains_alias(text: str, alias: str) -> bool:
    if not text or not alias:
        return False
    if len(alias) <= 5 and alias.isupper():
        return re.search(rf"(?<![A-Z0-9]){re.escape(alias)}(?![A-Z0-9])", text.upper()) is not None
    return alias.lower() in text.lower()


def infer_dhs_component(text: str) -> tuple[str, str]:
    for component, aliases in DHS_COMPONENT_PATTERNS:
        for alias in aliases:
            if _contains_alias(text, alias):
                return component, alias
    return "", ""


def apply_dhs_linkage(
    rc: ReviewCandidate,
    supplemental_rows: dict[str, dict[str, Any]] | None = None,
) -> ReviewCandidate:
    """Populate agency fields and DHS linkage flags in place."""
    rows = _source_rows(rc, supplemental_rows)
    for attr, aliases in AGENCY_FIELD_ALIASES.items():
        if not getattr(rc, attr, ""):
            setattr(rc, attr, _first_value(rows, aliases))

    structured_parts = [
        rc.agency_name,
        rc.subagency_name,
        rc.awarding_office,
        rc.funding_agency,
        rc.funding_subagency,
        rc.parent_award_agency,
        rc.dhs_component,
        _first_value(rows, ["dhs_contract", "dhs_component", "agencies"]),
    ]
    evidence_parts = [_evidence_text(record) for record in rc.evidence_records or []]
    combined = " ".join(part for part in [*structured_parts, *evidence_parts] if part)
    component, matched_alias = infer_dhs_component(combined)
    dhs_contract_flag = _first_value(rows, ["dhs_contract"]).lower() in {"true", "1", "yes", "y"}
    loaded_component = _first_value(rows, ["dhs_component"])
    if component or dhs_contract_flag or loaded_component:
        rc.is_dhs_linked = True
        rc.dhs_component = rc.dhs_component or loaded_component or component or "DHS"
        if not rc.dhs_link_reason:
            if matched_alias:
                rc.dhs_link_reason = f"DHS linkage detected from public/source field containing '{matched_alias}'."
            elif loaded_component:
                rc.dhs_link_reason = "DHS linkage detected from loaded dhs_component field."
            else:
                rc.dhs_link_reason = "DHS linkage detected from loaded dhs_contract flag."
    elif not rc.is_dhs_linked:
        rc.is_dhs_linked = False
        rc.dhs_component = rc.dhs_component or ""
        rc.dhs_link_reason = rc.dhs_link_reason or "No DHS agency or component term was found in available source fields."
    return rc
