"""Signature and approval-block checks for parsed public J&A text."""

from __future__ import annotations

import csv
import re
from pathlib import Path
from typing import Any

from src.reviewer.latent_signal_extractors import clean_text


SIGNATURE_FIELDS = [
    "candidate_id",
    "PIID",
    "entity",
    "source_document",
    "printed_signer_name",
    "digital_signer_name",
    "title_or_role",
    "approval_threshold_issue_flag",
    "printed_vs_digital_mismatch_flag",
    "competition_advocate_chain_flag",
    "missing_acting_or_delegation_notation_flag",
    "signature_issue_flag",
    "notes",
]


def _extract(pattern: str, text: str) -> str:
    match = re.search(pattern, text, flags=re.IGNORECASE)
    return clean_text(match.group(1)) if match else ""


def check_signature_integrity(docs: list[dict[str, Any]], candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for doc in docs:
        if doc.get("document_type") not in {"justification", "limited_source_justification", "sole_source_notice", "urgency_justification"}:
            continue
        text = clean_text(doc.get("_text"))
        if not text:
            continue
        printed = _extract(r"(?:Printed Name|Name)[:\s]+([A-Z][A-Za-z .,'-]{3,80})", text)
        digital = _extract(r"(?:Digitally signed by|Digital Signature|Signed by)[:\s]+([A-Z][A-Za-z .,'-]{3,80})", text)
        role = _extract(r"(?:Title|Role)[:\s]+([^\n]{3,120})", text)
        mismatch = bool(printed and digital and printed.lower() != digital.lower())
        competition_advocate = "competition advocate" in text.lower()
        chain = competition_advocate and any(term in role.lower() for term in ("contracting officer", "contract specialist", "contracting chain"))
        acting_needed = any(term in role.lower() for term in ("acting", "deputy", "for ")) and "delegation" not in text.lower()
        threshold_issue = "approval threshold" in text.lower() and any(term in text.lower() for term in ("missing", "not documented", "below threshold"))
        if not any((printed, digital, role, mismatch, chain, acting_needed, threshold_issue)):
            continue
        candidate = next((row for row in candidates if clean_text(row.get("piid")) and clean_text(row.get("piid")) in text), {})
        issue = mismatch or chain or acting_needed or threshold_issue
        rows.append(
            {
                "candidate_id": candidate.get("candidate_id", ""),
                "PIID": candidate.get("piid") or doc.get("PIID / notice_id / solicitation_id", ""),
                "entity": candidate.get("entity") or doc.get("entity", ""),
                "source_document": doc.get("attachment_path or URL", ""),
                "printed_signer_name": printed,
                "digital_signer_name": digital,
                "title_or_role": role,
                "approval_threshold_issue_flag": "yes" if threshold_issue else "no",
                "printed_vs_digital_mismatch_flag": "yes" if mismatch else "no",
                "competition_advocate_chain_flag": "yes" if chain else "no",
                "missing_acting_or_delegation_notation_flag": "yes" if acting_needed else "no",
                "signature_issue_flag": "yes" if issue else "no",
                "notes": "Public signature/approval issue requires agency-file confirmation of delegation and approval authority." if issue else "Signature block parsed; no public issue identified.",
            }
        )
    rows.sort(key=lambda row: (row["signature_issue_flag"] != "yes", row["entity"], row["PIID"]))
    return rows


def write_signature_flags(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=SIGNATURE_FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
