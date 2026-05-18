"""GAO bid protest public search helper."""

from __future__ import annotations

from typing import Any

from .common import build_url, get_text, offline_record, utc_now


SOURCE_NAME = "GAO"


def search_bid_protests(entity_name: str, award_id: str = "", offline: bool = False) -> list[dict[str, Any]]:
    query = " ".join(part for part in [f'"{entity_name}"' if entity_name else "", award_id, "bid protest"] if part)
    url = build_url("https://www.gao.gov/search", {"search_type": "Solr", "q": query})
    if offline:
        return [offline_record(SOURCE_NAME, query, url, "bid_protest")]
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
            "evidence_type": "bid_protest" if matched else "no_match",
            "title": "GAO search result page" if matched else "",
            "snippet": "GAO search page contains the exact entity-name term." if matched else "",
            "retrieved_at": utc_now(),
            "raw_reference": "",
            "notes": "Bid protest mention only; requires validation against the GAO decision or docket page." if matched else (error or "No GAO search-page mention detected."),
        }
    ]

