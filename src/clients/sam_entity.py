"""SAM.gov entity lookup helper."""

from __future__ import annotations

import os
from typing import Any

from .common import build_url, get_json, has_key, missing_key_record, offline_record, utc_now


SOURCE_NAME = "SAM.gov"


def search_entity(entity_name: str = "", uei: str = "", offline: bool = False) -> list[dict[str, Any]]:
    query = uei or entity_name
    url = build_url(
        "https://api.sam.gov/entity-information/v3/entities",
        {"api_key": os.getenv("SAM_API_KEY", ""), "ueiSAM": uei, "legalBusinessName": entity_name, "includeSections": "entityRegistration"},
    )
    if offline:
        return [offline_record(SOURCE_NAME, query, url, "entity_registration")]
    if not has_key("SAM_API_KEY"):
        return [missing_key_record(SOURCE_NAME, query, "SAM_API_KEY", url)]

    status, payload, error = get_json(url)
    records = payload.get("entityData", []) if isinstance(payload, dict) else []
    results: list[dict[str, Any]] = []
    for item in records[:3]:
        registration = item.get("entityRegistration", {}) if isinstance(item, dict) else {}
        legal_name = registration.get("legalBusinessName") or item.get("legalBusinessName", "")
        item_uei = registration.get("ueiSAM") or item.get("ueiSAM", "")
        matched = bool(uei and item_uei and item_uei.upper() == uei.upper()) or (
            bool(entity_name and legal_name) and legal_name.strip().upper() == entity_name.strip().upper()
        )
        results.append(
            {
                "source_name": SOURCE_NAME,
                "query": query,
                "url": url,
                "status": status,
                "matched": matched,
                "confidence": "high" if matched and uei else "medium" if matched else "low",
                "evidence_type": "entity_registration" if matched else "ambiguous_match",
                "title": legal_name,
                "snippet": f"Registration status: {registration.get('registrationStatus', '')}; UEI: {item_uei}",
                "retrieved_at": utc_now(),
                "raw_reference": item_uei,
                "notes": "SAM.gov entity registration context; requires analyst review.",
            }
        )
    if results:
        return results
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
            "notes": error or "No matching SAM.gov entity record returned.",
        }
    ]

