"""Internet Archive Wayback availability helper."""

from __future__ import annotations

from typing import Any

from .common import build_url, get_json, offline_record, utc_now


SOURCE_NAME = "Internet Archive Wayback"


def check_domain(domain: str, offline: bool = False) -> list[dict[str, Any]]:
    query = domain
    url = build_url("https://web.archive.org/cdx", {"url": domain, "output": "json", "fl": "timestamp,original,statuscode", "filter": "statuscode:200", "limit": 5})
    if offline:
        return [offline_record(SOURCE_NAME, query, url, "archived_web_presence")]
    if not domain:
        return [
            {
                "source_name": SOURCE_NAME,
                "query": "",
                "url": "",
                "status": "not_checked_no_domain",
                "matched": False,
                "confidence": "none",
                "evidence_type": "no_match",
                "title": "",
                "snippet": "",
                "retrieved_at": utc_now(),
                "raw_reference": "",
                "notes": "No official domain identified for archive check.",
            }
        ]
    status, payload, error = get_json(url)
    rows = payload[1:] if isinstance(payload, list) and len(payload) > 1 else []
    matched = bool(rows)
    timestamps = [str(row[0]) for row in rows if isinstance(row, list) and row]
    return [
        {
            "source_name": SOURCE_NAME,
            "query": query,
            "url": url,
            "status": status,
            "matched": matched,
            "confidence": "low" if matched else "none",
            "evidence_type": "archived_web_presence" if matched else "no_match",
            "title": domain if matched else "",
            "snippet": f"Archive timestamps returned: {', '.join(timestamps[:5])}" if matched else "",
            "retrieved_at": utc_now(),
            "raw_reference": timestamps[0] if timestamps else "",
            "notes": "Archive presence is web-presence context only." if matched else (error or "No archive snapshot returned."),
        }
    ]

