"""Oversight.gov public search helper."""

from __future__ import annotations

from typing import Any

from .common import build_url, get_text, offline_record, utc_now


SOURCE_NAME = "Oversight.gov"


def search_reports(entity_name: str, award_id: str = "", offline: bool = False) -> list[dict[str, Any]]:
    query = " ".join(part for part in [f'"{entity_name}"' if entity_name else "", award_id] if part)
    url = build_url("https://www.oversight.gov/search", {"search_api_fulltext": query})
    if offline:
        return [offline_record(SOURCE_NAME, query, url, "oversight_report")]
    status, text, error = get_text(url)
    matched = bool(text and entity_name and entity_name.lower() in text.lower())
    return [
        {
            "source_name": SOURCE_NAME,
            "query": query,
            "url": url,
            "status": status,
            "matched": matched,
            "confidence": "low" if matched else "none",
            "evidence_type": "oversight_report" if matched else "no_match",
            "title": "Oversight.gov search result page" if matched else "",
            "snippet": "Oversight.gov search page contains the exact entity-name term." if matched else "",
            "retrieved_at": utc_now(),
            "raw_reference": "",
            "notes": "Oversight mention only; requires source validation and analyst review." if matched else (error or "No Oversight.gov search-page mention detected."),
        }
    ]

