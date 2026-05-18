"""
GAO Bid Protest database client.

Searches the GAO bid protest decisions for cases involving the entity,
either as the protester or as the awardee whose award was challenged.

GAO protest decisions are public records.  A sustained protest against an
entity's award is a meaningful public-source risk indicator but is NOT a
finding of wrongdoing — it indicates that an independent body found
procedural or legal issues with the award.

A dismissed or denied protest on its own is NOT a risk indicator.

No API key required; GAO data is publicly accessible.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional
from urllib.parse import quote_plus

from public_corroboration_engine.clients.base import (
    EvidenceItem,
    SourceResult,
    STATUS_FOUND,
    STATUS_NOT_FOUND,
    STATUS_SKIPPED_NO_QUERY,
    STATUS_SKIPPED_NETWORK_DISABLED,
    STATUS_API_ERROR,
    NetworkDisabledError,
    fetch_json,
    names_match_exact,
    names_match_contains,
    derive_match_confidence,
    utc_now_iso,
)

log = logging.getLogger(__name__)

_GAO_SEARCH = "https://www.gao.gov/api/decisions/search"


def search_decisions(
    name: str,
    date_issued_after: Optional[str] = None,
    limit: int = 25,
) -> SourceResult:
    """
    Search GAO bid protest decisions for references to *name*.

    Returns evidence items for sustained protests (meaningful risk indicator)
    and records denied/dismissed protests as informational (grade 1) only.

    Match confidence: name-only matches in GAO are low confidence (no UEI/CAGE
    available); exact legal name matches in the decision title are medium.
    """
    if not name:
        return SourceResult(
            source="gao",
            status=STATUS_SKIPPED_NO_QUERY,
            error="No entity name provided",
            incomplete=True,
        )

    params: Dict[str, Any] = {
        "query": name,
        "type": "bid_protest",
        "limit": limit,
    }
    if date_issued_after:
        params["dateIssuedAfter"] = date_issued_after

    try:
        data = fetch_json(_GAO_SEARCH, params=params)
    except NetworkDisabledError:
        return SourceResult(
            source="gao",
            status=STATUS_SKIPPED_NETWORK_DISABLED,
            error="Network access disabled (CORROBORATION_NETWORK_DISABLED=1)",
            incomplete=True,
        )
    except Exception as exc:
        log.warning("GAO search failed (non-critical): %s", exc)
        return SourceResult(
            source="gao",
            status=STATUS_API_ERROR,
            error=f"GAO search failed: {exc}",
            incomplete=True,
        )

    results = (
        data.get("results")
        or data.get("decisions")
        or data.get("hits", {}).get("hits", [])
        or []
    )

    if not results:
        return SourceResult(source="gao", status=STATUS_NOT_FOUND)

    now = utc_now_iso()
    evidence: List[EvidenceItem] = []
    sustained_count = 0

    for item in results:
        rec = item.get("_source", item)

        title = rec.get("title", "") or rec.get("caseTitle", "") or ""
        docket = rec.get("docketNumber", "") or rec.get("b_number", "") or ""
        date_issued = rec.get("dateIssued", "") or rec.get("issued", "") or ""
        outcome = (rec.get("outcome", "") or rec.get("disposition", "") or "").upper()
        agency_name = rec.get("agency", "") or ""
        url_path = rec.get("url", "") or rec.get("path", "") or ""

        source_url = (
            f"https://www.gao.gov{url_path}"
            if url_path.startswith("/")
            else f"https://www.gao.gov/legal/bid-protests/search?query={quote_plus(name)}"
        )

        if names_match_exact(name, title):
            match_type = "exact_legal_name"
            matched_field = "title"
        elif names_match_contains(name, title):
            match_type = "name_only"
            matched_field = "title"
        else:
            continue

        # GAO has no UEI; confidence is medium for exact name, low for name-only
        confidence = derive_match_confidence(
            match_type=match_type,
            has_procurement_context=True,  # all GAO decisions are procurement context
        )

        is_sustained = "SUSTAIN" in outcome
        is_denied = "DENI" in outcome or "DISMISS" in outcome

        if is_sustained:
            sustained_count += 1
            finding = (
                f"Publicly corroborated procurement-risk indicator: "
                f"GAO sustained a bid protest related to '{name}' in case '{title}' "
                f"(docket {docket}, issued {date_issued}, agency: {agency_name}). "
                "A sustained protest means GAO found a legal or procedural problem with "
                "the procurement action — this does NOT constitute a finding of misconduct "
                "by the awardee without further review."
            )
            grade_candidate = 2
            finding_type = "gao_protest_sustained"
        elif is_denied:
            finding = (
                f"Public-source anomaly (informational): "
                f"A bid protest involving '{name}' was denied/dismissed in case '{title}' "
                f"(docket {docket}, issued {date_issued}, agency: {agency_name}). "
                "Denied protests are NOT risk indicators on their own."
            )
            grade_candidate = 1
            finding_type = "gao_protest_denied"
        else:
            finding = (
                f"Public-source record: '{name}' referenced in GAO decision '{title}' "
                f"(docket {docket}, issued {date_issued}, outcome: {outcome!r}). "
                "Review the decision for context."
            )
            grade_candidate = 1
            finding_type = "gao_protest_unknown_outcome"

        raw_excerpt = (
            f"title={title!r} docket={docket!r} outcome={outcome!r} "
            f"agency={agency_name!r} issued={date_issued!r}"
        )[:400]

        evidence.append(EvidenceItem(
            source="gao",
            source_url=source_url,
            source_retrieved_at=now,
            match_type=match_type,
            finding=finding,
            raw=rec,
            grade=grade_candidate,
            source_status=STATUS_FOUND,
            query_or_identifier=name,
            matched_entity_name=title,
            matched_field=matched_field,
            match_confidence=confidence,
            finding_type=finding_type,
            endpoint_or_method=f"GET {_GAO_SEARCH}",
            raw_excerpt=raw_excerpt,
        ))

    # Pattern: multiple sustained protests → grade 3 candidate
    if sustained_count >= 3:
        for item in evidence:
            if item.grade == 2 and "sustained" in item.finding.lower():
                item.grade = 3

    if not evidence:
        return SourceResult(source="gao", status=STATUS_NOT_FOUND)

    return SourceResult(
        source="gao",
        status=STATUS_FOUND,
        evidence=evidence,
        metadata={
            "decisions_inspected": len(results),
            "sustained_count": sustained_count,
            "evidence_items": len(evidence),
        },
    )
