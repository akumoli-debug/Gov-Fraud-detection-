"""Build SAM.gov notice and attachment acquisition targets."""

from __future__ import annotations

import os
import re
from typing import Any

from src.reviewer.latent_signal_extractors import clean_text, parse_amount


SAM_NOTICE_FIELDS = [
    "candidate_id",
    "PIID",
    "entity",
    "amount",
    "search_query",
    "likely_notice_id",
    "attachment_url",
    "document_type_guess",
    "acquisition_status",
    "parse_priority",
]

SAM_ATTACHMENT_FIELDS = [
    "candidate_id",
    "PIID",
    "entity",
    "notice_id",
    "attachment_url",
    "document_type_guess",
    "download_path",
    "acquisition_status",
]

J_AND_A_TERMS = [
    "justification",
    "J&A",
    "sole source",
    "limited source",
    "unusual and compelling urgency",
    "intent to sole source",
    "award notice",
    "letter contract",
    "ratification",
]


def build_sam_notice_targets(candidates: list[dict[str, Any]]) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    status = "sam_api_key_available_search_not_run" if os.environ.get("SAM_API_KEY") else "manual_search_required"
    notice_rows: list[dict[str, str]] = []
    attachment_rows: list[dict[str, str]] = []
    for candidate in candidates:
        piid = clean_text(candidate.get("PIID") or candidate.get("piid"))
        entity = clean_text(candidate.get("entity") or candidate.get("recipient_or_prime"))
        query = build_sam_query(candidate)
        document_type = document_type_guess(candidate)
        priority = parse_priority(candidate)
        notice_id = clean_text(candidate.get("notice_id") or candidate.get("solicitation_identifier") or candidate.get("solicitation_id"))
        notice_rows.append(
            {
                "candidate_id": clean_text(candidate.get("candidate_id")),
                "PIID": piid,
                "entity": entity,
                "amount": clean_text(candidate.get("amount_at_issue")),
                "search_query": query,
                "likely_notice_id": notice_id,
                "attachment_url": "",
                "document_type_guess": document_type,
                "acquisition_status": status,
                "parse_priority": priority,
            }
        )
        attachment_rows.append(
            {
                "candidate_id": clean_text(candidate.get("candidate_id")),
                "PIID": piid,
                "entity": entity,
                "notice_id": notice_id,
                "attachment_url": "",
                "document_type_guess": document_type,
                "download_path": f"data/public_documents/justifications/{safe_name(entity or piid)}",
                "acquisition_status": "pending_notice_or_attachment_url",
            }
        )
    return notice_rows, attachment_rows


def build_sam_query(candidate: dict[str, Any]) -> str:
    pieces = [
        clean_text(candidate.get("PIID") or candidate.get("piid")),
        clean_text(candidate.get("solicitation_identifier") or candidate.get("solicitation_id") or candidate.get("notice_id")),
        quote(clean_text(candidate.get("entity") or candidate.get("recipient_or_prime"))),
        clean_text(candidate.get("dhs_component") or candidate.get("awarding_sub_agency_name") or candidate.get("awarding_agency_name")),
        " ".join(description_keywords(candidate)),
        clean_text(candidate.get("naics") or candidate.get("naics_code")),
        clean_text(candidate.get("psc") or candidate.get("product_or_service_code")),
        "(" + " OR ".join(f'"{term}"' if " " in term else term for term in J_AND_A_TERMS) + ")",
    ]
    return " ".join(piece for piece in pieces if piece).strip()


def description_keywords(candidate: dict[str, Any]) -> list[str]:
    text = clean_text(candidate.get("award_description") or candidate.get("prime_award_base_transaction_description") or candidate.get("primary_signals"))
    words = [word.lower() for word in re.findall(r"[A-Za-z0-9]+", text)]
    stop = {"with", "from", "that", "this", "contract", "award", "support", "services", "federal", "first", "over"}
    out: list[str] = []
    for word in words:
        if len(word) < 4 or word in stop:
            continue
        if word not in out:
            out.append(word)
        if len(out) >= 8:
            break
    return out


def document_type_guess(candidate: dict[str, Any]) -> str:
    text = " ".join(clean_text(candidate.get(key)).lower() for key in ("primary_signals", "award_description", "solicitation_procedures", "extent_competed"))
    if "letter contract" in text:
        return "letter_contract_or_justification"
    if "sole" in text or "only one source" in text or "not competed" in text:
        return "sole_source_or_justification"
    if "urgency" in text or "unusual and compelling" in text or "emergency" in text:
        return "urgency_justification"
    return "sam_notice_or_award_attachment"


def parse_priority(candidate: dict[str, Any]) -> str:
    amount = parse_amount(candidate.get("amount_at_issue"))
    text = clean_text(candidate.get("primary_signals")).lower()
    if amount >= 10_000_000 and any(term in text for term in ("first-ever", "no-bid", "sole-source", "one-offer", "regulated", "j&a")):
        return "priority_1"
    if any(term in text for term in ("state", "sam", "letter", "ratification", "pass-through", "subcontract")):
        return "priority_2"
    return "priority_3"


def quote(value: str) -> str:
    return f'"{value}"' if value and " " in value else value


def safe_name(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", clean_text(value)).strip("_")[:90] or "candidate"
