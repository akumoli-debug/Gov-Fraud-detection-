"""Search API helper for website and media leads."""

from __future__ import annotations

import os
from typing import Any
from urllib.parse import urlparse

from .common import (
    build_url,
    comet_mode_record,
    get_json,
    has_key,
    missing_key_record,
    offline_record,
    utc_now,
)


SOURCE_NAME = "Web search"


def search(query: str, evidence_type: str = "web_presence", offline: bool = False) -> list[dict[str, Any]]:
    serp_key = os.getenv("SERPAPI_API_KEY", "").strip()
    cse_key = os.getenv("GOOGLE_CSE_API_KEY", "").strip()
    cse_id = os.getenv("GOOGLE_CSE_ID", "").strip()
    if not serp_key and not (cse_key and cse_id):
        # Optional providers — when neither is configured, return a benign
        # Comet-mode record. This is NOT negative evidence: it means the
        # source was not checked because the workflow is operating in
        # Comet-assisted manual-evidence mode.
        if offline:
            return [
                comet_mode_record(
                    SOURCE_NAME,
                    query,
                    evidence_type=evidence_type,
                    note="Offline + no web-search keys configured; Comet-assisted manual evidence supersedes this source.",
                )
            ]
        return [comet_mode_record(SOURCE_NAME, query, evidence_type=evidence_type)]
    if serp_key:
        url = build_url("https://serpapi.com/search.json", {"engine": "google", "q": query, "api_key": serp_key, "num": 5})
    else:
        url = build_url("https://www.googleapis.com/customsearch/v1", {"q": query, "key": cse_key, "cx": cse_id, "num": 5})
    if offline:
        return [offline_record(SOURCE_NAME, query, url, evidence_type)]

    status, payload, error = get_json(url)
    if serp_key:
        items = payload.get("organic_results", []) if isinstance(payload, dict) else []
    else:
        items = payload.get("items", []) if isinstance(payload, dict) else []

    evidence: list[dict[str, Any]] = []
    for item in items[:5]:
        link = item.get("link", "")
        title = item.get("title", "")
        snippet = item.get("snippet", "")
        evidence.append(
            {
                "source_name": SOURCE_NAME,
                "query": query,
                "url": link or url,
                "status": status,
                "matched": True,
                "confidence": "low",
                "evidence_type": evidence_type,
                "title": title,
                "snippet": snippet,
                "retrieved_at": utc_now(),
                "raw_reference": urlparse(link).netloc if link else "",
                "notes": "Search result lead requiring validation; snippet is not treated as a public-record finding.",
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
            "notes": error or "No search results returned.",
        }
    ]


def possible_domain(evidence: list[dict[str, Any]]) -> str:
    for item in evidence:
        if item.get("matched") and item.get("url"):
            domain = urlparse(str(item["url"])).netloc.lower()
            if domain and "googleapis.com" not in domain and "serpapi.com" not in domain:
                return domain
    return ""

