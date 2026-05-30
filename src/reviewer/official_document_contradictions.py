"""Compare load-bearing document claims against public records."""

from __future__ import annotations

import csv
from collections import defaultdict
from pathlib import Path
from typing import Any

from src.reviewer.latent_signal_extractors import clean_text, norm_id, norm_name, parse_amount


OFFICIAL_CONTRADICTION_FIELDS = [
    "candidate_id",
    "PIID",
    "entity",
    "contradiction_type",
    "document_claim",
    "contrary_public_record",
    "source_1",
    "source_2",
    "source_quality",
    "materiality",
    "recommended_followup",
]


def _candidate_index(candidates: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    index: dict[str, dict[str, Any]] = {}
    for row in candidates:
        for key in (row.get("candidate_id"), row.get("piid"), row.get("contract_award_unique_key")):
            if clean_text(key):
                index[norm_id(key)] = row
    return index


def _docs_by_candidate(docs: list[dict[str, Any]], candidates: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for doc in docs:
        doc_piid = norm_id(doc.get("PIID / notice_id / solicitation_id"))
        doc_entity = norm_name(doc.get("entity"))
        text = clean_text(doc.get("_text")).upper()
        for row in candidates:
            cid = clean_text(row.get("candidate_id"))
            if doc_piid and doc_piid == norm_id(row.get("piid")):
                out[cid].append(doc)
                break
            entity = norm_name(row.get("entity") or row.get("recipient_or_prime") or row.get("subawardee"))
            if entity and (entity == doc_entity or entity in text):
                out[cid].append(doc)
                break
    return out


def _claim_source_text(claim: dict[str, Any]) -> str:
    return f"{claim.get('source_document')}::{claim.get('page_or_section')}"


def _public_record_docs(docs: list[dict[str, Any]], doc_types: set[str]) -> list[dict[str, Any]]:
    return [doc for doc in docs if doc.get("document_type") in doc_types]


def _add(
    rows: list[dict[str, Any]],
    claim: dict[str, Any],
    contradiction_type: str,
    contrary: str,
    source_2: str,
    materiality: str,
    followup: str,
) -> None:
    rows.append(
        {
            "candidate_id": claim.get("candidate_id", ""),
            "PIID": claim.get("PIID", ""),
            "entity": claim.get("entity", ""),
            "contradiction_type": contradiction_type,
            "document_claim": claim.get("claim_text", ""),
            "contrary_public_record": contrary,
            "source_1": _claim_source_text(claim),
            "source_2": source_2,
            "source_quality": "official_document_vs_public_record",
            "materiality": materiality,
            "recommended_followup": followup,
        }
    )


def find_official_document_contradictions(
    claims: list[dict[str, Any]],
    candidates: list[dict[str, Any]],
    docs: list[dict[str, Any]],
    raw_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    candidate_by_id = _candidate_index(candidates)
    docs_by_candidate = _docs_by_candidate(docs, candidates)
    raw_by_entity: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in raw_rows:
        raw_by_entity[norm_name(row.get("entity") or row.get("recipient_or_prime") or row.get("prime_awardee_name") or row.get("subawardee_name"))].append(row)

    contradictions: list[dict[str, Any]] = []
    for claim in claims:
        candidate = candidate_by_id.get(norm_id(claim.get("candidate_id"))) or candidate_by_id.get(norm_id(claim.get("PIID"))) or {}
        cid = clean_text(claim.get("candidate_id"))
        candidate_docs = docs_by_candidate.get(cid, [])
        public_docs = _public_record_docs(candidate_docs, {"procurement_forecast", "sam_opportunity_record", "award_notice", "amendment"})
        claim_type = claim.get("claim_type")
        entity_key = norm_name(claim.get("entity"))
        raw_history = raw_by_entity.get(entity_key, [])

        if claim_type in {"incumbent_vendor", "prior_same_service_performance"}:
            prior_rows = [
                row
                for row in raw_history
                if norm_id(row.get("piid") or row.get("amount_at_issue_piid") or row.get("matched_prime_piid")) != norm_id(claim.get("PIID"))
                and parse_amount(row.get("amount_at_issue") or row.get("best_available_value") or row.get("subaward_amount")) > 0
            ]
            explicit_new = [doc for doc in public_docs if any(term in clean_text(doc.get("_text")).lower() for term in ("new requirement", "no incumbent", "no existing contract"))]
            if explicit_new:
                _add(
                    contradictions,
                    claim,
                    "incumbent_claim_conflicts_with_forecast_or_notice",
                    "Public forecast/opportunity text describes the requirement as new or without an incumbent.",
                    explicit_new[0].get("attachment_path or URL", ""),
                    "high_if_same_requirement_confirmed",
                    "Compare J&A market research and predecessor-contract file to the forecast/opportunity record.",
                )
            elif not prior_rows and any(term in clean_text(claim.get("claim_text")).lower() for term in ("previously performed", "prior performance", "incumbent")):
                _add(
                    contradictions,
                    claim,
                    "prior_performance_claim_not_publicly_correlated",
                    "Loaded USAspending/FFATA rows do not show prior same-entity prime or subaward history for this entity.",
                    "loaded USAspending/FFATA candidate universe",
                    "medium_public_gap_only_unless_universe_complete",
                    "Verify predecessor PIIDs, novations, affiliates, and subaward reporting before treating as contradiction.",
                )

        if claim_type in {"only_one_source_can_perform", "alternate_source_unavailable", "competition_impracticable"}:
            multi_vendor_docs = [doc for doc in public_docs if any(term in clean_text(doc.get("_text")).lower() for term in ("multiple vendors", "several vendors", "responses received", "interested vendors"))]
            if multi_vendor_docs:
                _add(
                    contradictions,
                    claim,
                    "only_one_source_claim_conflicts_with_public_market_response",
                    "Public notice/forecast text indicates multiple interested or capable vendors.",
                    multi_vendor_docs[0].get("attachment_path or URL", ""),
                    "high_if_same_scope_confirmed",
                    "Compare RFI responses, market research, and source-selection file.",
                )

        if claim_type == "urgent_unforeseeable_need":
            advance_docs = [doc for doc in public_docs if any(term in clean_text(doc.get("_text")).lower() for term in ("forecast", "planned", "sources sought", "advance notice"))]
            if advance_docs:
                _add(
                    contradictions,
                    claim,
                    "urgency_claim_conflicts_with_advance_planning_record",
                    "Public procurement record indicates advance planning or earlier market notice for similar scope.",
                    advance_docs[0].get("attachment_path or URL", ""),
                    "medium_to_high_if_same_scope_and_dates_confirmed",
                    "Compare planning record dates, RFI/forecast scope, and urgency memorandum timeline.",
                )

        if claim_type == "contract_vehicle_or_prior_arrangement":
            if candidate and not clean_text(candidate.get("contract_award_unique_key")) and not clean_text(candidate.get("piid")):
                _add(
                    contradictions,
                    claim,
                    "contract_vehicle_claim_lacks_loaded_award_linkage",
                    "Loaded candidate record lacks clean PIID/award-key linkage for the cited vehicle.",
                    "loaded candidate award linkage fields",
                    "medium_public_gap_only_unless_award_linkage_expected",
                    "Confirm vehicle, order, and predecessor linkage in FPDS/USAspending/SAM.",
                )

    contradictions.sort(key=lambda row: (row["candidate_id"], row["contradiction_type"]))
    return contradictions


def write_contradictions(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=OFFICIAL_CONTRADICTION_FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
