"""Extract load-bearing claims from J&A and related public procurement text."""

from __future__ import annotations

import csv
import re
from pathlib import Path
from typing import Any

from src.reviewer.latent_signal_extractors import clean_text, norm_id, norm_name


JUSTIFICATION_CLAIM_FIELDS = [
    "candidate_id",
    "PIID",
    "entity",
    "claim_type",
    "claim_text",
    "source_document",
    "page_or_section",
    "confidence",
    "requires_verification_against",
]

CLAIM_RULES: list[tuple[str, tuple[str, ...], str]] = [
    ("incumbent_vendor", ("incumbent", "currently performs", "current contractor"), "USAspending prior prime contract history; FFATA subaward history; prior award notices"),
    ("prior_same_service_performance", ("previously performed", "prior performance", "same service", "same services", "performed these services"), "USAspending prior prime contract history; FFATA subaward history; public past-performance sources"),
    ("only_one_source_can_perform", ("only one source", "only source", "sole source", "unique capability", "only vendor"), "SAM opportunities; RFIs; forecasts; public capability records"),
    ("urgent_unforeseeable_need", ("urgent", "urgency", "unusual and compelling", "unforeseeable", "emergency"), "SAM forecasts; RFIs; earlier notices; award timeline"),
    ("alternate_source_unavailable", ("no alternate", "no other source", "alternate source", "alternative source", "no other vendor"), "SAM opportunities; RFIs; market research notices; public capability records"),
    ("competition_impracticable", ("competition is impracticable", "not practicable to compete", "limited competition", "competition impracticable"), "SAM opportunities; RFIs; forecasts; market research records"),
    ("contract_vehicle_or_prior_arrangement", ("contract vehicle", "blanket purchase", "bpa", "idiq", "prior arrangement", "existing contract"), "USAspending IDV/award linkage; SAM opportunity record"),
    ("statutory_authority", ("far 6.302", "41 u.s.c.", "10 u.s.c.", "statutory authority", "authorized by statute"), "J&A authority citation; FPDS competition fields"),
    ("redacted_alternate_source_or_rfi_reference", ("redacted", "request for information", "rfi", "sources sought", "market research"), "SAM notice attachments; RFI responses if public; agency file if not public"),
    ("required_approver_signature", ("approved by", "competition advocate", "contracting officer", "head of contracting", "signature"), "signature block; PDF metadata; approval threshold rules"),
]


def _candidate_for_doc(doc: dict[str, Any], candidates: list[dict[str, Any]]) -> dict[str, Any] | None:
    doc_piid = norm_id(doc.get("PIID / notice_id / solicitation_id"))
    doc_entity = norm_name(doc.get("entity"))
    text = clean_text(doc.get("_text")).upper()
    for row in candidates:
        if doc_piid and doc_piid in {norm_id(row.get("piid")), norm_id(row.get("contract_award_unique_key"))}:
            return row
    for row in candidates:
        entity = norm_name(row.get("entity") or row.get("recipient_or_prime") or row.get("subawardee"))
        if entity and (entity == doc_entity or entity in text):
            return row
    return candidates[0] if len(candidates) == 1 else None


def _sentences(text: str) -> list[str]:
    pieces = re.split(r"(?<=[.!?])\s+|\n+", clean_text(text))
    return [piece.strip() for piece in pieces if len(piece.strip()) >= 20]


def extract_claims(docs: list[dict[str, Any]], candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    claims: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    claim_docs = {"justification", "limited_source_justification", "sole_source_notice", "urgency_justification", "pdf_attachment"}
    for doc in docs:
        if doc.get("document_type") not in claim_docs:
            continue
        text = clean_text(doc.get("_text"))
        if not text:
            continue
        candidate = _candidate_for_doc(doc, candidates)
        if not candidate:
            continue
        for sentence in _sentences(text):
            low = sentence.lower()
            for claim_type, terms, verify_against in CLAIM_RULES:
                if not any(term in low for term in terms):
                    continue
                key = (clean_text(candidate.get("candidate_id")), claim_type, sentence[:160])
                if key in seen:
                    continue
                seen.add(key)
                claims.append(
                    {
                        "candidate_id": candidate.get("candidate_id", ""),
                        "PIID": candidate.get("piid") or doc.get("PIID / notice_id / solicitation_id", ""),
                        "entity": candidate.get("entity") or candidate.get("recipient_or_prime") or candidate.get("subawardee") or doc.get("entity", ""),
                        "claim_type": claim_type,
                        "claim_text": sentence[:1000],
                        "source_document": doc.get("attachment_path or URL", ""),
                        "page_or_section": "text",
                        "confidence": "0.80",
                        "requires_verification_against": verify_against,
                    }
                )
    claims.sort(key=lambda row: (row["candidate_id"], row["claim_type"], row["claim_text"]))
    return claims


def write_claims(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=JUSTIFICATION_CLAIM_FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
