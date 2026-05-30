"""Local procurement-document inventory and lightweight text extraction."""

from __future__ import annotations

import csv
import hashlib
import json
import re
from pathlib import Path
from typing import Any, Iterable

from src.reviewer.latent_signal_extractors import clean_text


DOCUMENT_INVENTORY_FIELDS = [
    "document_id",
    "source",
    "document_type",
    "PIID / notice_id / solicitation_id",
    "entity",
    "agency/component",
    "posted_date",
    "signed_date",
    "attachment_path or URL",
    "parse_status",
]

TEXT_SUFFIXES = {".txt", ".md", ".json", ".jsonl", ".csv"}
DOCUMENT_NAME_TERMS = (
    "justification",
    "j&a",
    "j_and_a",
    "ja_",
    "sole",
    "limited_source",
    "limited-source",
    "urgency",
    "opportunity",
    "notice",
    "forecast",
    "amendment",
    "attachment",
    "award_notice",
)


def stable_document_id(path: Path) -> str:
    return "doc-" + hashlib.sha1(str(path).encode("utf-8")).hexdigest()[:12]


def infer_document_type(path: Path, text: str = "") -> str:
    haystack = f"{path.name} {text[:1000]}".lower()
    if any(term in haystack for term in ("j&a", "j and a", "justification and approval", "justification")):
        return "justification"
    if "limited source" in haystack or "limited-source" in haystack:
        return "limited_source_justification"
    if "sole source" in haystack or "sole-source" in haystack:
        return "sole_source_notice"
    if "urgency" in haystack or "unusual and compelling" in haystack:
        return "urgency_justification"
    if "forecast" in haystack:
        return "procurement_forecast"
    if "amendment" in haystack:
        return "amendment"
    if "award notice" in haystack or "award_notice" in haystack:
        return "award_notice"
    if "opportunity" in haystack or "solicitation" in haystack or "notice" in haystack:
        return "sam_opportunity_record"
    if path.suffix.lower() == ".pdf":
        return "pdf_attachment"
    return "public_procurement_document"


def candidate_keys(row: dict[str, Any]) -> list[str]:
    keys = [
        row.get("candidate_id"),
        row.get("piid"),
        row.get("contract_award_unique_key"),
        row.get("entity"),
        row.get("recipient_or_prime"),
        row.get("subawardee"),
    ]
    return [clean_text(key) for key in keys if clean_text(key)]


def _read_text_file(path: Path) -> tuple[str, str]:
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return "", "pdf_discovered_text_not_extracted"
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return "", "read_error"
    if suffix == ".json":
        try:
            payload = json.loads(text)
        except json.JSONDecodeError:
            return text, "parsed_text"
        return json.dumps(payload, sort_keys=True), "parsed_text"
    if suffix == ".jsonl":
        lines: list[str] = []
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                lines.append(json.dumps(json.loads(line), sort_keys=True))
            except json.JSONDecodeError:
                lines.append(line)
        return "\n".join(lines), "parsed_text"
    return text, "parsed_text" if text.strip() else "empty_text"


def _looks_relevant(path: Path, candidates: list[dict[str, Any]]) -> bool:
    name = path.name.lower()
    if any(term in name for term in DOCUMENT_NAME_TERMS):
        return True
    if path.suffix.lower() == ".pdf" and any(term in str(path.parent).lower() for term in DOCUMENT_NAME_TERMS):
        return True
    return False


def _extract_first(patterns: Iterable[str], text: str) -> str:
    for pattern in patterns:
        match = re.search(pattern, text, flags=re.IGNORECASE)
        if match:
            return clean_text(match.group(1))
    return ""


def _document_row(path: Path, text: str, status: str, source_root: Path, candidates: list[dict[str, Any]]) -> dict[str, Any]:
    piid = _extract_first(
        [
            r"\b(70[A-Z0-9]{6,})\b",
            r"\bPIID[:\s]+([A-Z0-9-]+)",
            r"\bSolicitation(?:\s+Number)?[:\s]+([A-Z0-9-]+)",
            r"\bNotice(?:\s+ID)?[:\s]+([A-Z0-9-]+)",
        ],
        f"{path.name}\n{text[:5000]}",
    )
    entity = ""
    text_upper = text.upper()
    for row in candidates:
        row_entity = clean_text(row.get("entity") or row.get("recipient_or_prime") or row.get("subawardee"))
        if row_entity and row_entity.upper() in text_upper:
            entity = row_entity
            break
    posted = _extract_first([r"Posted(?:\s+Date)?[:\s]+([0-9]{4}-[0-9]{2}-[0-9]{2}|[0-9]{1,2}/[0-9]{1,2}/[0-9]{2,4})"], text)
    signed = _extract_first([r"Signed(?:\s+Date)?[:\s]+([0-9]{4}-[0-9]{2}-[0-9]{2}|[0-9]{1,2}/[0-9]{1,2}/[0-9]{2,4})"], text)
    component = _extract_first([r"(?:Agency|Component)[:\s]+([^\n]+)"], text)
    return {
        "document_id": stable_document_id(path),
        "source": str(source_root),
        "document_type": infer_document_type(path, text),
        "PIID / notice_id / solicitation_id": piid,
        "entity": entity,
        "agency/component": component,
        "posted_date": posted,
        "signed_date": signed,
        "attachment_path or URL": str(path),
        "parse_status": status,
        "_text": text,
    }


def ingest_procurement_documents(roots: Iterable[Path], candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    docs: list[dict[str, Any]] = []
    seen: set[Path] = set()
    for root in roots:
        if not root.exists():
            continue
        paths = [root] if root.is_file() else [path for path in root.rglob("*") if path.is_file()]
        for path in paths:
            if path in seen:
                continue
            seen.add(path)
            suffix = path.suffix.lower()
            if suffix not in TEXT_SUFFIXES and suffix != ".pdf":
                continue
            if not _looks_relevant(path, candidates):
                continue
            text, status = _read_text_file(path)
            docs.append(_document_row(path, text, status, root, candidates))
    docs.sort(key=lambda row: (row.get("document_type", ""), row.get("attachment_path or URL", "")))
    return docs


def public_document_row(row: dict[str, Any]) -> dict[str, Any]:
    return {field: row.get(field, "") for field in DOCUMENT_INVENTORY_FIELDS}


def write_document_inventory(path: Path, docs: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=DOCUMENT_INVENTORY_FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(public_document_row(row) for row in docs)
