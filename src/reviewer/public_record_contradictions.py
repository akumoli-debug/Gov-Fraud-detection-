"""Public-record contradiction helpers for typology-first review queues."""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any, Iterable

from src.reviewer.latent_signal_extractors import clean_text, first, norm_name


OFFICIAL_SOURCE_TOKENS = (
    "usaspending.gov",
    "sam.gov",
    "fpds.gov",
    "sba.gov",
    "gao.gov",
    "oversight.gov",
    "justice.gov",
    "oig",
    ".gov",
)

QUASI_SOURCE_TOKENS = (
    "govtribe.com",
    "highergov.com",
    "opencorporates.com",
    "courtlistener.com",
)

INACTIVE_STATUS_TERMS = (
    "inactive",
    "revoked",
    "dissolved",
    "not in good standing",
    "forfeited",
    "suspended",
    "cancelled",
    "canceled",
    "terminated",
    "expired",
)

ELIGIBILITY_CONTRADICTION_TERMS = (
    "not certified",
    "ineligible",
    "not eligible",
    "size protest",
    "oha",
    "affiliation",
    "other than small",
    "not small",
    "decertified",
    "denied",
)

BENIGN_CAPABILITY_TERMS = (
    "incumbent",
    "bridge",
    "follow-on",
    "follow on",
    "oem",
    "authorized reseller",
    "specialty",
    "specialized",
    "public safety",
    "patrol boat",
    "maritime",
    "aviation",
    "software",
    "cyber",
    "disaster",
    "emergency",
    "utility",
    "8(a)",
    "mentor-protege",
    "mentor protege",
    "joint venture",
    "tribal",
    "alaska native",
    "native hawaiian",
)


def source_reference(item: dict[str, Any], fallback: str = "local public evidence") -> str:
    return clean_text(
        item.get("source_url")
        or item.get("url")
        or item.get("official_source_url")
        or item.get("raw_reference")
        or item.get("source_name")
        or item.get("source")
        or fallback
    )


def source_type(item: dict[str, Any]) -> str:
    return clean_text(item.get("source_quality") or item.get("source_type") or item.get("source") or item.get("source_name")).lower()


def is_official_or_quasi(item: dict[str, Any]) -> bool:
    text = " ".join(
        clean_text(item.get(key)).lower()
        for key in ("source_quality", "source_type", "source_url", "url", "source_name", "source", "title", "source_title")
    )
    if "official" in text or "quasi" in text:
        return True
    return any(token in text for token in OFFICIAL_SOURCE_TOKENS + QUASI_SOURCE_TOKENS)


def evidence_items(records: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for rec in records:
        nested = rec.get("evidence_items")
        if isinstance(nested, list):
            items.extend(item for item in nested if isinstance(item, dict))
        elif rec.get("url") or rec.get("source_url") or rec.get("source_name"):
            items.append(rec)
    return items


def item_text(item: dict[str, Any]) -> str:
    return " ".join(
        clean_text(item.get(key))
        for key in (
            "claim_type",
            "source_title",
            "title",
            "finding",
            "claim",
            "note",
            "notes",
            "snippet",
            "status",
            "evidence_type",
            "source_name",
            "source",
            "url",
            "source_url",
        )
    )


def concern_evidence_items(records: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for item in evidence_items(records):
        text = item_text(item).lower()
        if item.get("raises_public_concern") or item.get("is_public_contradiction"):
            out.append(item)
        elif any(term in text for term in INACTIVE_STATUS_TERMS + ELIGIBILITY_CONTRADICTION_TERMS):
            out.append(item)
    return out


def benign_evidence_items(records: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for item in evidence_items(records):
        text = item_text(item).lower()
        if item.get("supports_benign_explanation") or any(term in text for term in BENIGN_CAPABILITY_TERMS):
            out.append(item)
    return out


def negative_search_items(records: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for rec in records:
        for item in rec.get("negative_searches_completed") or []:
            if isinstance(item, dict):
                out.append(item)
        for item in evidence_items([rec]):
            text = item_text(item).lower()
            if "no_relevant_hits" in text or "no public adverse" in text or "no relevant adverse" in text:
                out.append(item)
    return out


def raw_text(candidate: dict[str, Any], *keys: str) -> str:
    raw = candidate.get("_raw") or {}
    if not keys:
        return " ".join(clean_text(v) for v in raw.values())
    return " ".join(clean_text(first(raw, key)) for key in keys)


def raw_key_text(candidate: dict[str, Any], key_tokens: tuple[str, ...]) -> str:
    raw = candidate.get("_raw") or {}
    chunks = []
    for key, value in raw.items():
        key_l = str(key).lower()
        if any(token in key_l for token in key_tokens):
            chunks.append(clean_text(value))
    return " ".join(chunks)


def parse_date(value: Any) -> date | None:
    text = clean_text(value)
    if not text:
        return None
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%Y/%m/%d", "%Y"):
        try:
            parsed = datetime.strptime(text[:10] if fmt != "%Y" else text[:4], fmt)
            return parsed.date()
        except ValueError:
            continue
    match = re.search(r"(19|20)\d{2}[-/](\d{1,2})[-/](\d{1,2})", text)
    if match:
        for fmt in ("%Y-%m-%d", "%Y/%m/%d"):
            try:
                return datetime.strptime(match.group(0), fmt).date()
            except ValueError:
                pass
    return None


def days_between(left: date | None, right: date | None) -> int | None:
    if not left or not right:
        return None
    return abs((right - left).days)


def state_registry_url(candidate: dict[str, Any], evidence_records: Iterable[dict[str, Any]]) -> str:
    raw = candidate.get("_raw") or {}
    for key, value in raw.items():
        key_l = str(key).lower()
        if ("state" in key_l or "registry" in key_l or "corporate" in key_l) and "url" in key_l and clean_text(value):
            return clean_text(value)
    for item in evidence_items(evidence_records):
        text = item_text(item).lower()
        if "state" in text or "registry" in text or "opencorporates" in text:
            return source_reference(item)
    return ""


def direct_entity_names(candidate: dict[str, Any]) -> set[str]:
    return {
        name
        for name in (
            norm_name(candidate.get("recipient_or_prime")),
            norm_name(candidate.get("subawardee")),
        )
        if name
    }
