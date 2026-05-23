"""
Automated negative-evidence search runner.

Runs and logs the standard negative-search battery (GAO, DHS OIG, Oversight,
CourtListener, SAM exclusion, debarment web search) for each candidate.

Design rules
------------
- Offline mode returns status "not_checked_offline" — not a negative finding.
- skipped_missing_client / skipped_missing_api_key — not a negative finding.
- Only a *matched* result from a *live* check with a credible source qualifies
  as a negative-evidence hit.
- A clean negative search (live, source checked, no hit) is documented as
  coverage, not as proof of absence.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from src.clients.common import utc_now
from src.reviewer.public_search import (
    _read_cache,
    _write_cache,
    _skipped,
    _tag,
    search_gao_protest,
    search_courtlistener,
    search_oversight_negative,
    search_sam_entity,
)

logger = logging.getLogger(__name__)

NOT_CHECKED_STATUSES = frozenset({
    "offline_search_url_generated",
    "skipped_missing_client",
    "skipped_missing_api_key",
    "not_checked_offline",
    "not_checked_missing_api_key",
})


@dataclass
class NegativeSearchResult:
    source_name: str
    query: str
    status: str                      # "checked" | "not_checked_offline" | "skipped_*"
    matched: bool                    # True only for live, credible match
    hit_type: str                    # "bid_protest" | "litigation" | "oversight_mention" | etc.
    evidence_summary: str
    source_url: str = ""
    confidence: str = "none"
    retrieved_at: str = field(default_factory=utc_now)

    @property
    def is_checked(self) -> bool:
        return self.status not in NOT_CHECKED_STATUSES

    @property
    def is_hit(self) -> bool:
        return self.matched and self.is_checked

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_name": self.source_name,
            "query": self.query,
            "status": self.status,
            "matched": self.matched,
            "hit_type": self.hit_type,
            "evidence_summary": self.evidence_summary,
            "source_url": self.source_url,
            "confidence": self.confidence,
            "retrieved_at": self.retrieved_at,
            "is_hit": self.is_hit,
        }


def _to_neg_result(record: dict, hit_type: str) -> NegativeSearchResult:
    return NegativeSearchResult(
        source_name=str(record.get("source_name", "")),
        query=str(record.get("query", "")),
        status=str(record.get("status", "")),
        matched=bool(record.get("matched", False)),
        hit_type=hit_type,
        evidence_summary=str(record.get("snippet") or record.get("notes") or ""),
        source_url=str(record.get("url", "")),
        confidence=str(record.get("confidence", "none")),
        retrieved_at=str(record.get("retrieved_at") or utc_now()),
    )


# ---------------------------------------------------------------------------
# Individual negative searches
# ---------------------------------------------------------------------------

def _neg_gao(
    entity_name: str,
    piid: str = "",
    offline: bool = False,
    refresh: bool = False,
) -> list[NegativeSearchResult]:
    records = search_gao_protest(entity_name=entity_name, piid=piid, offline=offline, refresh=refresh)
    return [_to_neg_result(r, "bid_protest") for r in records]


def _neg_oversight(
    entity_name: str,
    piid: str = "",
    offline: bool = False,
    refresh: bool = False,
) -> list[NegativeSearchResult]:
    records = search_oversight_negative(entity_name=entity_name, piid=piid, offline=offline, refresh=refresh)
    return [_to_neg_result(r, "oversight_mention") for r in records]


def _neg_courtlistener(
    entity_name: str,
    offline: bool = False,
    refresh: bool = False,
) -> list[NegativeSearchResult]:
    records = search_courtlistener(entity_name=entity_name, offline=offline, refresh=refresh)
    return [_to_neg_result(r, "litigation") for r in records]


def _neg_sam_exclusion(
    entity_name: str,
    uei: str = "",
    offline: bool = False,
    refresh: bool = False,
) -> list[NegativeSearchResult]:
    """Check SAM.gov for exclusion/debarment/suspension signals."""
    records = search_sam_entity(entity_name=entity_name, uei=uei, role="exclusion_check", offline=offline, refresh=refresh)
    results: list[NegativeSearchResult] = []
    for r in records:
        snippet = str(r.get("snippet", "")).lower()
        exclusion_terms = {"exclusion", "excluded", "debarment", "debarred", "suspension", "suspended", "ineligible"}
        is_exclusion_hit = bool(r.get("matched")) and any(term in snippet for term in exclusion_terms)
        hit_type = "sam_exclusion" if is_exclusion_hit else "sam_entity_check"
        results.append(_to_neg_result(r, hit_type))
    return results


def _neg_dhs_oig_web(
    entity_name: str,
    offline: bool = False,
    refresh: bool = False,
) -> list[NegativeSearchResult]:
    """Web search for DHS OIG mentions (no dedicated OIG API client)."""
    query = f'"{entity_name}" DHS OIG site:oig.dhs.gov OR site:oversight.gov'
    cache_key = f"dhs_oig_{entity_name[:80]}"
    if not refresh:
        cached = _read_cache(cache_key)
        if cached is not None:
            return [_to_neg_result(r, "dhs_oig_mention") for r in cached]

    try:
        from src.clients import web_search
        records = web_search.search(query, evidence_type="dhs_oig_mention", offline=offline)
    except Exception as exc:
        logger.debug("DHS OIG web search failed: %s", exc)
        records = [_skipped("DHS OIG web search", query, f"Client error: {exc}")]

    _tag(records, evidence_role="negative_dhs_oig", subject_name=entity_name)
    _write_cache(cache_key, records)
    return [_to_neg_result(r, "dhs_oig_mention") for r in records]


def _neg_debarment_web(
    entity_name: str,
    offline: bool = False,
    refresh: bool = False,
) -> list[NegativeSearchResult]:
    """Web search for general debarment / enforcement-action mentions."""
    query = f'"{entity_name}" debarment OR suspension OR "false claim" OR "civil settlement" federal contract'
    cache_key = f"debarment_web_{entity_name[:80]}"
    if not refresh:
        cached = _read_cache(cache_key)
        if cached is not None:
            return [_to_neg_result(r, "debarment_web_mention") for r in cached]

    try:
        from src.clients import web_search
        records = web_search.search(query, evidence_type="enforcement_mention", offline=offline)
    except Exception as exc:
        logger.debug("Debarment web search failed: %s", exc)
        records = [_skipped("Debarment web search", query, f"Client error: {exc}")]

    _tag(records, evidence_role="negative_enforcement", subject_name=entity_name)
    _write_cache(cache_key, records)
    return [_to_neg_result(r, "debarment_web_mention") for r in records]


# ---------------------------------------------------------------------------
# Full negative-search battery
# ---------------------------------------------------------------------------

NEGATIVE_SEARCH_SOURCES = [
    "GAO bid protest",
    "DHS OIG web search",
    "Oversight.gov",
    "CourtListener",
    "SAM exclusion/debarment check",
    "Debarment web search",
]


def run_negative_searches(
    candidate_id: str,
    entity_name: str,
    uei: str = "",
    piid: str = "",
    offline: bool = False,
    refresh: bool = False,
) -> list[NegativeSearchResult]:
    """
    Run the full negative-search battery for one candidate.

    Returns all NegativeSearchResult objects (hits and non-hits alike) so
    callers can distinguish coverage from absence.
    """
    results: list[NegativeSearchResult] = []

    results.extend(_neg_gao(entity_name, piid=piid, offline=offline, refresh=refresh))
    results.extend(_neg_dhs_oig_web(entity_name, offline=offline, refresh=refresh))
    results.extend(_neg_oversight(entity_name, piid=piid, offline=offline, refresh=refresh))
    results.extend(_neg_courtlistener(entity_name, offline=offline, refresh=refresh))
    results.extend(_neg_sam_exclusion(entity_name, uei=uei, offline=offline, refresh=refresh))
    results.extend(_neg_debarment_web(entity_name, offline=offline, refresh=refresh))

    hits = [r for r in results if r.is_hit]
    checked = [r for r in results if r.is_checked]
    logger.debug(
        "candidate %s negative searches: %d checked, %d hits",
        candidate_id, len(checked), len(hits),
    )
    return results


def summarize_negative_searches(results: list[NegativeSearchResult]) -> dict[str, Any]:
    """Summarize the battery into counts and flags for scoring."""
    checked = [r for r in results if r.is_checked]
    hits = [r for r in results if r.is_hit]
    not_checked = [r for r in results if not r.is_checked]

    return {
        "sources_checked_count": len(checked),
        "sources_not_checked_count": len(not_checked),
        "total_sources_attempted": len(results),
        "hit_count": len(hits),
        "hit_types": sorted({r.hit_type for r in hits}),
        "sources_checked": sorted({r.source_name for r in checked}),
        "sources_not_checked": sorted({r.source_name for r in not_checked}),
        "has_any_hit": bool(hits),
        "has_exclusion_or_debarment_hit": any(
            r.hit_type in {"sam_exclusion", "debarment_web_mention"} for r in hits
        ),
        "has_litigation_hit": any(r.hit_type == "litigation" for r in hits),
        "has_gao_protest_hit": any(r.hit_type == "bid_protest" for r in hits),
        "has_dhs_oig_hit": any(r.hit_type == "dhs_oig_mention" for r in hits),
        "has_oversight_mention": any(r.hit_type == "oversight_mention" for r in hits),
    }
