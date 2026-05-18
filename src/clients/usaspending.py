"""USASpending public API helper."""

from __future__ import annotations

import re
from typing import Any

from .common import build_url, offline_record, post_json, utc_now


SOURCE_NAME = "USASpending"
SEARCH_URL = "https://api.usaspending.gov/api/v2/search/spending_by_award/"
CONTRACT_AWARD_TYPES = ["A", "B", "C", "D"]
IDV_AWARD_TYPES = ["IDV_A", "IDV_B", "IDV_B_A", "IDV_B_B", "IDV_B_C", "IDV_C", "IDV_D", "IDV_E"]
FIELDS = [
    "Award ID",
    "Recipient Name",
    "Recipient UEI",
    "Award Amount",
    "Awarding Agency",
    "Awarding Sub Agency",
    "Start Date",
    "End Date",
    "Description",
    "Contract Award Type",
    "generated_internal_id",
]


def normalize_identifier(value: Any) -> str:
    return str(value or "").strip().strip('"').upper()


def normalize_entity_name(value: Any) -> str:
    text = str(value or "").upper().replace("&", " AND ")
    return re.sub(r"[^A-Z0-9]+", " ", text).strip()


def get_field(item: dict[str, Any], candidates: list[str]) -> str:
    for key in candidates:
        value = item.get(key)
        if value not in (None, ""):
            return str(value)
    return ""


def award_context_present(item: dict[str, Any]) -> bool:
    return bool(
        get_field(item, ["Award ID", "award_id", "generated_internal_id", "generated_unique_award_id"])
        or get_field(item, ["Award Amount", "award_amount", "total_obligation"])
        or get_field(item, ["Awarding Agency", "awarding_agency"])
    )


def build_payload(query: str, query_type: str) -> dict[str, Any]:
    award_types = IDV_AWARD_TYPES if query_type == "award" and normalize_identifier(query).startswith("CONT_IDV") else CONTRACT_AWARD_TYPES
    filters: dict[str, Any] = {"award_type_codes": award_types}
    if query_type == "award":
        filters["award_ids"] = [f'"{query}"']
    else:
        filters["recipient_search_text"] = [query]
    return {
        "subawards": False,
        "filters": filters,
        "fields": FIELDS,
        "page": 1,
        "limit": 5,
        "sort": "Award Amount",
        "order": "desc",
    }


def display_url(query: str, query_type: str) -> str:
    if query_type == "award":
        return build_url("https://www.usaspending.gov/search/", {"award_ids": query})
    return build_url("https://www.usaspending.gov/search/", {"recipient_search_text": query})


def result_url(item: dict[str, Any], fallback_query: str, query_type: str) -> str:
    generated_id = get_field(item, ["generated_internal_id", "generated_unique_award_id", "Generated Internal ID"])
    if generated_id:
        return f"https://www.usaspending.gov/award/{generated_id}/"
    return display_url(fallback_query, query_type)


def result_match(item: dict[str, Any], query: str, query_type: str, entity_name: str, uei: str, ambiguous_name_search: bool) -> tuple[bool, str, str, str, str, str, str]:
    recipient_name = get_field(item, ["Recipient Name", "recipient_name"])
    recipient_uei = get_field(item, ["Recipient UEI", "recipient_uei", "uei", "generated_unique_award_id_uei"])
    award_id = get_field(item, ["Award ID", "award_id"])
    generated_id = get_field(item, ["generated_internal_id", "generated_unique_award_id"])

    if uei and recipient_uei and normalize_identifier(uei) == normalize_identifier(recipient_uei):
        return (
            True,
            "high",
            "award_history",
            "uei_exact",
            "award_history_only",
            "low",
            "USASpending recipient UEI exactly matched the candidate identity. This corroborates identity or general award history, not the contract-data anomaly by itself.",
        )

    if query_type == "award":
        expected = normalize_identifier(query)
        if expected and expected in {normalize_identifier(award_id), normalize_identifier(generated_id)}:
            return (
                True,
                "high",
                "award_history",
                "award_id_exact",
                "award_specific",
                "high",
                "USASpending award identifier exactly matched the candidate award identifier; analyst review should compare the source award context to the flagged anomaly.",
            )

    expected_name = normalize_entity_name(entity_name or query)
    if (
        query_type == "name"
        and expected_name
        and recipient_name
        and normalize_entity_name(recipient_name) == expected_name
        and award_context_present(item)
        and not ambiguous_name_search
    ):
        return (
            True,
            "medium",
            "entity_award_profile",
            "normalized_name_with_award_context",
            "award_history_only",
            "low",
            "USASpending returned a strong normalized recipient-name match with award context. This corroborates identity or general award history, not the contract-data anomaly by itself.",
        )

    return (
        False,
        "low",
        "ambiguous_match",
        "ambiguous_name" if query_type == "name" else "no_match",
        "ambiguous",
        "none",
        "USASpending result did not meet exact UEI, exact award identifier, or unambiguous strong-name matching rules.",
    )


def no_result_record(query: str, url: str, status: str = "checked", notes: str = "No USASpending result returned for the candidate identity query.") -> dict[str, Any]:
    return {
        "source": SOURCE_NAME,
        "source_name": SOURCE_NAME,
        "query": query,
        "url": url,
        "status": status,
        "matched": False,
        "confidence": "none",
        "evidence_type": "no_match",
        "match_basis": "no_match",
        "corroboration_scope": "none",
        "tier_relevance": "none",
        "evidence_origin": "external_checked_source",
        "title": "",
        "snippet": "",
        "retrieved_at": utc_now(),
        "raw_reference": "",
        "notes": notes,
    }


def request_error_record(query: str, url: str, status: str, error: str) -> dict[str, Any]:
    return {
        "source": SOURCE_NAME,
        "source_name": SOURCE_NAME,
        "query": query,
        "url": url,
        "status": status or "request_error",
        "matched": False,
        "confidence": "none",
        "evidence_type": "request_error",
        "match_basis": "no_match",
        "corroboration_scope": "none",
        "tier_relevance": "none",
        "evidence_origin": "external_checked_source",
        "title": "",
        "snippet": "",
        "retrieved_at": utc_now(),
        "raw_reference": "",
        "notes": error or "USASpending request failed; no public-source match was validated.",
    }


def search_award_or_recipient(award_id: str = "", entity_name: str = "", uei: str = "", offline: bool = False) -> list[dict[str, Any]]:
    query_type = "award" if award_id else "uei" if uei else "name"
    query = award_id or uei or entity_name
    url = display_url(query, query_type)
    if offline:
        record = offline_record(SOURCE_NAME, query, url, "award_history")
        record["source"] = SOURCE_NAME
        record["evidence_origin"] = "search_url_only"
        return [record]
    if not query:
        return [no_result_record(query, url, notes="No USAspending query value was available for this candidate identity.")]

    status, payload, error = post_json(SEARCH_URL, build_payload(query, query_type))
    if status != "checked":
        return [request_error_record(query, url, status, error)]

    results = payload.get("results", []) if isinstance(payload, dict) else []
    if not results:
        return [no_result_record(query, url)]

    exact_name = normalize_entity_name(entity_name or query)
    normalized_recipient_names = {
        normalize_entity_name(get_field(item, ["Recipient Name", "recipient_name"]))
        for item in results
        if get_field(item, ["Recipient Name", "recipient_name"])
    }
    ambiguous_name_search = query_type == "name" and (
        len(results) > 1 and (len(normalized_recipient_names) > 1 or exact_name not in normalized_recipient_names)
    )

    evidence: list[dict[str, Any]] = []
    for item in results[:3]:
        recipient_name = get_field(item, ["Recipient Name", "recipient_name"])
        recipient_uei = get_field(item, ["Recipient UEI", "recipient_uei", "uei"])
        award = get_field(item, ["Award ID", "award_id"])
        amount = get_field(item, ["Award Amount", "award_amount", "total_obligation"])
        agency = get_field(item, ["Awarding Agency", "awarding_agency"])
        start_date = get_field(item, ["Start Date", "start_date", "period_of_performance_start_date"])
        end_date = get_field(item, ["End Date", "end_date", "period_of_performance_current_end_date"])
        matched, confidence, evidence_type, match_basis, corroboration_scope, tier_relevance, notes = result_match(item, query, query_type, entity_name, uei, ambiguous_name_search)
        title = " | ".join(part for part in [recipient_name, award] if part) or query
        evidence.append(
            {
                "source": SOURCE_NAME,
                "source_name": SOURCE_NAME,
                "query": query,
                "url": result_url(item, query, query_type),
                "status": status,
                "matched": matched,
                "confidence": confidence if matched else "low",
                "evidence_type": evidence_type if matched else "ambiguous_match",
                "match_basis": match_basis,
                "corroboration_scope": corroboration_scope,
                "tier_relevance": tier_relevance,
                "evidence_origin": "external_checked_source",
                "title": title,
                "snippet": f"Award amount: {amount}; Agency: {agency}; Period: {start_date} to {end_date}; Recipient UEI: {recipient_uei}",
                "retrieved_at": utc_now(),
                "raw_reference": award or get_field(item, ["generated_internal_id", "generated_unique_award_id"]),
                "notes": notes,
            }
        )
    return evidence
