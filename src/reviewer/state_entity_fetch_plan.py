"""Create state/SAM/entity evidence acquisition targets."""

from __future__ import annotations

import re
from typing import Any

from src.reviewer.latent_signal_extractors import clean_text


STATE_ENTITY_TARGET_FIELDS = [
    "candidate_id",
    "PIID",
    "entity",
    "likely_state",
    "registered_agent",
    "formation_date",
    "good_standing_status",
    "entity_type",
    "state_registry_url",
    "manual_lookup_required",
    "reason_this_matters",
    "download_path",
]

STATE_REGISTRY_URLS = {
    "CA": "https://bizfileonline.sos.ca.gov/search/business",
    "DE": "https://icis.corp.delaware.gov/ecorp/entitysearch/namesearch.aspx",
    "FL": "https://search.sunbiz.org/Inquiry/CorporationSearch/ByName",
    "GA": "https://ecorp.sos.ga.gov/BusinessSearch",
    "MD": "https://egov.maryland.gov/BusinessExpress/EntitySearch",
    "NY": "https://apps.dos.ny.gov/publicInquiry/",
    "TX": "https://mycpa.cpa.state.tx.us/coa/",
    "VA": "https://cis.scc.virginia.gov/EntitySearch/Index",
    "WA": "https://ccfs.sos.wa.gov/",
}


def build_state_entity_targets(candidates: list[dict[str, Any]]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for candidate in candidates:
        state = likely_state(candidate)
        entity = clean_text(candidate.get("entity") or candidate.get("recipient_or_prime"))
        rows.append(
            {
                "candidate_id": clean_text(candidate.get("candidate_id")),
                "PIID": clean_text(candidate.get("PIID") or candidate.get("piid")),
                "entity": entity,
                "likely_state": state,
                "registered_agent": clean_text(candidate.get("registered_agent")),
                "formation_date": clean_text(candidate.get("formation_date") or candidate.get("state_formation_date")),
                "good_standing_status": clean_text(candidate.get("state_status") or candidate.get("state_registration_status")),
                "entity_type": clean_text(candidate.get("state_entity_type") or candidate.get("sam_legal_entity_type") or candidate.get("business_types")),
                "state_registry_url": STATE_REGISTRY_URLS.get(state, ""),
                "manual_lookup_required": "yes",
                "reason_this_matters": reason(candidate),
                "download_path": "data/public_documents/state_entities/",
            }
        )
    return rows


def likely_state(candidate: dict[str, Any]) -> str:
    for key in ("state", "recipient_state_code", "legal_entity_state_code", "business_state", "physical_address_state", "mailing_address_state"):
        state = clean_text(candidate.get(key)).upper()
        if re.fullmatch(r"[A-Z]{2}", state):
            return state
    text = " ".join(clean_text(candidate.get(key)).upper() for key in candidate)
    match = re.search(r"\b(AK|AL|AR|AZ|CA|CO|CT|DC|DE|FL|GA|HI|IA|ID|IL|IN|KS|KY|LA|MA|MD|ME|MI|MN|MO|MS|MT|NC|ND|NE|NH|NJ|NM|NV|NY|OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|VA|VT|WA|WI|WV|WY)\b", text)
    return match.group(1) if match else ""


def reason(candidate: dict[str, Any]) -> str:
    text = clean_text(candidate.get("primary_signals")).lower()
    reasons: list[str] = []
    if "first-ever" in text or "formed" in text or "sam registration" in text:
        reasons.append("freshness/asymmetry context needs entity formation and SAM snapshot confirmation")
    if "state" in text or "sam" in text:
        reasons.append("state/SAM representation details may resolve or confirm a mismatch")
    if "cmra" in text or "residential" in text:
        reasons.append("address classification should be source-backed")
    return "; ".join(reasons) or "state/SAM/entity evidence is missing from loaded core inputs"
