"""
Public-evidence search facade for automated public evidence review.

Calls existing client modules (usaspending, sam_entity, oversight, gao,
courtlistener, web_search) and returns structured evidence records.  Degrades
gracefully when API keys or network access are unavailable.

Cache: .cache/auto_review/<key>.json  — refreshed only with --refresh.
Offline mode: returns offline_record stubs (status "offline_search_url_generated"),
which the scorer treats as not_checked rather than negative evidence.
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any

from src.clients.common import utc_now

logger = logging.getLogger(__name__)

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CACHE_DIR = os.path.join(_REPO_ROOT, ".cache", "auto_review")


# ---------------------------------------------------------------------------
# Cache helpers
# ---------------------------------------------------------------------------

def _cache_path(key: str) -> str:
    safe = key.replace("/", "_").replace(" ", "_").replace(":", "_").replace('"', "")[:120]
    os.makedirs(CACHE_DIR, exist_ok=True)
    return os.path.join(CACHE_DIR, f"{safe}.json")


def _read_cache(key: str) -> list[dict] | None:
    path = _cache_path(key)
    try:
        if os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                return json.load(fh)
    except Exception:
        pass
    return None


def _write_cache(key: str, records: list[dict]) -> None:
    try:
        with open(_cache_path(key), "w", encoding="utf-8") as fh:
            json.dump(records, fh)
    except Exception:
        pass


def _skipped(source_name: str, query: str, reason: str) -> dict[str, Any]:
    return {
        "source_name": source_name,
        "query": query,
        "url": "",
        "status": "skipped_missing_client",
        "source_status": "skipped_missing_client",
        "matched": False,
        "confidence": "none",
        "evidence_type": "skipped",
        "title": "",
        "snippet": "",
        "retrieved_at": utc_now(),
        "raw_reference": "",
        "notes": reason,
    }


def _tag(records: list[dict], **kwargs: str) -> list[dict]:
    for r in records:
        for k, v in kwargs.items():
            r.setdefault(k, v)
    return records


# ---------------------------------------------------------------------------
# Individual source searches
# ---------------------------------------------------------------------------

def search_usaspending_prime(
    piid: str = "",
    award_key: str = "",
    prime_name: str = "",
    prime_uei: str = "",
    offline: bool = False,
    refresh: bool = False,
) -> list[dict[str, Any]]:
    """Prime award record from USASpending."""
    query = piid or award_key or prime_uei or prime_name
    cache_key = f"usaspending_prime_{query}"
    if not refresh:
        cached = _read_cache(cache_key)
        if cached is not None:
            return cached
    try:
        from src.clients import usaspending
        records = usaspending.search_award_or_recipient(
            award_id=piid or award_key,
            entity_name=prime_name,
            uei=prime_uei,
            offline=offline,
        )
    except Exception as exc:
        logger.debug("USASpending prime search failed: %s", exc)
        records = [_skipped("USASpending", query, f"Client error: {exc}")]
    _tag(records, evidence_role="prime_award", subject_role="prime", subject_name=prime_name)
    _write_cache(cache_key, records)
    return records


def search_usaspending_subaward(
    subawardee_name: str = "",
    subawardee_uei: str = "",
    piid: str = "",
    offline: bool = False,
    refresh: bool = False,
) -> list[dict[str, Any]]:
    """Subaward / FFATA record from USASpending."""
    query = subawardee_uei or subawardee_name
    cache_key = f"usaspending_sub_{query}_{piid}"
    if not refresh:
        cached = _read_cache(cache_key)
        if cached is not None:
            return cached
    try:
        from src.clients import usaspending
        records = usaspending.search_award_or_recipient(
            entity_name=subawardee_name,
            uei=subawardee_uei,
            offline=offline,
        )
    except Exception as exc:
        logger.debug("USASpending subaward search failed: %s", exc)
        records = [_skipped("USASpending", query, f"Client error: {exc}")]
    _tag(records, evidence_role="subaward_ffata", subject_role="subawardee", subject_name=subawardee_name)
    _write_cache(cache_key, records)
    return records


def search_sam_entity(
    entity_name: str = "",
    uei: str = "",
    role: str = "entity",
    offline: bool = False,
    refresh: bool = False,
) -> list[dict[str, Any]]:
    """SAM.gov entity registration, NAICS, and exclusion status."""
    query = uei or entity_name
    cache_key = f"sam_{role}_{query}"
    if not refresh:
        cached = _read_cache(cache_key)
        if cached is not None:
            return cached
    try:
        from src.clients import sam_entity
        records = sam_entity.search_entity(entity_name=entity_name, uei=uei, offline=offline)
    except Exception as exc:
        logger.debug("SAM entity search failed: %s", exc)
        records = [_skipped("SAM.gov", query, f"Client error: {exc}")]
    _tag(records, evidence_role="sam_entity_registration", subject_role=role, subject_name=entity_name)
    _write_cache(cache_key, records)
    return records


def search_capability(
    entity_name: str = "",
    naics: str = "",
    offline: bool = False,
    refresh: bool = False,
) -> list[dict[str, Any]]:
    """Web search for capability: website, past performance, federal references."""
    if not entity_name:
        return []
    queries = [
        f'"{entity_name}" capability statement federal',
        f'"{entity_name}" federal contract past performance',
        f'"{entity_name}" government contractor',
    ]
    all_records: list[dict] = []
    for query in queries:
        cache_key = f"webcap_{query[:100]}"
        if not refresh:
            cached = _read_cache(cache_key)
            if cached is not None:
                all_records.extend(cached)
                continue
        try:
            from src.clients import web_search
            records = web_search.search(query, evidence_type="capability_web_presence", offline=offline)
        except Exception as exc:
            logger.debug("Web capability search failed: %s", exc)
            records = [_skipped("Web search", query, f"Client error: {exc}")]
        _tag(records, evidence_role="capability_evidence", subject_name=entity_name)
        _write_cache(cache_key, records)
        all_records.extend(records)
    return all_records


def search_oversight_negative(
    entity_name: str = "",
    piid: str = "",
    offline: bool = False,
    refresh: bool = False,
) -> list[dict[str, Any]]:
    """Oversight.gov mention check (negative evidence search)."""
    query = entity_name
    cache_key = f"oversight_{entity_name[:80]}_{piid}"
    if not refresh:
        cached = _read_cache(cache_key)
        if cached is not None:
            return cached
    try:
        from src.clients import oversight
        records = oversight.search_reports(entity_name=entity_name, award_id=piid, offline=offline)
    except Exception as exc:
        logger.debug("Oversight search failed: %s", exc)
        records = [_skipped("Oversight.gov", query, f"Client error: {exc}")]
    _tag(records, evidence_role="negative_oversight", subject_name=entity_name)
    _write_cache(cache_key, records)
    return records


def search_gao_protest(
    entity_name: str = "",
    piid: str = "",
    offline: bool = False,
    refresh: bool = False,
) -> list[dict[str, Any]]:
    """GAO bid protest records (negative evidence search)."""
    query = entity_name
    cache_key = f"gao_{entity_name[:80]}_{piid}"
    if not refresh:
        cached = _read_cache(cache_key)
        if cached is not None:
            return cached
    try:
        from src.clients import gao
        records = gao.search_bid_protests(entity_name=entity_name, award_id=piid, offline=offline)
    except Exception as exc:
        logger.debug("GAO search failed: %s", exc)
        records = [_skipped("GAO", query, f"Client error: {exc}")]
    _tag(records, evidence_role="negative_gao_protest", subject_name=entity_name)
    _write_cache(cache_key, records)
    return records


def search_courtlistener(
    entity_name: str = "",
    offline: bool = False,
    refresh: bool = False,
) -> list[dict[str, Any]]:
    """CourtListener public litigation records (negative evidence search)."""
    query = entity_name
    cache_key = f"courtlistener_{entity_name[:80]}"
    if not refresh:
        cached = _read_cache(cache_key)
        if cached is not None:
            return cached
    try:
        from src.clients import courtlistener
        records = courtlistener.search_mentions(entity_name=entity_name, offline=offline)
    except Exception as exc:
        logger.debug("CourtListener search failed: %s", exc)
        records = [_skipped("CourtListener", query, f"Client error: {exc}")]
    _tag(records, evidence_role="negative_litigation", subject_name=entity_name)
    _write_cache(cache_key, records)
    return records


# ---------------------------------------------------------------------------
# Combined collection
# ---------------------------------------------------------------------------

def collect_all_evidence(
    candidate_id: str,
    prime_name: str = "",
    prime_uei: str = "",
    subawardee_name: str = "",
    subawardee_uei: str = "",
    piid: str = "",
    award_key: str = "",
    naics: str = "",
    offline: bool = False,
    refresh: bool = False,
) -> list[dict[str, Any]]:
    """
    Collect all public evidence for one candidate.

    Returns a flat list of evidence records. Each record follows the standard
    evidence_record schema used throughout the reviewer layer. Records with
    status 'offline_search_url_generated' or 'skipped_missing_client' must
    NOT be treated as negative evidence; they indicate the source was not
    checked, not that it returned nothing.
    """
    records: list[dict[str, Any]] = []

    # 1. USASpending prime award
    records.extend(search_usaspending_prime(
        piid=piid, award_key=award_key,
        prime_name=prime_name, prime_uei=prime_uei,
        offline=offline, refresh=refresh,
    ))

    # 2. USASpending subaward / FFATA
    if subawardee_name or subawardee_uei:
        records.extend(search_usaspending_subaward(
            subawardee_name=subawardee_name, subawardee_uei=subawardee_uei,
            piid=piid, offline=offline, refresh=refresh,
        ))

    # 3. SAM.gov prime entity
    if prime_name or prime_uei:
        records.extend(search_sam_entity(
            entity_name=prime_name, uei=prime_uei, role="prime",
            offline=offline, refresh=refresh,
        ))

    # 4. SAM.gov subawardee entity
    if subawardee_name or subawardee_uei:
        records.extend(search_sam_entity(
            entity_name=subawardee_name, uei=subawardee_uei, role="subawardee",
            offline=offline, refresh=refresh,
        ))

    # 5. Capability evidence for subawardee (key due-diligence target)
    if subawardee_name:
        records.extend(search_capability(
            entity_name=subawardee_name, naics=naics,
            offline=offline, refresh=refresh,
        ))

    # 6. Oversight.gov negative check (subawardee, then prime)
    for name in filter(None, [subawardee_name, prime_name]):
        records.extend(search_oversight_negative(
            entity_name=name, piid=piid, offline=offline, refresh=refresh,
        ))
        break  # check the most-relevant name once

    # Tag candidate_id on every record
    for r in records:
        r["candidate_id"] = candidate_id

    skipped = [r for r in records if r.get("status", "").startswith("skipped_")]
    checked = [r for r in records if not r.get("status", "").startswith("skipped_")]
    logger.debug(
        "candidate %s: %d evidence records (%d checked, %d skipped/offline)",
        candidate_id, len(records), len(checked), len(skipped),
    )
    return records


def skipped_sources(records: list[dict]) -> list[str]:
    """Return list of source_name values that were skipped or offline."""
    return [
        str(r.get("source_name", ""))
        for r in records
        if str(r.get("status", "")).startswith(("skipped_", "offline_", "not_checked_"))
    ]
