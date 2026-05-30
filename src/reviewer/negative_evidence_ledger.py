"""Structured negative-evidence ledger for claim-driven review."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

from src.reviewer.latent_signal_extractors import clean_text, norm_name


NEGATIVE_LEDGER_FIELDS = [
    "candidate_id",
    "entity",
    "PIID",
    "source_searched",
    "query",
    "searched_for",
    "result",
    "found_url",
    "not_found_meaningful",
    "can_support_concern",
    "notes",
]


def build_negative_evidence_ledger(claims: list[dict[str, Any]], candidates: list[dict[str, Any]], raw_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    raw_entities = {norm_name(row.get("entity") or row.get("recipient_or_prime") or row.get("prime_awardee_name") or row.get("subawardee_name")) for row in raw_rows}
    rows: list[dict[str, Any]] = []
    for claim in claims:
        claim_type = clean_text(claim.get("claim_type"))
        if claim_type not in {"incumbent_vendor", "prior_same_service_performance"}:
            continue
        entity = clean_text(claim.get("entity"))
        entity_key = norm_name(entity)
        found = entity_key in raw_entities
        rows.append(
            {
                "candidate_id": claim.get("candidate_id", ""),
                "entity": entity,
                "PIID": claim.get("PIID", ""),
                "source_searched": "loaded USAspending/FFATA universe",
                "query": entity,
                "searched_for": "prior same-entity prime/subaward history after J&A prior-performance/incumbent claim",
                "result": "record_found" if found else "not_found_in_loaded_public_universe",
                "found_url": "",
                "not_found_meaningful": "no" if found else "yes",
                "can_support_concern": "no" if found else "yes_with_affiliate_predecessor_and_scope_checks",
                "notes": "Absence is meaningful only because the J&A made an affirmative prior-performance/incumbent claim; it still requires predecessor, affiliate, novation, and scope checks.",
            }
        )
    rows.sort(key=lambda row: (row["candidate_id"], row["source_searched"]))
    return rows


def write_negative_ledger(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=NEGATIVE_LEDGER_FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
