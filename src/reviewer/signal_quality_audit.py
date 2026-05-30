"""Classify signals by product value and elevation support."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

from src.reviewer.latent_signal_extractors import clean_text


SIGNAL_QUALITY_FIELDS = [
    "candidate_id",
    "entity",
    "PIID",
    "signal",
    "signal_class",
    "can_independently_support_elevation",
    "source",
    "notes",
]

SIGNAL_CLASSES = {
    "direct_public_contradiction",
    "official_process_irregularity",
    "regulated_capability_gap",
    "vendor_freshness_asymmetry",
    "procurement_metadata_anomaly",
    "generic_absence",
    "benign_explanation",
}

ELEVATION_SUPPORT = {"yes", "only_with_other_factors", "no"}


def classify_signal(signal: Any, source: Any = "") -> tuple[str, str]:
    text = f"{clean_text(signal)} {clean_text(source)}".lower()
    if any(term in text for term in ("benign", "oem", "incumbent explanation", "public capability match", "past-performance match")):
        return "benign_explanation", "no"
    if "state registration inactive" in text or "revoked during" in text or "dissolved during" in text:
        return "direct_public_contradiction", "yes"
    if ("j&a" in text or "justification" in text) and any(term in text for term in ("shows none", "no prior", "contradict", "conflict")):
        return "direct_public_contradiction", "yes"
    if any(term in text for term in ("hard official-document contradiction", "public-record contradiction", "official-document contradiction")):
        return "direct_public_contradiction", "yes"
    if any(term in text for term in ("license not found", "registry missing", "required registry", "regulated capability")):
        return "regulated_capability_gap", "yes"
    if any(term in text for term in ("signature", "approval", "ratification", "definitization", "letter-contract")):
        return "official_process_irregularity", "only_with_other_factors"
    if any(term in text for term in ("sole-source", "sole source", "no-bid", "one-offer", "limited competition", "not competed")):
        return "official_process_irregularity", "only_with_other_factors"
    if any(term in text for term in ("first federal", "first-ever", "first dhs", "formed under", "sam registration under", "award leap")):
        return "vendor_freshness_asymmetry", "only_with_other_factors"
    if any(term in text for term in ("price outlier", "quantity outlier", "modification growth", "large modification", "metadata anomaly")):
        return "procurement_metadata_anomaly", "only_with_other_factors"
    if any(term in text for term in ("no website", "web absence", "thin footprint", "linkedin headcount", "missing website")):
        return "generic_absence", "no"
    return "procurement_metadata_anomaly", "only_with_other_factors"


def audit_row(candidate: dict[str, Any], signal: str, source: str = "", notes: str = "") -> dict[str, str]:
    signal_class, support = classify_signal(signal, source)
    return {
        "candidate_id": clean_text(candidate.get("candidate_id")),
        "entity": clean_text(candidate.get("entity") or candidate.get("recipient_or_prime") or candidate.get("subawardee")),
        "PIID": clean_text(candidate.get("piid") or candidate.get("PIID")),
        "signal": clean_text(signal),
        "signal_class": signal_class,
        "can_independently_support_elevation": support,
        "source": clean_text(source),
        "notes": clean_text(notes),
    }


def build_signal_quality_audit(
    candidates: list[dict[str, Any]],
    scored_rows: list[dict[str, Any]] | None = None,
    contradictions: list[dict[str, Any]] | None = None,
    capability_rows: list[dict[str, Any]] | None = None,
    entity_diff_rows: list[dict[str, Any]] | None = None,
    asymmetry_rows: list[dict[str, Any]] | None = None,
    history_rows: list[dict[str, Any]] | None = None,
) -> list[dict[str, str]]:
    candidates_by_id = {clean_text(row.get("candidate_id")): row for row in candidates}
    rows: list[dict[str, str]] = []

    for scored in scored_rows or []:
        candidate = candidates_by_id.get(clean_text(scored.get("candidate_id")), scored)
        for signal in _split(scored.get("score_reasons")):
            rows.append(audit_row(candidate, signal, "core scoring overlay"))

    for row in contradictions or []:
        candidate = candidates_by_id.get(clean_text(row.get("candidate_id")), row)
        rows.append(audit_row(candidate, f"official-document contradiction: {row.get('contradiction_type')}", row.get("source_1", ""), row.get("recommended_followup", "")))

    for row in capability_rows or []:
        if row.get("contradiction_flag") == "yes":
            candidate = candidates_by_id.get(clean_text(row.get("candidate_id")), row)
            rows.append(audit_row(candidate, f"regulated capability registry gap: {row.get('markers_not_found')}", row.get("sources", "")))
        elif row.get("benign_capability_flag") == "yes":
            candidate = candidates_by_id.get(clean_text(row.get("candidate_id")), row)
            rows.append(audit_row(candidate, f"benign public capability match: {row.get('markers_found')}", row.get("sources", "")))

    for row in entity_diff_rows or []:
        candidate = candidates_by_id.get(clean_text(row.get("candidate_id")), row)
        for key in ("SAM_type_vs_state_type_mismatch", "inactive_or_revoked_during_award", "legal_name_or_DBA_mismatch"):
            if row.get(key) == "yes":
                rows.append(audit_row(candidate, key, row.get("sources", "")))

    for row in asymmetry_rows or []:
        candidate = candidates_by_id.get(clean_text(row.get("candidate_id")), row)
        if row.get("no_bid_or_limited_competition_flag") == "yes":
            rows.append(audit_row(candidate, "sole-source/no-bid/limited competition metadata", "USAspending/FPDS procurement metadata"))

    for row in history_rows or []:
        candidate = candidates_by_id.get(clean_text(row.get("candidate_id")), row)
        if row.get("is_first_federal_award") == "yes":
            rows.append(audit_row(candidate, "first federal contract over $10M" if _amount(candidate) > 10_000_000 else "first federal contract", "USAspending/FPDS award history"))

    seen: set[tuple[str, str, str]] = set()
    unique: list[dict[str, str]] = []
    for row in rows:
        key = (row["candidate_id"], row["signal"], row["source"])
        if key in seen:
            continue
        seen.add(key)
        unique.append(row)
    return unique


def write_signal_quality_audit(path: Path, rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=SIGNAL_QUALITY_FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def _split(value: Any) -> list[str]:
    return [piece.strip() for piece in clean_text(value).split(";") if piece.strip()]


def _amount(row: dict[str, Any]) -> float:
    from src.reviewer.latent_signal_extractors import parse_amount

    return parse_amount(row.get("amount_at_issue") or row.get("current_award_amount"))
