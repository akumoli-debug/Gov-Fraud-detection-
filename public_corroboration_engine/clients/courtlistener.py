"""
CourtListener client — federal case search.

Searches PACER/CourtListener for cases where the entity appears as a party,
with focus on:
  - False Claims Act (FCA / qui tam) cases
  - Procurement-fraud related cases
  - Cases where the United States is a co-plaintiff (strong grade indicator)

Match confidence:
  - exact legal name in case title → medium (no address/UEI to cross-check)
  - name-only (contains) match → low (capped at grade 2)

Evidence grading rules enforced here:
  - Exact party-name match + FCA/procurement terms → grade 3
  - Exact party-name + qui tam / United States ex rel → grade 4
  - Low-confidence (name-only) match → capped at grade 2 regardless of case type

COURTLISTENER_TOKEN is optional but greatly increases rate limits.

Nothing here labels any party as guilty or convicted.  Case appearances
are public-source risk indicators.  Outcomes may include dismissals,
settlements, or rulings in the defendant's favour.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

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
from public_corroboration_engine.config import (
    get_courtlistener_token,
    PROCUREMENT_TERMS,
    QUI_TAM_TERMS,
    GRADE_CONFIG,
)

log = logging.getLogger(__name__)

_SEARCH_URL = "https://www.courtlistener.com/api/rest/v3/search/"

_FCA_KEYWORDS = frozenset({
    "false claims act",
    "31 u.s.c",
    "31 usc",
    "qui tam",
    "relator",
    "false claims",
    "united states ex rel",
    "u.s. ex rel",
})

_PROCUREMENT_CASE_KEYWORDS = frozenset({
    "procurement",
    "contract fraud",
    "federal contract",
    "government contract",
    "bid rigging",
    "kickback",
    "anti-kickback",
    "subcontract",
    "cost mischarging",
    "defective pricing",
    "product substitution",
    "truth in negotiations",
    "tina",
})


def _headers(token: Optional[str]) -> Dict[str, str]:
    h: Dict[str, str] = {"Accept": "application/json"}
    if token:
        h["Authorization"] = f"Token {token}"
    return h


def _text_has_terms(text: str, terms: frozenset) -> bool:
    t = text.lower()
    return any(term in t for term in terms)


def search_cases(
    name: str,
    uei: Optional[str] = None,
    date_filed_after: Optional[str] = None,
    date_filed_before: Optional[str] = None,
    limit: int = 20,
) -> SourceResult:
    """
    Search CourtListener for cases where *name* appears as a party.

    Grade assignment (candidates — scoring module applies final rubric):
      - low-confidence (name_only) match: max grade 2
      - medium-confidence (exact_legal_name) + FCA/procurement: grade 3
      - medium-confidence + qui tam / US ex rel: grade 4
    """
    if not name:
        return SourceResult(
            source="courtlistener",
            status=STATUS_SKIPPED_NO_QUERY,
            error="No entity name provided",
            incomplete=True,
        )

    token = get_courtlistener_token()
    headers = _headers(token)

    params: Dict[str, Any] = {
        "type": "r",
        "q": f'"{name}"',
        "order_by": "score desc",
        "stat_": "Filed",
    }
    if date_filed_after:
        params["filed_after"] = date_filed_after
    if date_filed_before:
        params["filed_before"] = date_filed_before

    try:
        data = fetch_json(_SEARCH_URL, params=params, headers=headers)
    except NetworkDisabledError:
        return SourceResult(
            source="courtlistener",
            status=STATUS_SKIPPED_NETWORK_DISABLED,
            error="Network access disabled (CORROBORATION_NETWORK_DISABLED=1)",
            incomplete=True,
        )
    except Exception as exc:
        return SourceResult(
            source="courtlistener",
            status=STATUS_API_ERROR,
            error=f"CourtListener search failed: {exc}",
            incomplete=True,
        )

    results = data.get("results", []) or []
    if not results:
        return SourceResult(source="courtlistener", status=STATUS_NOT_FOUND)

    now = utc_now_iso()
    evidence: List[EvidenceItem] = []

    for result in results[:limit]:
        case_name = result.get("caseName", "") or ""
        docket_num = result.get("docketNumber", "") or ""
        court = result.get("court_id", "") or result.get("court", "") or ""
        date_filed = result.get("dateFiled", "") or ""
        date_terminated = result.get("dateTerminated", "") or ""
        nature_of_suit = result.get("suitNature", "") or ""
        snippet = result.get("snippet", "") or ""
        absolute_url = result.get("absolute_url", "") or ""
        cl_id = result.get("id", "") or ""

        source_url = (
            f"https://www.courtlistener.com{absolute_url}"
            if absolute_url
            else f"https://www.courtlistener.com/?q={name}&type=r"
        )

        case_lower = case_name.lower()
        snippet_lower = snippet.lower()
        combined_text = f"{case_lower} {snippet_lower} {nature_of_suit.lower()}"

        if names_match_exact(name, case_name) or name.lower() in case_lower:
            match_type = "exact_legal_name"
            matched_field = "caseName"
        elif names_match_contains(name, case_name):
            match_type = "name_only"
            matched_field = "caseName"
        elif names_match_contains(name, snippet):
            match_type = "name_only"
            matched_field = "snippet"
        else:
            continue

        has_fca = _text_has_terms(combined_text, _FCA_KEYWORDS)
        has_procurement = _text_has_terms(combined_text, _PROCUREMENT_CASE_KEYWORDS)
        has_qui_tam = _text_has_terms(combined_text, QUI_TAM_TERMS)

        if not (has_fca or has_procurement):
            grade_candidate = 1
            relevance = "non-procurement case appearance"
        elif match_type == "name_only":
            grade_candidate = min(2, GRADE_CONFIG.name_only_max)
            relevance = "name-only match in procurement/FCA case"
        elif has_qui_tam:
            grade_candidate = GRADE_CONFIG.courtlistener_fca_qui_tam_exact_party
            relevance = "exact-name match in qui tam / US ex rel FCA case"
        elif has_fca or has_procurement:
            grade_candidate = GRADE_CONFIG.courtlistener_fca_exact_party
            relevance = "exact-name match in FCA/procurement case"
        else:
            grade_candidate = 2
            relevance = "case appearance (relevance uncertain)"

        # Confidence: CourtListener has no UEI; exact name in case title is medium
        confidence = derive_match_confidence(
            match_type=match_type,
            has_procurement_context=has_procurement or has_fca,
        )

        status_str = (
            f"Terminated {date_terminated}" if date_terminated else "Status unknown (check court docket)"
        )

        finding = (
            f"Public-source risk indicator: '{name}' appears as a party in case "
            f"'{case_name}' ({docket_num}, {court}). "
            f"Filed: {date_filed}; {status_str}. "
            f"Case type signals: FCA={has_fca}, procurement={has_procurement}, qui_tam={has_qui_tam}. "
            f"Relevance basis: {relevance}. "
            "Case appearances include filings that may have been dismissed, settled, or "
            "resolved in the defendant's favour — this is a public-source risk indicator "
            "only and requires non-public agency review."
        )

        finding_type = (
            "courtlistener_qui_tam" if has_qui_tam
            else ("courtlistener_fca" if has_fca
                  else ("courtlistener_procurement" if has_procurement
                        else "courtlistener_general"))
        )

        raw_excerpt = (
            f"case={case_name!r} docket={docket_num!r} court={court!r} "
            f"filed={date_filed!r} fca={has_fca} procurement={has_procurement} qui_tam={has_qui_tam}"
        )[:400]

        evidence.append(EvidenceItem(
            source="courtlistener",
            source_url=source_url,
            source_retrieved_at=now,
            match_type=match_type,
            finding=finding,
            raw={
                "case_name": case_name,
                "docket_number": docket_num,
                "court": court,
                "date_filed": date_filed,
                "date_terminated": date_terminated,
                "nature_of_suit": nature_of_suit,
                "has_fca": has_fca,
                "has_procurement": has_procurement,
                "has_qui_tam": has_qui_tam,
                "cl_id": cl_id,
            },
            grade=grade_candidate,
            source_status=STATUS_FOUND,
            query_or_identifier=name,
            matched_entity_name=case_name,
            matched_field=matched_field,
            match_confidence=confidence,
            finding_type=finding_type,
            endpoint_or_method=f"GET {_SEARCH_URL}",
            raw_excerpt=raw_excerpt,
        ))

    if not evidence:
        return SourceResult(source="courtlistener", status=STATUS_NOT_FOUND)

    return SourceResult(
        source="courtlistener",
        status=STATUS_FOUND,
        evidence=evidence,
        metadata={
            "cases_inspected": len(results),
            "relevant_evidence_items": len(evidence),
            "token_used": bool(token),
        },
    )
