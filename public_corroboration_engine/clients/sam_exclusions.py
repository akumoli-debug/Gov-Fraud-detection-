"""
SAM.gov Exclusions client.

Checks whether an entity appears on the SAM exclusions list (formerly EPLS).
An active exclusion during an award period is a very strong public-source
risk indicator (grade 4 or higher per the scoring rubric).

Critical logic:
  - Distinguish active exclusions from expired/terminated ones.
  - Check whether any active exclusion overlaps with the award dates under review.
  - Record the exact exclusion type, cause, agency, and effective/termination dates
    for complete provenance.

Requires SAM_API_KEY.  Missing key → skipped_missing_api_key.
Network disabled → skipped_network_disabled.
"""

from __future__ import annotations

import logging
from datetime import date, datetime
from typing import Any, Dict, List, Optional

from public_corroboration_engine.clients.base import (
    EvidenceItem,
    SourceResult,
    STATUS_FOUND,
    STATUS_NOT_FOUND,
    STATUS_SKIPPED_NO_KEY,
    STATUS_SKIPPED_NO_QUERY,
    STATUS_SKIPPED_NETWORK_DISABLED,
    STATUS_API_ERROR,
    NetworkDisabledError,
    fetch_json,
    names_match_exact,
    names_match_contains,
    normalize_name,
    derive_match_confidence,
    utc_now_iso,
)
from public_corroboration_engine.config import get_sam_api_key

log = logging.getLogger(__name__)

_BASE = "https://api.sam.gov/exclusions/v1/search"


def _parse_date(s: Optional[str]) -> Optional[date]:
    if not s:
        return None
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(s[:10], fmt[:10]).date()
        except ValueError:
            continue
    return None


def _exclusion_active_during(
    excl_effective: Optional[str],
    excl_termination: Optional[str],
    award_start: Optional[str],
    award_end: Optional[str],
) -> bool:
    """
    Returns True if the exclusion window overlaps with the award period.
    Conservative: if dates are missing, assume overlap (do not discount).
    """
    eff = _parse_date(excl_effective)
    term = _parse_date(excl_termination)
    astart = _parse_date(award_start)
    aend = _parse_date(award_end)

    if eff is None:
        return True

    if aend is None:
        aend = date.today()

    excl_start = eff
    excl_end = term or date(9999, 12, 31)
    award_window_start = astart or excl_start
    award_window_end = aend

    return excl_start <= award_window_end and excl_end >= award_window_start


def check_exclusions(
    uei: Optional[str] = None,
    cage: Optional[str] = None,
    name: Optional[str] = None,
    award_start: Optional[str] = None,
    award_end: Optional[str] = None,
) -> SourceResult:
    """
    Search SAM exclusions for this entity.

    Priority: UEI > CAGE > name.  UEI/CAGE matches are high-confidence and
    authoritative.  Name-only matches are low-confidence and capped at grade 2
    in the scoring module.

    award_start / award_end are used to detect exclusions that were active
    during a specific award period (grade 4 trigger for high-confidence matches).
    """
    api_key = get_sam_api_key()
    if not api_key:
        return SourceResult(
            source="sam_exclusions",
            status=STATUS_SKIPPED_NO_KEY,
            error="SAM_API_KEY not set; sam_exclusions source skipped",
            incomplete=True,
        )

    if not any([uei, cage, name]):
        return SourceResult(
            source="sam_exclusions",
            status=STATUS_SKIPPED_NO_QUERY,
            error="No identifier provided (UEI, CAGE, or name required)",
            incomplete=True,
        )

    params: Dict[str, Any] = {"api_key": api_key, "limit": 100}
    match_type = "name_only"
    matched_field = "exclusionName"
    query_id = name or ""

    if uei:
        params["ueiSAM"] = uei
        match_type = "exact_uei"
        matched_field = "ueiSAM"
        query_id = uei
    elif cage:
        params["cageCode"] = cage
        match_type = "exact_cage"
        matched_field = "cageCode"
        query_id = cage
    elif name:
        params["exclusionName"] = name

    try:
        data = fetch_json(_BASE, params=params)
    except NetworkDisabledError:
        return SourceResult(
            source="sam_exclusions",
            status=STATUS_SKIPPED_NETWORK_DISABLED,
            error="Network access disabled (CORROBORATION_NETWORK_DISABLED=1)",
            incomplete=True,
        )
    except Exception as exc:
        return SourceResult(
            source="sam_exclusions",
            status=STATUS_API_ERROR,
            error=f"SAM exclusions API failed: {exc}",
            incomplete=True,
        )

    exclusions_data = data.get("exclusionData", []) or []
    if not exclusions_data:
        return SourceResult(source="sam_exclusions", status=STATUS_NOT_FOUND)

    now = utc_now_iso()
    evidence: List[EvidenceItem] = []

    for excl in exclusions_data:
        excl_name = excl.get("exclusionName", "") or ""
        excl_uei = excl.get("ueiSAM", "") or ""
        excl_cage = excl.get("cageCode", "") or ""
        excl_type = excl.get("classificationType", "") or ""
        excl_cause = excl.get("exclusionType", "") or ""
        agency = excl.get("agencyName", "") or ""
        ct_text = excl.get("ctDescription", "") or ""
        effective = excl.get("activationDate", "") or ""
        termination = excl.get("terminationDate", "") or ""
        record_status = excl.get("recordStatus", "") or ""
        excl_address = excl.get("address1", "") or ""
        excl_state = excl.get("stateOrProvinceCode", "") or ""

        # For name-only searches, verify the name actually matches
        if match_type == "name_only" and name:
            if not (names_match_exact(name, excl_name) or names_match_contains(name, excl_name)):
                continue

        is_active = record_status.upper() in ("ACTIVE", "") or not termination or (
            _parse_date(termination) is not None and _parse_date(termination) >= date.today()
        )

        active_during_award = is_active and _exclusion_active_during(
            effective, termination, award_start, award_end
        )

        url = (
            f"https://sam.gov/exclusions?ueiSAM={excl_uei}"
            if excl_uei
            else "https://sam.gov/exclusions"
        )

        status_word = "ACTIVE" if is_active else "EXPIRED/TERMINATED"

        # Determine match confidence
        # For UEI/CAGE matches: high confidence always
        # For name-only: low; we further check state for medium
        has_state = bool(excl_state and name)
        confidence = derive_match_confidence(
            match_type=match_type,
            has_state_match=has_state,
            has_procurement_context=True,  # exclusion records are procurement context
        )

        finding_type = (
            "sam_exclusion_active_during_award" if active_during_award
            else ("sam_exclusion_active" if is_active else "sam_exclusion_historical")
        )

        finding = (
            f"Publicly corroborated procurement-risk indicator: "
            f"SAM.gov exclusion record ({status_word}) for '{excl_name}'. "
            f"Exclusion type: {excl_type}; cause: {excl_cause}; "
            f"excluding agency: {agency}; effective: {effective}; "
            f"termination: {termination or 'none recorded (open-ended)'}. "
            f"CT description: {ct_text!r}."
        )
        if active_during_award:
            finding += (
                " This exclusion appears to have been active during the award period under "
                "review — requires non-public agency review."
            )

        raw_excerpt = (
            f"name={excl_name!r} uei={excl_uei!r} cage={excl_cage!r} "
            f"type={excl_type!r} cause={excl_cause!r} status={status_word!r} "
            f"effective={effective!r} termination={termination!r}"
        )[:500]

        evidence.append(EvidenceItem(
            source="sam_exclusions",
            source_url=url,
            source_retrieved_at=now,
            match_type=match_type,
            finding=finding,
            raw=excl,
            grade=0,
            public_explanation=None,
            # Provenance
            source_status=STATUS_FOUND,
            query_or_identifier=query_id,
            matched_entity_name=excl_name,
            matched_uei=excl_uei or None,
            matched_cage=excl_cage or None,
            matched_address=excl_address or None,
            matched_state=excl_state or None,
            matched_field=matched_field,
            match_confidence=confidence,
            finding_type=finding_type,
            endpoint_or_method=f"GET {_BASE}",
            raw_excerpt=raw_excerpt,
        ))

    if not evidence:
        return SourceResult(source="sam_exclusions", status=STATUS_NOT_FOUND)

    return SourceResult(
        source="sam_exclusions",
        status=STATUS_FOUND,
        evidence=evidence,
        metadata={
            "exclusions_found": len(evidence),
            "award_start_checked": award_start,
            "award_end_checked": award_end,
        },
    )
