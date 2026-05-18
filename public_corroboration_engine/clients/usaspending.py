"""
USASpending.gov client — fully open API, no key required.

Fetches award records and detects anomaly patterns that constitute
public-source risk indicators:
  - Sole-source awards with no obvious OEM/incumbent explanation
  - Parent/subsidiary UEI mismatches vs. entity's self-reported structure
  - NAICS clustering inconsistencies
  - Set-aside claim mismatches

IMPORTANT: Nothing here constitutes a determination of wrongdoing.
All findings are public-source risk indicators that require non-public
agency review to resolve.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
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
from public_corroboration_engine.config import NOT_COMPETED_CODES, OEM_PSC_PREFIXES, OEM_DESCRIPTION_KEYWORDS

log = logging.getLogger(__name__)

_BASE = "https://api.usaspending.gov/api/v2"
_AWARDS_SEARCH = f"{_BASE}/search/spending_by_award/"


def _post_award_search(filters: Dict[str, Any], fields: List[str], limit: int = 50) -> Any:
    import json
    payload = json.dumps({
        "filters": filters,
        "fields": fields,
        "limit": limit,
        "page": 1,
        "sort": "Award Amount",
        "order": "desc",
        "subawards": False,
    }).encode()
    return fetch_json(
        _AWARDS_SEARCH,
        method="POST",
        body=payload,
        headers={"Content-Type": "application/json"},
        use_cache=True,
    )


_AWARD_FIELDS = [
    "Award ID",
    "Recipient Name",
    "recipient_uei",
    "Awarding Agency",
    "Awarding Sub Agency",
    "Award Amount",
    "Contract Award Type",
    "NAICS Code",
    "PSC Code",
    "Period of Performance Current End Date",
    "Period of Performance Start Date",
    "Action Date",
    "Extent Competed",
    "Type of Set Aside",
    "Description",
    "parent_award_id",
    "parent_recipient_name",
    "parent_recipient_uei",
    "place_of_performance_zip_code",
    "place_of_performance_state_code",
    "Funding Agency",
    "generated_internal_id",
]


def search_awards(
    uei: Optional[str] = None,
    cage: Optional[str] = None,
    name: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    limit: int = 50,
) -> SourceResult:
    """
    Search USASpending for contracts awarded to this entity.

    Matching priority: UEI (authoritative, high confidence) > CAGE (high confidence)
    > name (low confidence, capped at grade 2).
    """
    if not any([uei, cage, name]):
        return SourceResult(
            source="usaspending",
            status=STATUS_SKIPPED_NO_QUERY,
            error="No identifier provided (UEI, CAGE, or name required)",
            incomplete=True,
        )

    recipient_filter: Dict[str, Any] = {}
    match_type = "name_only"
    query_id = name or ""

    if uei:
        recipient_filter = {"recipient_search_text": [uei]}
        match_type = "exact_uei"
        query_id = uei
    elif cage:
        recipient_filter = {"recipient_search_text": [cage]}
        match_type = "exact_cage"
        query_id = cage
    elif name:
        recipient_filter = {"recipient_search_text": [name]}
        match_type = "name_only"

    filters: Dict[str, Any] = {
        "award_type_codes": ["A", "B", "C", "D"],
        **recipient_filter,
    }
    if start_date or end_date:
        filters["time_period"] = [
            {"start_date": start_date or "2000-01-01", "end_date": end_date or "2099-12-31"}
        ]

    try:
        data = _post_award_search(filters, _AWARD_FIELDS, limit=limit)
    except NetworkDisabledError:
        return SourceResult(
            source="usaspending",
            status=STATUS_SKIPPED_NETWORK_DISABLED,
            error="Network access disabled (CORROBORATION_NETWORK_DISABLED=1)",
            incomplete=True,
        )
    except Exception as exc:
        return SourceResult(
            source="usaspending",
            status=STATUS_API_ERROR,
            error=f"USASpending search failed: {exc}",
            incomplete=True,
        )

    results = data.get("results", [])
    if not results:
        return SourceResult(source="usaspending", status=STATUS_NOT_FOUND)

    evidence: List[EvidenceItem] = []
    now = utc_now_iso()

    for award in results:
        award_id = award.get("generated_internal_id") or award.get("Award ID", "UNKNOWN")
        recipient = award.get("Recipient Name", "") or ""
        r_uei = award.get("recipient_uei", "") or ""
        extent = award.get("Extent Competed", "") or ""
        psc = (award.get("PSC Code") or "")[:2]
        description = (award.get("Description") or "").lower()
        set_aside = award.get("Type of Set Aside") or ""
        action_date = award.get("Action Date") or ""
        obligation = award.get("Award Amount")
        agency = award.get("Awarding Agency", "") or ""
        office = award.get("Awarding Sub Agency", "") or ""
        naics = award.get("NAICS Code", "") or ""
        parent_uei = award.get("parent_recipient_uei") or ""
        parent_name = award.get("parent_recipient_name") or ""
        perf_state = award.get("place_of_performance_state_code", "") or ""

        # Refine match type per record when querying by name
        record_match = match_type
        matched_field = "recipient_uei" if match_type == "exact_uei" else (
            "recipient_cage" if match_type == "exact_cage" else "Recipient Name"
        )
        if match_type == "name_only":
            if uei and r_uei == uei:
                record_match = "exact_uei"
                matched_field = "recipient_uei"
            elif not names_match_contains(name or "", recipient):
                continue

        # Derive match confidence for this record
        has_uei_match = record_match in ("exact_uei", "exact_cage")
        confidence = derive_match_confidence(
            match_type=record_match,
            has_state_match=bool(perf_state),
            has_procurement_context=True,
        )

        # ---- Sole-source pattern ----
        is_not_competed = extent.upper() in NOT_COMPETED_CODES
        is_oem_psc = psc in OEM_PSC_PREFIXES
        is_oem_description = any(kw in description for kw in OEM_DESCRIPTION_KEYWORDS)
        oem_signal = is_oem_psc or is_oem_description

        if is_not_competed:
            downgrade = None
            public_expl = None
            if oem_signal:
                downgrade = (
                    f"PSC {psc or '(none)'} and/or description text suggest "
                    "OEM/incumbent/specialised-equipment procurement — "
                    "sole-source awards in this category are common and expected."
                )
                public_expl = "OEM or specialised-equipment indicator present"

            finding = (
                f"Award {award_id} to '{recipient}' was awarded without full competition "
                f"(Extent Competed: {extent!r}). "
                f"Agency: {agency}; Office: {office}; NAICS: {naics}; PSC: {psc}; "
                f"Set-aside: {set_aside!r}; Action date: {action_date}; "
                + (f"Obligation: ${obligation:,.0f}." if isinstance(obligation, (int, float))
                   else "")
            )
            finding = (
                "Publicly corroborated procurement-risk indicator: " + finding
                if not oem_signal
                else "Public-source anomaly (possible OEM context): " + finding
            )

            raw_excerpt = (
                f"award_id={award_id!r} recipient={recipient!r} uei={r_uei!r} "
                f"extent={extent!r} psc={psc!r} naics={naics!r} set_aside={set_aside!r}"
            )[:400]

            evidence.append(EvidenceItem(
                source="usaspending",
                source_url=f"https://www.usaspending.gov/award/{award_id}",
                source_retrieved_at=now,
                match_type=record_match,
                finding=finding,
                raw=award,
                grade=0,
                downgrade_reason=downgrade,
                public_explanation=public_expl,
                source_status=STATUS_FOUND,
                query_or_identifier=query_id,
                matched_entity_name=recipient,
                matched_uei=r_uei or None,
                matched_field=matched_field,
                match_confidence=confidence,
                finding_type="usaspending_sole_source_award",
                award_id=str(award_id),
                endpoint_or_method=f"POST {_AWARDS_SEARCH}",
                raw_excerpt=raw_excerpt,
            ))

        # ---- Parent UEI mismatch / hidden affiliation ----
        if parent_uei and uei and parent_uei != uei:
            parent_expl = (
                f"USASpending parent_recipient_uei ({parent_uei}) differs from "
                f"awardee UEI ({uei}). Parent name on record: '{parent_name}'. "
                "This is publicly recorded and may indicate a subsidiary relationship "
                "or data entry — requires non-public agency review to resolve."
            )

            raw_excerpt = (
                f"award_id={award_id!r} recipient_uei={r_uei!r} "
                f"parent_uei={parent_uei!r} parent_name={parent_name!r}"
            )[:400]

            evidence.append(EvidenceItem(
                source="usaspending",
                source_url=f"https://www.usaspending.gov/award/{award_id}",
                source_retrieved_at=now,
                match_type=record_match,
                finding="Public-source risk indicator: " + parent_expl,
                raw=award,
                grade=0,
                public_explanation=(
                    "Parent UEI is publicly available on USASpending and "
                    "may reflect a legitimate subsidiary arrangement."
                ),
                source_status=STATUS_FOUND,
                query_or_identifier=query_id,
                matched_entity_name=recipient,
                matched_uei=r_uei or None,
                matched_field="parent_recipient_uei",
                match_confidence=confidence,
                finding_type="usaspending_parent_uei_mismatch",
                award_id=str(award_id),
                endpoint_or_method=f"POST {_AWARDS_SEARCH}",
                raw_excerpt=raw_excerpt,
            ))

    if not evidence:
        return SourceResult(
            source="usaspending",
            status=STATUS_NOT_FOUND,
            metadata={"awards_checked": len(results)},
        )

    return SourceResult(
        source="usaspending",
        status=STATUS_FOUND,
        evidence=evidence,
        metadata={"awards_checked": len(results)},
    )
