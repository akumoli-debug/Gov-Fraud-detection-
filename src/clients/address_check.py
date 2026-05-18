"""Address validation and reuse helper."""

from __future__ import annotations

import os
from typing import Any

from .common import build_url, get_json, has_key, missing_key_record, offline_record, utc_now


SOURCE_NAME = "Address check"


def geocode_address(address: str, offline: bool = False) -> list[dict[str, Any]]:
    url = build_url("https://maps.googleapis.com/maps/api/geocode/json", {"address": address, "key": os.getenv("GOOGLE_MAPS_API_KEY", "")})
    if offline:
        return [offline_record(SOURCE_NAME, address, url, "address_match")]
    if not address:
        return [
            {
                "source_name": SOURCE_NAME,
                "query": "",
                "url": "",
                "status": "not_checked_no_address",
                "matched": False,
                "confidence": "none",
                "evidence_type": "no_match",
                "title": "",
                "snippet": "",
                "retrieved_at": utc_now(),
                "raw_reference": "",
                "notes": "No address was available for validation.",
            }
        ]
    if not has_key("GOOGLE_MAPS_API_KEY"):
        return [missing_key_record(SOURCE_NAME, address, "GOOGLE_MAPS_API_KEY", url)]

    status, payload, error = get_json(url)
    results = payload.get("results", []) if isinstance(payload, dict) else []
    if results:
        top = results[0]
        return [
            {
                "source_name": SOURCE_NAME,
                "query": address,
                "url": url,
                "status": status,
                "matched": True,
                "confidence": "medium",
                "evidence_type": "address_match",
                "title": top.get("formatted_address", ""),
                "snippet": f"Google geocode type(s): {', '.join(top.get('types', []))}",
                "retrieved_at": utc_now(),
                "raw_reference": top.get("place_id", ""),
                "notes": "Address validation context only; address type requires source validation.",
            }
        ]
    return [
        {
            "source_name": SOURCE_NAME,
            "query": address,
            "url": url,
            "status": status,
            "matched": False,
            "confidence": "none",
            "evidence_type": "no_match",
            "title": "",
            "snippet": "",
            "retrieved_at": utc_now(),
            "raw_reference": "",
            "notes": error or "No geocode result returned.",
        }
    ]


def address_reuse_record(address: str, reuse_count: int) -> dict[str, Any]:
    matched = bool(address and reuse_count > 1)
    return {
        "source_name": SOURCE_NAME,
        "query": address,
        "url": "",
        "status": "checked_local_worklist",
        "matched": matched,
        "confidence": "medium" if matched else "none",
        "evidence_type": "address_reuse" if matched else "no_match",
        "title": "Address reuse across loaded worklist" if matched else "",
        "snippet": f"Normalized address appears in {reuse_count} selected or loaded worklist rows." if matched else "",
        "retrieved_at": utc_now(),
        "raw_reference": str(reuse_count),
        "notes": "Local worklist reuse is a triage signal; address requires manual validation.",
    }

