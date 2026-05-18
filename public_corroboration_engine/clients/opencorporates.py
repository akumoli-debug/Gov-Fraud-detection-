"""OpenCorporates lookup helper."""

from __future__ import annotations

import os
from typing import Any

from .common import build_url, get_json, has_key, missing_key_record, offline_record, utc_now


SOURCE_NAME = "OpenCorporates"


def search_company(entity_name: str, offline: bool = False) -> list[dict[str, Any]]:
    url = build_url("https://api.opencorporates.com/v0.4/companies/search", {"q": entity_name, "api_token": os.getenv("OPENCORPORATES_API_KEY", "")})
    if offline:
        return [offline_record(SOURCE_NAME, entity_name, url, "corporate_registry")]
    if not has_key("OPENCORPORATES_API_KEY"):
        return [missing_key_record(SOURCE_NAME, entity_name, "OPENCORPORATES_API_KEY", url)]

    status, payload, error = get_json(url)
    companies = (((payload or {}).get("results") or {}).get("companies") or []) if isinstance(payload, dict) else []
    evidence: list[dict[str, Any]] = []
    ambiguous = len(companies) > 1
    for item in companies[:3]:
        company = item.get("company", {}) if isinstance(item, dict) else {}
        name = company.get("name", "")
        matched = bool(name and entity_name and name.strip().upper() == entity_name.strip().upper())
        evidence.append(
            {
                "source_name": SOURCE_NAME,
                "query": entity_name,
                "url": company.get("opencorporates_url") or url,
                "status": status,
                "matched": matched,
                "confidence": "medium" if matched and not ambiguous else "low",
                "evidence_type": "corporate_registry" if matched else "ambiguous_match",
                "title": name,
                "snippet": f"Jurisdiction: {company.get('jurisdiction_code', '')}; status: {company.get('current_status', '')}; incorporation: {company.get('incorporation_date', '')}",
                "retrieved_at": utc_now(),
                "raw_reference": company.get("company_number", ""),
                "notes": "Corporate registry context; similarly named entities may require manual disambiguation.",
            }
        )
    if evidence:
        return evidence
    return [
        {
            "source_name": SOURCE_NAME,
            "query": entity_name,
            "url": url,
            "status": status,
            "matched": False,
            "confidence": "none",
            "evidence_type": "no_match",
            "title": "",
            "snippet": "",
            "retrieved_at": utc_now(),
            "raw_reference": "",
            "notes": error or "No OpenCorporates company result returned.",
        }
    ]

