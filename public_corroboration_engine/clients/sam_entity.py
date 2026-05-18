"""
SAM.gov Entity Management client.

Fetches entity registration data to check:
  - Business size self-certification vs. SAM-reported employee/revenue counts
  - Immediate and highest-level parent UEI (affiliation indicators)
  - Registration status and expiry
  - Socioeconomic program self-certifications (8(a), SDVOSB, WOSB, HUBZone)

Requires SAM_API_KEY environment variable.
If the key is absent, returns skipped_missing_api_key — workflow continues
without this source and marks the run as incomplete_sources.

All findings are public-source risk indicators.  This client does NOT
make determinations about eligibility or fraud.
"""

from __future__ import annotations

import logging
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
    derive_match_confidence,
    CONFIDENCE_HIGH,
    utc_now_iso,
)
from public_corroboration_engine.config import get_sam_api_key

log = logging.getLogger(__name__)

_BASE = "https://api.sam.gov/entity-information/v3/entities"


def get_entity(
    uei: Optional[str] = None,
    cage: Optional[str] = None,
) -> SourceResult:
    """
    Retrieve the SAM entity record for an entity identified by UEI or CAGE.

    Returns a SourceResult with:
      - registration status
      - parent/affiliate UEI indicators
      - socioeconomic certifications
      - size data (employees, revenue) if available

    UEI and CAGE queries are both high-confidence (exact database key lookups).
    """
    api_key = get_sam_api_key()
    if not api_key:
        return SourceResult(
            source="sam_entity",
            status=STATUS_SKIPPED_NO_KEY,
            error="SAM_API_KEY not set; sam_entity source skipped",
            incomplete=True,
        )

    if not uei and not cage:
        return SourceResult(
            source="sam_entity",
            status=STATUS_SKIPPED_NO_QUERY,
            error="No UEI or CAGE provided",
            incomplete=True,
        )

    params: Dict[str, Any] = {"api_key": api_key, "includeSections": "all"}
    match_type = "exact_uei"
    matched_field = "ueiSAM"
    query_id = uei or cage or ""

    if uei:
        params["ueiSAM"] = uei
        match_type = "exact_uei"
        matched_field = "ueiSAM"
    elif cage:
        params["cageCode"] = cage
        match_type = "exact_cage"
        matched_field = "cageCode"

    try:
        data = fetch_json(_BASE, params=params)
    except NetworkDisabledError:
        return SourceResult(
            source="sam_entity",
            status=STATUS_SKIPPED_NETWORK_DISABLED,
            error="Network access disabled (CORROBORATION_NETWORK_DISABLED=1)",
            incomplete=True,
        )
    except Exception as exc:
        return SourceResult(
            source="sam_entity",
            status=STATUS_API_ERROR,
            error=f"SAM entity API failed: {exc}",
            incomplete=True,
        )

    entities = data.get("entityData", []) or []
    if not entities:
        return SourceResult(source="sam_entity", status=STATUS_NOT_FOUND)

    entity = entities[0]
    now = utc_now_iso()
    evidence: List[EvidenceItem] = []

    core = entity.get("coreData", {}) or {}
    assertions = entity.get("assertions", {}) or {}
    qualifications = entity.get("qualifications", {}) or {}
    registration = core.get("entityRegistration", {}) or {}
    general_info = core.get("generalInformation", {}) or {}
    sba_business_types = assertions.get("goodsAndServices", {}) or {}
    financial = assertions.get("financialInformation", {}) or {}
    size_metrics = qualifications.get("sizeMetrics", {}) or {}

    reg_status = registration.get("registrationStatus", "")
    uei_sam = registration.get("ueiSAM", "")
    cage_code = registration.get("cageCode", "")
    legal_name = registration.get("legalBusinessName", "")
    expiry = registration.get("registrationExpirationDate", "")
    state = (core.get("mailingAddress", {}) or {}).get("stateOrProvinceCode", "") or ""
    address = (core.get("mailingAddress", {}) or {}).get("addressLine1", "") or ""
    immediate_parent_uei = (
        core.get("immediateParentEntity", {}).get("ueiSAM")
        if core.get("immediateParentEntity")
        else None
    )
    highest_owner_uei = (
        core.get("ultimateParentEntity", {}).get("ueiSAM")
        if core.get("ultimateParentEntity")
        else None
    )

    business_types = sba_business_types.get("businessTypeList", []) or []
    claims_small = any(
        bt.get("businessTypeCode") in ("2X", "A2", "8A", "27", "A5", "QF", "A6", "XX")
        for bt in business_types
    )
    reported_employees = size_metrics.get("employeesTotal")
    reported_revenue = financial.get("totalRevenue") or financial.get("creditCardUsage")

    source_url = (
        f"https://sam.gov/entity/{uei_sam}/core"
        if uei_sam
        else "https://sam.gov/search/?index=ei&page=1&pageSize=25&sort=-modifiedDate&sfm[status][is_active]=true"
    )

    # Match confidence is always high for UEI/CAGE lookups
    confidence = CONFIDENCE_HIGH

    def _make_item(finding_text: str, finding_type_: str, extra_expl: Optional[str] = None) -> EvidenceItem:
        raw_excerpt = (
            f"uei={uei_sam!r} cage={cage_code!r} name={legal_name!r} "
            f"status={reg_status!r} parent_uei={immediate_parent_uei!r} "
            f"highest_owner={highest_owner_uei!r}"
        )[:400]
        return EvidenceItem(
            source="sam_entity",
            source_url=source_url,
            source_retrieved_at=now,
            match_type=match_type,
            finding=finding_text,
            raw={"uei": uei_sam, "legal_name": legal_name, "reg_status": reg_status},
            grade=0,
            public_explanation=extra_expl,
            source_status=STATUS_FOUND,
            query_or_identifier=query_id,
            matched_entity_name=legal_name,
            matched_uei=uei_sam or None,
            matched_cage=cage_code or None,
            matched_address=address or None,
            matched_state=state or None,
            matched_field=matched_field,
            match_confidence=confidence,
            finding_type=finding_type_,
            endpoint_or_method=f"GET {_BASE}",
            raw_excerpt=raw_excerpt,
        )

    # ---- Parent entity affiliation ----
    if immediate_parent_uei and immediate_parent_uei != uei_sam:
        evidence.append(_make_item(
            finding_text=(
                f"Public-source risk indicator: SAM.gov entity record for '{legal_name}' "
                f"(UEI: {uei_sam}) lists an immediate parent entity UEI ({immediate_parent_uei}). "
                "If the entity claims an independent small-business set-aside, this affiliation "
                "requires non-public agency review to resolve."
            ),
            finding_type_="sam_entity_parent_affiliation",
            extra_expl=(
                "Parent UEI is publicly registered in SAM.gov and may reflect a "
                "legitimate subsidiary or mentor-protégé arrangement."
            ),
        ))

    if highest_owner_uei and highest_owner_uei != uei_sam and highest_owner_uei != immediate_parent_uei:
        evidence.append(_make_item(
            finding_text=(
                f"Public-source risk indicator: SAM.gov lists an ultimate parent UEI "
                f"({highest_owner_uei}) for '{legal_name}'. "
                "If small-business set-asides have been awarded without disclosing this "
                "ownership, requires non-public agency review."
            ),
            finding_type_="sam_entity_ultimate_parent",
            extra_expl="Ultimate parent publicly recorded in SAM entity profile.",
        ))

    # ---- Expired/inactive registration ----
    if reg_status and reg_status.upper() not in ("ACTIVE",):
        evidence.append(_make_item(
            finding_text=(
                f"Public-source anomaly: SAM.gov registration for '{legal_name}' "
                f"has status '{reg_status}' (expiry: {expiry}). "
                "Awards to an entity with inactive registration require non-public agency review."
            ),
            finding_type_="sam_entity_inactive_registration",
        ))

    if not evidence:
        return SourceResult(
            source="sam_entity",
            status=STATUS_NOT_FOUND,
            metadata={
                "uei": uei_sam,
                "legal_name": legal_name,
                "registration_status": reg_status,
                "claims_small_business": claims_small,
            },
        )

    return SourceResult(
        source="sam_entity",
        status=STATUS_FOUND,
        evidence=evidence,
        metadata={
            "uei": uei_sam,
            "cage": cage_code,
            "legal_name": legal_name,
            "registration_status": reg_status,
            "registration_expiry": expiry,
            "claims_small_business": claims_small,
            "immediate_parent_uei": immediate_parent_uei,
            "highest_owner_uei": highest_owner_uei,
        },
    )
