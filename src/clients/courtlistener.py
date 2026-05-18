"""CourtListener search helper."""

from __future__ import annotations

import os
from typing import Any

from .common import build_url, get_json, offline_record, utc_now


SOURCE_NAME = "CourtListener"


def search_mentions(entity_name: str, offline: bool = False) -> list[dict[str, Any]]:
    query = f'"{entity_name}"' if entity_name else ""
    url = build_url("https://www.courtlistener.com/api/rest/v4/search/", {"q": query, "type": "o"})
    if offline:
        return [offline_record(SOURCE_NAME, query, url, "litigation_or_court_record")]
    headers = {"User-Agent": "subaward-network-triage/1.0"}
    token = os.getenv("COURTLISTENER_API_KEY", "").strip()
    if token:
        headers["Authorization"] = f"Token {token}"
    status, payload, error = get_json(url, headers=headers)
    results = payload.get("results", []) if isinstance(payload, dict) else []
    evidence: list[dict[str, Any]] = []
    for item in results[:3]:
        title = item.get("caseName") or item.get("caseNameFull") or item.get("absolute_url", "")
        evidence.append(
            {
                "source_name": SOURCE_NAME,
                "query": query,
                "url": f"https://www.courtlistener.com{item.get('absolute_url', '')}" if item.get("absolute_url") else url,
                "status": status,
                "matched": True,
                "confidence": "low",
                "evidence_type": "litigation_or_court_record",
                "title": title,
                "snippet": "Court record mention returned for the exact-name query.",
                "retrieved_at": utc_now(),
                "raw_reference": str(item.get("id", "")),
                "notes": "Court record mention only; requires analyst review and source validation.",
            }
        )
    if evidence:
        return evidence
    return [
        {
            "source_name": SOURCE_NAME,
            "query": query,
            "url": url,
            "status": status,
            "matched": False,
            "confidence": "none",
            "evidence_type": "no_match",
            "title": "",
            "snippet": "",
            "retrieved_at": utc_now(),
            "raw_reference": "",
            "notes": error or "No CourtListener exact-name mention returned.",
        }
    ]

