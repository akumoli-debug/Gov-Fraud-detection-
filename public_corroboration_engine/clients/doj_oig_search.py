"""
DOJ and OIG enforcement search client.

Searches publicly available DOJ press releases and OIG reports for
references to the entity name.  These are among the strongest public-source
indicators because they reflect actual enforcement actions.

Evidence grading rules:
  - Exact legal-name match + procurement/federal-funds terms → grade 4 candidate
  - Exact legal-name match + general enforcement (no procurement terms) → grade 3
  - Name-only (contains) match → low confidence → capped at grade 2

Match confidence:
  - exact legal name + procurement context → medium (federal procurement context present)
  - name-only match → low (hard cap at grade 2 in scoring)

IMPORTANT language constraints:
  - This client NEVER uses "guilty", "fraudster", "criminal", or "confirmed fraud"
    unless those exact words appear in a quoted passage from the source.
  - All findings use language like "publicly recorded enforcement action",
    "named in DOJ press release", "unresolved public-source risk indicator".

No API key required; DOJ and OIG search is public.
"""

from __future__ import annotations

import logging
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
from public_corroboration_engine.config import PROCUREMENT_TERMS, QUI_TAM_TERMS, GRADE_CONFIG

log = logging.getLogger(__name__)

_DOJ_SEARCH = "https://www.justice.gov/api/search"
_OIG_SEARCH = "https://oig.hhs.gov/api/v1/searchresults.asp"


def _has_procurement_terms(text: str) -> bool:
    t = text.lower()
    return any(term in t for term in PROCUREMENT_TERMS)


def _has_qui_tam_terms(text: str) -> bool:
    t = text.lower()
    return any(term in t for term in QUI_TAM_TERMS)


def search_doj(
    name: str,
    date_after: Optional[str] = None,
    limit: int = 20,
) -> SourceResult:
    """
    Search DOJ press releases and press room for the entity name.

    Returns evidence items with conservative language about enforcement actions.
    Name-only matches are low-confidence and capped at grade 2.
    """
    if not name:
        return SourceResult(
            source="doj",
            status=STATUS_SKIPPED_NO_QUERY,
            error="No name provided",
            incomplete=True,
        )

    params: Dict[str, Any] = {
        "query": f'"{name}"',
        "page": 1,
        "page_size": limit,
    }

    try:
        data = fetch_json(_DOJ_SEARCH, params=params)
    except NetworkDisabledError:
        return SourceResult(
            source="doj",
            status=STATUS_SKIPPED_NETWORK_DISABLED,
            error="Network access disabled (CORROBORATION_NETWORK_DISABLED=1)",
            incomplete=True,
        )
    except Exception as exc:
        log.warning("DOJ search failed: %s", exc)
        return SourceResult(
            source="doj",
            status=STATUS_API_ERROR,
            error=f"DOJ search failed: {exc}",
            incomplete=True,
        )

    results = (
        data.get("results")
        or data.get("hits", {}).get("hits", [])
        or []
    )

    if not results:
        return SourceResult(source="doj", status=STATUS_NOT_FOUND)

    now = utc_now_iso()
    evidence: List[EvidenceItem] = []

    for item in results[:limit]:
        rec = item.get("_source", item)
        title = rec.get("title", "") or rec.get("name", "") or ""
        body = rec.get("body", "") or rec.get("teaser", "") or rec.get("description", "") or ""
        date_pub = rec.get("changed", "") or rec.get("date", "") or rec.get("created", "") or ""
        url_path = rec.get("url", "") or rec.get("path", {}).get("alias", "") or ""
        doc_type = (rec.get("type", "") or "").lower()

        combined = f"{title} {body}"

        if names_match_exact(name, title) or name.lower() in title.lower():
            match_type = "exact_legal_name"
            matched_field = "title"
        elif names_match_contains(name, title) or names_match_contains(name, body):
            match_type = "name_only"
            matched_field = "title" if names_match_contains(name, title) else "body"
        else:
            continue

        has_procurement = _has_procurement_terms(combined)
        has_qui_tam = _has_qui_tam_terms(combined)

        # Grade candidates
        if match_type == "name_only":
            grade_candidate = min(2, GRADE_CONFIG.name_only_max)
        elif has_procurement or has_qui_tam:
            grade_candidate = GRADE_CONFIG.doj_oig_exact_name_procurement
        else:
            grade_candidate = 3

        # Match confidence: name-only = low; exact + procurement context = medium
        confidence = derive_match_confidence(
            match_type=match_type,
            has_procurement_context=has_procurement or has_qui_tam,
        )

        source_url = (
            f"https://www.justice.gov{url_path}"
            if url_path.startswith("/")
            else f"https://www.justice.gov/search?query={quote_plus(name)}"
        )

        teaser = body[:400].strip() + ("..." if len(body) > 400 else "")

        finding = (
            f"Publicly recorded enforcement action: DOJ press release or document titles/bodies "
            f"reference '{name}' in '{title}' (published {date_pub}). "
            f"Procurement/federal-funds terms present: {has_procurement}; "
            f"qui-tam terms present: {has_qui_tam}. "
            f"Excerpt from public source: {teaser!r}. "
            "This is a public-source risk indicator. The full record should be reviewed "
            "for case disposition, settlement terms, and applicability to this procurement context — "
            "requires non-public agency review."
        )

        finding_type = (
            "doj_enforcement_procurement" if (has_procurement or has_qui_tam)
            else "doj_enforcement_general"
        )

        raw_excerpt = f"title={title!r} date={date_pub!r} type={doc_type!r} excerpt={teaser[:200]!r}"

        evidence.append(EvidenceItem(
            source="doj",
            source_url=source_url,
            source_retrieved_at=now,
            match_type=match_type,
            finding=finding,
            raw={
                "title": title,
                "date": date_pub,
                "doc_type": doc_type,
                "has_procurement": has_procurement,
                "has_qui_tam": has_qui_tam,
                "teaser": teaser,
            },
            grade=grade_candidate,
            source_status=STATUS_FOUND,
            query_or_identifier=name,
            matched_entity_name=name,
            matched_field=matched_field,
            match_confidence=confidence,
            finding_type=finding_type,
            endpoint_or_method=f"GET {_DOJ_SEARCH}",
            raw_excerpt=raw_excerpt,
        ))

    if not evidence:
        return SourceResult(source="doj", status=STATUS_NOT_FOUND)

    return SourceResult(
        source="doj",
        status=STATUS_FOUND,
        evidence=evidence,
        metadata={"results_inspected": len(results), "evidence_items": len(evidence)},
    )


def search_oig(
    name: str,
    date_after: Optional[str] = None,
    limit: int = 20,
) -> SourceResult:
    """
    Search HHS OIG reports and enforcement actions for the entity name.

    HHS OIG covers healthcare, which is a major federal procurement category.
    The same conservative language and confidence rules apply.
    """
    if not name:
        return SourceResult(
            source="oig",
            status=STATUS_SKIPPED_NO_QUERY,
            error="No name provided",
            incomplete=True,
        )

    params: Dict[str, Any] = {
        "keywords": name,
        "numResults": limit,
        "format": "json",
    }

    try:
        data = fetch_json(_OIG_SEARCH, params=params)
    except NetworkDisabledError:
        return SourceResult(
            source="oig",
            status=STATUS_SKIPPED_NETWORK_DISABLED,
            error="Network access disabled (CORROBORATION_NETWORK_DISABLED=1)",
            incomplete=True,
        )
    except Exception as exc:
        log.warning("OIG search failed: %s", exc)
        return SourceResult(
            source="oig",
            status=STATUS_API_ERROR,
            error=f"OIG search failed: {exc}",
            incomplete=True,
        )

    results = data.get("results", []) or []
    if not results:
        return SourceResult(source="oig", status=STATUS_NOT_FOUND)

    now = utc_now_iso()
    evidence: List[EvidenceItem] = []

    for item in results[:limit]:
        title = item.get("title", "") or ""
        summary = item.get("summary", "") or item.get("description", "") or ""
        date_pub = item.get("date", "") or ""
        url = item.get("url", "") or "https://oig.hhs.gov/reports-and-publications/"

        combined = f"{title} {summary}"

        if names_match_exact(name, title) or name.lower() in title.lower():
            match_type = "exact_legal_name"
            matched_field = "title"
        elif names_match_contains(name, combined):
            match_type = "name_only"
            matched_field = "title" if names_match_contains(name, title) else "summary"
        else:
            continue

        has_procurement = _has_procurement_terms(combined)

        if match_type == "name_only":
            grade_candidate = min(2, GRADE_CONFIG.name_only_max)
        elif has_procurement:
            grade_candidate = GRADE_CONFIG.doj_oig_exact_name_procurement
        else:
            grade_candidate = 3

        confidence = derive_match_confidence(
            match_type=match_type,
            has_procurement_context=has_procurement,
        )

        teaser = summary[:400].strip() + ("..." if len(summary) > 400 else "")

        finding = (
            f"Publicly recorded OIG enforcement record: HHS OIG document "
            f"'{title}' (published {date_pub}) references '{name}'. "
            f"Procurement/federal-funds terms present: {has_procurement}. "
            f"Excerpt: {teaser!r}. "
            "This is a public-source risk indicator; OIG records may reflect "
            "exclusion actions, civil monetary penalty settlements, advisory opinions, "
            "or audit findings — the specific type and current status requires "
            "non-public agency review."
        )

        finding_type = (
            "oig_enforcement_procurement" if has_procurement else "oig_enforcement_general"
        )

        raw_excerpt = f"title={title!r} date={date_pub!r} excerpt={teaser[:200]!r}"

        evidence.append(EvidenceItem(
            source="oig",
            source_url=url,
            source_retrieved_at=now,
            match_type=match_type,
            finding=finding,
            raw={
                "title": title,
                "date": date_pub,
                "has_procurement": has_procurement,
                "teaser": teaser,
            },
            grade=grade_candidate,
            source_status=STATUS_FOUND,
            query_or_identifier=name,
            matched_entity_name=name,
            matched_field=matched_field,
            match_confidence=confidence,
            finding_type=finding_type,
            endpoint_or_method=f"GET {_OIG_SEARCH}",
            raw_excerpt=raw_excerpt,
        ))

    if not evidence:
        return SourceResult(source="oig", status=STATUS_NOT_FOUND)

    return SourceResult(
        source="oig",
        status=STATUS_FOUND,
        evidence=evidence,
        metadata={"results_inspected": len(results), "evidence_items": len(evidence)},
    )
