#!/usr/bin/env python3
"""Run public-source corroboration triage for selected worklist candidates.

This workflow produces analyst-review leads only. It does not accuse entities of
wrongdoing, and it does not treat public-source snippets as proof of any claim.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.clients import address_check, courtlistener, gao, opencorporates, oversight, sam_entity, usaspending, wayback, web_search


PRIORITY_COLUMNS = [
    "priority_score",
    "total_score",
    "corroboration_priority_score",
    "score",
    "anomaly_score",
    "risk_score",
]

OUTPUT_COLUMNS = [
    "corroboration_checked",
    "corroboration_sources_checked",
    "corroboration_sources_with_matches",
    "sam_status",
    "usaspending_status",
    "opencorporates_status",
    "courtlistener_status",
    "gao_status",
    "oversight_status",
    "website_status",
    "wayback_status",
    "address_check_status",
    "public_records_confirm",
    "public_records_do_not_confirm",
    "identity_corroborated",
    "anomaly_relevant_corroboration_found",
    "benign_explanation_supported",
    "strongest_corroboration_scope",
    "strongest_tier_relevance",
    "possible_innocent_explanations",
    "innocent_explanations_tested",
    "unresolved_questions",
    "tier_before",
    "tier_after_suggested",
    "tier_change_rationale",
    "analyst_review_required",
]

SOURCE_STATUS_COLUMNS = {
    "SAM.gov": "sam_status",
    "USASpending": "usaspending_status",
    "OpenCorporates": "opencorporates_status",
    "CourtListener": "courtlistener_status",
    "GAO": "gao_status",
    "Oversight.gov": "oversight_status",
    "Web search": "website_status",
    "Internet Archive Wayback": "wayback_status",
    "Address check": "address_check_status",
}

INDEPENDENT_CORROBORATION_TYPES = {
    "entity_registration",
    "award_history",
    "address_match",
    "corporate_registry",
    "litigation_or_court_record",
    "bid_protest",
    "oversight_report",
    "web_presence",
    "archived_web_presence",
    "adverse_media",
}

TIER_TWO_CORROBORATION_TYPES = {
    "entity_registration",
    "award_history",
    "address_match",
    "corporate_registry",
    "litigation_or_court_record",
    "bid_protest",
    "oversight_report",
}

TIER_TWO_CORROBORATION_SCOPES = {"award_specific", "relationship_specific", "anomaly_relevant"}
IDENTITY_CORROBORATION_SCOPES = {"identity_only", "award_history_only"}
BENIGN_EXPLANATION_SCOPE = "benign_explanation_support"
TIER_RELEVANCE_ORDER = {"none": 0, "low": 1, "medium": 2, "high": 3}
CORROBORATION_SCOPE_ORDER = {
    "none": 0,
    "ambiguous": 1,
    "identity_only": 2,
    "award_history_only": 3,
    "benign_explanation_support": 4,
    "award_specific": 5,
    "relationship_specific": 6,
    "anomaly_relevant": 7,
}

POSSIBLE_INNOCENT_EXPLANATIONS = [
    "USASpending data-entry issue",
    "entity name normalization issue",
    "parent/subsidiary relationship",
    "legitimate subcontracting / pass-through structure",
    "incumbent or specialized vendor",
    "urgent procurement or disaster-response context",
    "small-business certification timing difference",
    "address is a registered agent / shared office / virtual office",
    "award modification or IDV structure explains values",
    "missing public web presence because vendor is small/private/government-focused",
]

ADVERSE_MEDIA_TERMS = ["audit", "lawsuit", "protest", "debarred", "suspension", "investigation", "OIG", "GAO"]


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run public corroboration triage for top worklist candidates.")
    parser.add_argument("--worklist", default="outputs/public_corroboration_worklist.csv")
    parser.add_argument("--output-dir", default="outputs")
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--min-score", type=float, default=None)
    parser.add_argument("--cache-dir", default=".cache/public_corroboration")
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--sleep-seconds", type=float, default=0.5)
    parser.add_argument("--memo-dir", default=None)
    return parser.parse_args()


def read_worklist(path: Path) -> pd.DataFrame:
    if not path.exists():
        raise FileNotFoundError(f"Missing worklist: {path}")
    return pd.read_csv(path, dtype="string", keep_default_na=False)


def select_candidates(df: pd.DataFrame, limit: int, min_score: float | None) -> tuple[pd.DataFrame, str | None]:
    score_col = next((col for col in PRIORITY_COLUMNS if col in df.columns), None)
    working = df.copy()
    if score_col:
        numeric_score = pd.to_numeric(working[score_col], errors="coerce")
        if min_score is not None:
            working = working[numeric_score.fillna(float("-inf")) >= min_score].copy()
            numeric_score = pd.to_numeric(working[score_col], errors="coerce")
        working["_priority_sort_score"] = numeric_score
        working = working.sort_values("_priority_sort_score", ascending=False, kind="mergesort").drop(columns=["_priority_sort_score"])
    elif min_score is not None:
        print("WARNING: --min-score ignored because no priority score column was found.")
    if not score_col:
        print("WARNING: no priority score column found; preserving file order.")
    return working.head(max(limit, 0)).copy(), score_col


def empty_to_none(value: Any) -> str | None:
    if value is None or pd.isna(value):
        return None
    text = str(value).strip()
    return text if text and text.lower() not in {"nan", "none", "<na>"} else None


def get_first(row: pd.Series, candidates: list[str]) -> str | None:
    for col in candidates:
        if col in row.index:
            value = empty_to_none(row.get(col))
            if value:
                return value
    return None


def stable_candidate_id(row: pd.Series) -> str:
    parts = [
        get_first(row, ["candidate_id", "id"]),
        get_first(row, ["entity_uei", "recipient_uei", "subawardee_uei", "prime_awardee_uei"]),
        get_first(row, ["entity_name", "recipient_name", "subawardee_name", "prime_awardee_name"]),
        get_first(row, ["award_id", "award_key", "prime_award_unique_key", "contract_award_unique_key"]),
    ]
    existing = parts[0]
    if existing:
        return existing
    raw = "|".join(part or "" for part in parts[1:])
    return f"candidate-{hashlib.sha1(raw.encode('utf-8')).hexdigest()[:12]}"


def split_relationship_label(entity_name: str | None) -> tuple[str | None, str | None]:
    if not entity_name or "->" not in entity_name:
        return None, None
    left, right = entity_name.split("->", 1)
    return empty_to_none(left), empty_to_none(right)


def unique_nonempty(values: list[str | None]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        clean = empty_to_none(value)
        if clean and clean not in seen:
            seen.add(clean)
            result.append(clean)
    return result


def split_identifier_values(value: str | None) -> list[str]:
    if not value:
        return []
    parts = re.split(r"[;,]\s*", value)
    return [part.strip() for part in parts if part.strip()]


def parse_candidate_identity(row: pd.Series) -> dict[str, Any]:
    raw_entity_name = get_first(row, ["entity_name", "normalized_entity_name"])
    label_prime_name, label_sub_name = split_relationship_label(raw_entity_name)
    candidate_type = (get_first(row, ["candidate_type", "type", "entity_type"]) or "").strip().lower()
    is_relationship = candidate_type == "relationship" or bool(label_prime_name and label_sub_name)

    prime_name = (
        get_first(row, ["prime_entity_name", "prime_awardee_name", "prime_recipient_name", "prime_awardee_legal_business_name"])
        or label_prime_name
    )
    sub_name = (
        get_first(row, ["subawardee_entity_name", "subawardee_name", "subrecipient_name", "subaward_recipient_name", "subawardee_legal_business_name"])
        or label_sub_name
    )
    recipient_name = get_first(row, ["recipient_name", "awardee_or_recipient_legal_business_name"])
    entity_name = raw_entity_name or sub_name or recipient_name or prime_name
    entity_uei = get_first(
        row,
        [
            "entity_uei",
            "recipient_uei",
            "awardee_or_recipient_uei",
            "subawardee_uei",
            "subrecipient_uei",
            "prime_awardee_uei",
        ],
    )
    prime_uei = get_first(
        row,
        [
            "prime_uei",
            "prime_entity_uei",
            "prime_awardee_uei",
            "prime_recipient_uei",
            "prime_awardee_or_recipient_uei",
            "normalized_prime_awardee_uei",
        ],
    )
    subawardee_uei = get_first(
        row,
        [
            "subawardee_uei",
            "subawardee_entity_uei",
            "subrecipient_uei",
            "subaward_recipient_uei",
            "normalized_subawardee_uei",
        ],
    )
    if is_relationship and not subawardee_uei:
        subawardee_uei = entity_uei
    if not is_relationship and not prime_uei and candidate_type == "prime":
        prime_uei = entity_uei

    award_identifier_columns = [
        "award_id",
        "award_key",
        "prime_award_unique_key",
        "contract_award_unique_key",
        "generated_unique_award_id",
        "subaward_unique_key",
        "subaward_id",
        "subaward_number",
        "prime_award_piid",
        "parent_award_id",
        "parent_award_piid",
    ]
    award_identifiers = unique_nonempty(
        identifier
        for col in award_identifier_columns
        for identifier in split_identifier_values(get_first(row, [col]) if col in row.index else None)
    )
    award_id = award_identifiers[0] if award_identifiers else None

    address_fields = {
        "recipient_address_line_1": get_first(row, ["recipient_address_line_1", "address_line_1", "legal_business_address_line_1"]),
        "recipient_address_line_2": get_first(row, ["recipient_address_line_2", "address_line_2", "legal_business_address_line_2"]),
        "recipient_city_name": get_first(row, ["recipient_city_name", "city", "legal_business_city_name"]),
        "recipient_state_code": get_first(row, ["recipient_state_code", "state", "legal_business_state_code"]),
        "recipient_zip_4_code": get_first(row, ["recipient_zip_4_code", "zip", "zip_code", "legal_business_zip_4"]),
        "prime_address": get_first(row, ["prime_address", "prime_normalized_address", "prime_awardee_address"]),
        "subawardee_address": get_first(row, ["subawardee_address", "subawardee_normalized_address", "subrecipient_address"]),
    }
    address_parts = [
        address_fields["recipient_address_line_1"],
        address_fields["recipient_address_line_2"],
        address_fields["recipient_city_name"],
        address_fields["recipient_state_code"],
        address_fields["recipient_zip_4_code"],
    ]
    address = ", ".join(part for part in address_parts if part)
    flags = get_first(row, ["flags_fired", "flag_groups_hit", "why_flagged_plain_english", "why_surfaced", "finding_reason"])
    existing_tier = get_first(row, ["current_tier", "confidence_tier_after_review", "tier"])
    relationship_label = None
    if is_relationship:
        relationship_label = raw_entity_name if raw_entity_name and "->" in raw_entity_name else " -> ".join(part for part in [prime_name, sub_name] if part)

    return {
        "candidate_id": stable_candidate_id(row),
        "candidate_type": candidate_type or ("relationship" if is_relationship else "unknown"),
        "relationship_label": relationship_label,
        "entity_name": entity_name,
        "entity_uei": entity_uei,
        "recipient_name": recipient_name,
        "prime_entity_name": prime_name,
        "subawardee_entity_name": sub_name,
        "primary_entity_name": sub_name if is_relationship and sub_name else entity_name,
        "secondary_entity_name": prime_name if is_relationship and sub_name else None,
        "prime_uei": prime_uei,
        "subawardee_uei": subawardee_uei,
        "award_id": award_id,
        "award_identifiers": award_identifiers,
        "address": address or None,
        "address_fields": {key: value for key, value in address_fields.items() if value},
        "anomaly_categories": get_first(row, ["flag_groups_hit", "anomaly_categories", "category"]),
        "anomaly_flags": flags,
        "existing_tier": existing_tier,
    }


def extract_identity(row: pd.Series) -> dict[str, Any]:
    return parse_candidate_identity(row)


def normalize_address(address: str | None) -> str:
    if not address:
        return ""
    return re.sub(r"[^A-Z0-9]+", " ", address.upper()).strip()


def evidence_with_candidate(
    identity: dict[str, Any],
    evidence: list[dict[str, Any]],
    subject_role: str = "unknown",
    subject_name: str = "",
    subject_uei: str = "",
) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    fields = [
        "candidate_id",
        "source_name",
        "query",
        "url",
        "status",
        "matched",
        "confidence",
        "evidence_type",
        "title",
        "snippet",
        "retrieved_at",
        "raw_reference",
        "notes",
        "subject_role",
        "subject_name",
        "subject_uei",
        "relationship_label",
        "match_basis",
        "corroboration_scope",
        "tier_relevance",
    ]
    for item in evidence:
        record = {field: item.get(field, "") for field in fields}
        record["candidate_id"] = identity["candidate_id"]
        record["matched"] = bool(record["matched"])
        record["subject_role"] = item.get("subject_role") or subject_role or "unknown"
        record["subject_name"] = item.get("subject_name") or subject_name or ""
        record["subject_uei"] = item.get("subject_uei") or subject_uei or ""
        record["relationship_label"] = item.get("relationship_label") or identity.get("relationship_label") or ""
        record["match_basis"] = item.get("match_basis") or ("no_match" if not record["matched"] else "unknown")
        record["corroboration_scope"] = item.get("corroboration_scope") or ("none" if not record["matched"] else "identity_only")
        record["tier_relevance"] = item.get("tier_relevance") or ("none" if not record["matched"] else "low")
        normalized.append(record)
    return normalized


def identity_subjects(identity: dict[str, Any]) -> list[dict[str, str]]:
    if identity.get("candidate_type") == "relationship" or identity.get("relationship_label"):
        return [
            {
                "subject_role": "prime",
                "subject_name": identity.get("prime_entity_name") or "",
                "subject_uei": identity.get("prime_uei") or "",
            },
            {
                "subject_role": "subawardee",
                "subject_name": identity.get("subawardee_entity_name") or "",
                "subject_uei": identity.get("subawardee_uei") or "",
            },
        ]
    role = identity.get("candidate_type") if identity.get("candidate_type") in {"prime", "subawardee"} else "unknown"
    return [
        {
            "subject_role": role,
            "subject_name": identity.get("primary_entity_name") or identity.get("entity_name") or "",
            "subject_uei": identity.get("entity_uei") or "",
        }
    ]


def usable_subjects(identity: dict[str, Any]) -> list[dict[str, str]]:
    subjects = []
    seen: set[tuple[str, str, str]] = set()
    for subject in identity_subjects(identity):
        name = subject.get("subject_name", "")
        uei = subject.get("subject_uei", "")
        if not name and not uei:
            continue
        key = (subject.get("subject_role", ""), name.upper(), uei.upper())
        if key not in seen:
            seen.add(key)
            subjects.append(subject)
    return subjects


def collect_evidence(identity: dict[str, Any], address_reuse_count: int, offline: bool, sleep_seconds: float) -> tuple[list[dict[str, Any]], str]:
    subjects = usable_subjects(identity)
    primary_subject = subjects[0] if subjects else {"subject_role": "unknown", "subject_name": identity.get("entity_name") or "", "subject_uei": identity.get("entity_uei") or ""}
    award_identifiers = identity.get("award_identifiers") or ([identity.get("award_id")] if identity.get("award_id") else [])
    address = identity.get("address") or ""
    all_evidence: list[dict[str, Any]] = []
    non_usaspending_offline = True

    source_batches: list[tuple[list[dict[str, Any]], str, str, str]] = []
    for subject in subjects:
        role = subject.get("subject_role", "unknown")
        name = subject.get("subject_name", "")
        uei = subject.get("subject_uei", "")
        if name or uei:
            source_batches.append((sam_entity.search_entity(entity_name=name, uei=uei, offline=offline or non_usaspending_offline), role, name, uei))
            source_batches.append((usaspending.search_award_or_recipient(entity_name=name, uei=uei, offline=offline), role, name, uei))
        if name:
            source_batches.append((opencorporates.search_company(entity_name=name, offline=offline or non_usaspending_offline), role, name, uei))
            source_batches.append((courtlistener.search_mentions(entity_name=name, offline=offline or non_usaspending_offline), role, name, uei))
            source_batches.append((gao.search_bid_protests(entity_name=name, offline=offline or non_usaspending_offline), role, name, uei))
            source_batches.append((oversight.search_reports(entity_name=name, offline=offline or non_usaspending_offline), role, name, uei))
            source_batches.append((web_search.search(f'"{name}" official website capabilities NAICS PSC', evidence_type="web_presence", offline=offline or non_usaspending_offline), role, name, uei))

    for award_id in award_identifiers:
        source_batches.append((usaspending.search_award_or_recipient(award_id=award_id, offline=offline), "award", award_id, ""))
        source_batches.append((gao.search_bid_protests(award_id=award_id, offline=offline or non_usaspending_offline), "award", award_id, ""))

    source_batches.append((address_check.geocode_address(address, offline=offline or non_usaspending_offline), "address", address, ""))
    if offline:
        source_batches.append(
            (
                [
                    {
                        "source_name": "Address check",
                        "query": address,
                        "url": "",
                        "status": "offline_search_url_generated",
                        "matched": False,
                        "confidence": "none",
                        "evidence_type": "address_reuse",
                        "title": "",
                        "snippet": "",
                        "retrieved_at": utc_now(),
                        "raw_reference": "",
                        "notes": "Offline mode did not validate address reuse; address requires manual validation.",
                    }
                ],
                "address",
                address,
                "",
            )
        )
    else:
        source_batches.append(([address_check.address_reuse_record(address, address_reuse_count)], "address", address, ""))
    website_evidence = [item for batch, _role, _name, _uei in source_batches for item in batch if item.get("source_name") == "Web search" and item.get("evidence_type") == "web_presence"]
    official_domain = "" if offline else web_search.possible_domain(website_evidence)
    source_batches.append((wayback.check_domain(official_domain, offline=offline or non_usaspending_offline), "unknown", official_domain, ""))

    for term in ADVERSE_MEDIA_TERMS:
        for subject in subjects or [primary_subject]:
            name = subject.get("subject_name", "")
            if name:
                source_batches.append(
                    (
                        web_search.search(f'"{name}" {term}', evidence_type="adverse_media", offline=offline or non_usaspending_offline),
                        subject.get("subject_role", "unknown"),
                        name,
                        subject.get("subject_uei", ""),
                    )
                )

    for batch, subject_role, subject_name, subject_uei in source_batches:
        all_evidence.extend(evidence_with_candidate(identity, batch, subject_role, subject_name, subject_uei))
        live_usaspending_batch = any(item.get("source_name") == "USASpending" and item.get("status") != "offline_search_url_generated" for item in batch)
        if not offline and sleep_seconds > 0 and live_usaspending_batch:
            time.sleep(sleep_seconds)
    return all_evidence, official_domain


def source_status(evidence: list[dict[str, Any]], source_name: str) -> str:
    items = [item for item in evidence if item.get("source_name") == source_name]
    if not items:
        return "not_checked"
    if any(item.get("matched") for item in items):
        return "matched"
    statuses = [str(item.get("status", "")) for item in items if item.get("status")]
    if any(status == "not_checked_missing_api_key" for status in statuses):
        return "not_checked_missing_api_key"
    if any(status == "offline_search_url_generated" for status in statuses):
        return "offline_search_url_generated"
    if any(status.startswith("network_error") for status in statuses):
        return "network_error"
    if any(item.get("evidence_type") == "ambiguous_match" for item in items):
        return "ambiguous_match"
    return statuses[0] if statuses else "checked_no_match"


def matching_public_evidence(evidence: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        item
        for item in evidence
        if item.get("matched")
        and item.get("corroboration_scope") in TIER_TWO_CORROBORATION_SCOPES
        and item.get("status") != "checked_local_worklist"
    ]


def evidence_corroboration_analysis(evidence: list[dict[str, Any]]) -> dict[str, Any]:
    matched = [item for item in evidence if item.get("matched")]
    tier_qualifying = matching_public_evidence(evidence)
    identity_items = [
        item
        for item in matched
        if item.get("corroboration_scope") in IDENTITY_CORROBORATION_SCOPES
        or item.get("match_basis") in {"uei_exact", "normalized_name_with_award_context"}
    ]
    benign_items = [item for item in matched if item.get("corroboration_scope") == BENIGN_EXPLANATION_SCOPE]
    strongest_relevance = "none"
    strongest_scope = "none"
    for item in matched:
        relevance = str(item.get("tier_relevance") or "none")
        scope = str(item.get("corroboration_scope") or "none")
        if TIER_RELEVANCE_ORDER.get(relevance, 0) > TIER_RELEVANCE_ORDER.get(strongest_relevance, 0):
            strongest_relevance = relevance
        if CORROBORATION_SCOPE_ORDER.get(scope, 0) > CORROBORATION_SCOPE_ORDER.get(strongest_scope, 0):
            strongest_scope = scope
    return {
        "identity_corroborated": bool(identity_items),
        "anomaly_relevant_corroboration_found": bool(tier_qualifying),
        "benign_explanation_supported": bool(benign_items),
        "strongest_corroboration_scope": strongest_scope,
        "strongest_tier_relevance": strongest_relevance,
        "tier_qualifying_evidence": tier_qualifying,
        "identity_evidence": identity_items,
        "benign_evidence": benign_items,
    }


def summarize_confirmations(evidence: list[dict[str, Any]]) -> tuple[list[str], list[str]]:
    confirms: list[str] = []
    not_confirms: list[str] = []
    for item in evidence:
        source = item.get("source_name", "Source")
        etype = item.get("evidence_type", "")
        title = item.get("title") or item.get("raw_reference") or item.get("url") or "result"
        if item.get("matched") and item.get("corroboration_scope") in TIER_TWO_CORROBORATION_SCOPES:
            confirms.append(f"{source}: {etype.replace('_', ' ')} lead ({title}; scope={item.get('corroboration_scope')})")
        elif item.get("matched") and item.get("corroboration_scope") in IDENTITY_CORROBORATION_SCOPES:
            confirms.append(f"{source}: identity or general award-history lead ({title}; anomaly relevance unresolved)")
        elif item.get("matched") and item.get("corroboration_scope") == BENIGN_EXPLANATION_SCOPE:
            confirms.append(f"{source}: possible benign-explanation support ({title})")
        elif etype in {"no_match", "missing_api_key", "ambiguous_match"} or not item.get("matched"):
            not_confirms.append(f"{source}: {item.get('status', 'not checked')} ({item.get('notes', 'requires validation')})")
    return unique_preserve(confirms), unique_preserve(not_confirms)


def unique_preserve(values: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if value not in seen:
            seen.add(value)
            result.append(value)
    return result


def explanation_tests(evidence: list[dict[str, Any]]) -> list[dict[str, Any]]:
    source_types = defaultdict(list)
    for item in evidence:
        source_types[item.get("evidence_type", "")].append(item)
    tests: list[dict[str, Any]] = []
    for explanation in POSSIBLE_INNOCENT_EXPLANATIONS:
        checked_items: list[dict[str, Any]] = []
        supporting: list[str] = []
        contradicting: list[str] = []
        if "USASpending" in explanation or "award modification" in explanation:
            checked_items = source_types.get("award_history", []) + source_types.get("no_match", [])
            if any(item.get("source_name") == "USASpending" and item.get("matched") for item in checked_items):
                supporting.append("USASpending award-history context was located.")
        elif "name normalization" in explanation or "parent/subsidiary" in explanation:
            checked_items = source_types.get("entity_registration", []) + source_types.get("corporate_registry", [])
            if any(item.get("matched") for item in checked_items):
                supporting.append("Entity or corporate registry context was located.")
        elif "subcontracting" in explanation or "specialized vendor" in explanation or "urgent procurement" in explanation:
            checked_items = source_types.get("award_history", []) + source_types.get("web_presence", [])
            if any(item.get("evidence_type") == "web_presence" and item.get("matched") for item in checked_items):
                supporting.append("Website or search context may describe capabilities.")
        elif "certification" in explanation:
            checked_items = source_types.get("entity_registration", [])
            if any(item.get("matched") for item in checked_items):
                supporting.append("SAM.gov context was located for certification follow-up.")
        elif "address" in explanation:
            checked_items = source_types.get("address_match", []) + source_types.get("address_reuse", [])
            if any(item.get("matched") for item in checked_items):
                supporting.append("Address context or reuse was identified.")
        elif "web presence" in explanation:
            checked_items = source_types.get("web_presence", []) + source_types.get("archived_web_presence", [])
            if any(item.get("matched") for item in checked_items):
                contradicting.append("A web-presence lead was identified.")
            elif checked_items:
                supporting.append("No validated public web-presence match was found by configured sources.")
        tested = bool(checked_items)
        tests.append(
            {
                "explanation": explanation,
                "tested": tested,
                "supporting_evidence": "; ".join(supporting),
                "contradicting_evidence": "; ".join(contradicting),
                "unresolved": True,
            }
        )
    return tests


def suggest_tier(evidence: list[dict[str, Any]]) -> tuple[str, str]:
    analysis = evidence_corroboration_analysis(evidence)
    if analysis["tier_qualifying_evidence"]:
        return (
            "Tier 2 - public-source corroboration found, requires analyst review",
            "At least one matched public-source lead is specific to the award, relationship, or anomaly. This remains an analyst-review lead, not a final finding.",
        )
    if analysis["identity_corroborated"]:
        return (
            "Tier 3 - identity corroborated; anomaly unresolved",
            "Public-source records corroborate identity or general award history, but no matched source yet corroborates the specific flagged award, relationship, or contract-data anomaly.",
        )
    return (
        "Tier 3 - contract-data candidate only",
        "No independent public-source match was validated by configured sources; missing, ambiguous, offline, or unvalidated results keep the candidate at Tier 3.",
    )


def unresolved_questions(identity: dict[str, Any], evidence: list[dict[str, Any]]) -> list[str]:
    questions = [
        "Validate the original contract and subaward records against source systems.",
        "Confirm whether entity names, UEIs, addresses, and award identifiers refer to the same public-record entity.",
    ]
    if not matching_public_evidence(evidence):
        questions.append("Collect independent public records before considering any tier change.")
    if not identity.get("address"):
        questions.append("Address validation could not be performed because no address was available in the worklist row.")
    if any(item.get("status") == "not_checked_missing_api_key" for item in evidence):
        questions.append("Configure missing API keys or perform manual source checks for skipped sources.")
    return questions


def format_list(values: list[str], empty: str) -> str:
    return "; ".join(values) if values else empty


def safe_filename(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", value).strip("_")
    return cleaned[:160] or "candidate"


def markdown_table(rows: list[list[str]]) -> str:
    if not rows:
        return "| Source | Subject | Query | Result | URL/reference | Confidence | Notes |\n|---|---|---|---|---|---|---|\n"
    lines = ["| Source | Subject | Query | Result | URL/reference | Confidence | Notes |", "|---|---|---|---|---|---|---|"]
    for row in rows:
        escaped = [str(cell).replace("|", "\\|").replace("\n", " ") for cell in row]
        lines.append("| " + " | ".join(escaped) + " |")
    return "\n".join(lines) + "\n"


def yes_no(value: bool) -> str:
    return "Yes" if value else "No"


def write_memo(path: Path, identity: dict[str, Any], evidence: list[dict[str, Any]], confirms: list[str], not_confirms: list[str], tests: list[dict[str, Any]], tier_after: str, tier_rationale: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    table_rows = [
        [
            item.get("source_name", ""),
            " - ".join(part for part in [item.get("subject_role", ""), item.get("subject_name", "")] if part),
            item.get("query", ""),
            "matched" if item.get("matched") else item.get("status", ""),
            item.get("url") or item.get("raw_reference", ""),
            item.get("confidence", ""),
            item.get("notes", ""),
        ]
        for item in evidence
    ]
    test_rows = [
        [
            item["explanation"],
            "checked" if item["tested"] else "not checked by configured source",
            "; ".join(part for part in [item["supporting_evidence"], item["contradicting_evidence"]] if part) or "unresolved",
            "Yes" if item["unresolved"] else "No",
        ]
        for item in tests
    ]
    candidate_label = identity.get("entity_name") or identity.get("candidate_id")
    anomaly_text = identity.get("anomaly_flags") or "The worklist row surfaced a contract-data anomaly requiring source validation."
    corroboration = evidence_corroboration_analysis(evidence)
    uei_used = format_list(
        unique_nonempty(
            [
                identity.get("entity_uei"),
                identity.get("prime_uei"),
                identity.get("subawardee_uei"),
            ]
        ),
        "None available",
    )
    award_identifiers = format_list(identity.get("award_identifiers") or [], "None available")
    text = f"""# Public Corroboration Memo: {candidate_label}

## Status
- Starting tier: Tier 3 - contract-data candidate only
- Suggested tier after public-source review: {tier_after}
- Analyst review required: Yes

## Candidate identity
- Relationship: {identity.get("relationship_label") or "N/A"}
- Prime entity: {identity.get("prime_entity_name") or "N/A"}
- Subawardee entity: {identity.get("subawardee_entity_name") or "N/A"}
- UEI used: {uei_used}
- Award identifiers: {award_identifiers}

## Contract-data anomaly
The worklist identifies this as a candidate for public corroboration based on contract-data anomaly signals: {anomaly_text}. This description is cautious and requires source validation.

## Public records checked
{markdown_table(table_rows)}

## What public records confirm
{chr(10).join(f"- {item}" for item in confirms) if confirms else "- No independent public-source match was validated by configured sources."}

## What public records do not confirm
{chr(10).join(f"- {item}" for item in not_confirms[:20]) if not_confirms else "- No conflicting or missing-source notes were generated."}

## Possible innocent explanations
{chr(10).join(f"- {item}" for item in POSSIBLE_INNOCENT_EXPLANATIONS)}

## Innocent explanations tested
| Explanation | Evidence checked | Result | Still unresolved? |
|---|---|---|---|
{chr(10).join('| ' + ' | '.join(str(cell).replace('|', '\\|') for cell in row) + ' |' for row in test_rows)}

## Tier rationale
- Identity corroboration: {yes_no(corroboration["identity_corroborated"])}
- Anomaly-relevant corroboration: {yes_no(corroboration["anomaly_relevant_corroboration_found"])}
- Benign explanation support: {yes_no(corroboration["benign_explanation_supported"])}
- Why tier changed or did not change: {tier_rationale} The candidate requires analyst review.

## Limitations
Public records do not prove wrongdoing. This memo is for anomaly triage only, relies on public-source leads and configured API availability, and may reflect data-quality issues or benign explanations.

## Recommended next validation steps
- Review source award records, modifications, and subaward records.
- Confirm entity identity using UEI, legal name, address, and parent or subsidiary context.
- Validate search-result leads against original source pages before relying on them.
- Document any benign explanation that resolves the contract-data anomaly.
"""
    path.write_text(text, encoding="utf-8")


def candidate_corroboration_counts(all_evidence: list[dict[str, Any]]) -> Counter[str]:
    by_candidate: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in all_evidence:
        by_candidate[str(item.get("candidate_id", ""))].append(item)
    counts: Counter[str] = Counter()
    for items in by_candidate.values():
        analysis = evidence_corroboration_analysis(items)
        if analysis["identity_corroborated"] and not analysis["anomaly_relevant_corroboration_found"]:
            counts["identity_only"] += 1
        if analysis["anomaly_relevant_corroboration_found"]:
            counts["anomaly_relevant"] += 1
        if analysis["benign_explanation_supported"]:
            counts["benign"] += 1
    return counts


def write_summary(path: Path, selected: pd.DataFrame, all_evidence: list[dict[str, Any]], tier_counts: Counter[str], missing_keys: list[str]) -> None:
    source_counter = Counter(item.get("source_name", "Unknown") for item in all_evidence)
    matched_counter = Counter(item.get("source_name", "Unknown") for item in all_evidence if item.get("matched"))
    corroboration_counts = candidate_corroboration_counts(all_evidence)
    missing_key_lines = [f"- {key}" for key in sorted(set(missing_keys))] if missing_keys else ["- None recorded."]
    lines = [
        "# Public Corroboration Summary",
        "",
        f"- Run timestamp: {utc_now()}",
        f"- Candidates selected: {len(selected):,}",
        f"- Candidates with identity-only corroboration: {corroboration_counts.get('identity_only', 0):,}",
        f"- Candidates with anomaly-relevant corroboration: {corroboration_counts.get('anomaly_relevant', 0):,}",
        f"- Candidates with benign-explanation support: {corroboration_counts.get('benign', 0):,}",
        f"- Candidates remaining Tier 3: {tier_counts.get('tier3', 0):,}",
        f"- Candidates suggested Tier 2: {tier_counts.get('tier2', 0):,}",
        "",
        "## Source Coverage",
        "",
    ]
    if source_counter:
        for source in sorted(source_counter):
            lines.append(f"- {source}: {source_counter[source]} evidence records, {matched_counter[source]} matched leads")
    else:
        lines.append("- No evidence records generated.")
    lines.extend(
        [
        "",
        "## Missing API Keys",
        "",
        *missing_key_lines,
        "",
        "## Major Limitations",
            "",
            "- Outputs are anomaly triage only and require analyst review.",
            "- Search snippets and lightweight API results are leads, not validated findings.",
            "- Missing API keys, offline mode, rate limits, or network failures can leave sources unchecked.",
            "- Public-source matches may be ambiguous where names, addresses, or corporate families overlap.",
            "- No candidate is moved to Tier 1 automatically.",
        ]
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    args = parse_args()
    worklist_path = Path(args.worklist)
    output_dir = Path(args.output_dir)
    cache_dir = Path(args.cache_dir)
    memo_dir = Path(args.memo_dir) if args.memo_dir else output_dir / "public_corroboration_memos"
    cache_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)
    memo_dir.mkdir(parents=True, exist_ok=True)

    df = read_worklist(worklist_path)
    selected, score_col = select_candidates(df, args.limit, args.min_score)

    print(f"Loaded worklist rows: {len(df):,}")
    print(f"Columns: {', '.join(df.columns)}")
    print(f"Priority column: {score_col or 'none'}")
    print(f"Selected candidate count: {len(selected):,}")

    identities = [extract_identity(row) for _, row in selected.iterrows()]
    for identity in identities:
        label = identity.get("entity_name") or "(unnamed)"
        print(f"Selected: {identity['candidate_id']} | {label}")

    address_counts = Counter(normalize_address(extract_identity(row).get("address")) for _, row in df.iterrows())

    enriched_rows: list[dict[str, Any]] = []
    all_evidence: list[dict[str, Any]] = []
    tier_counts: Counter[str] = Counter()
    missing_keys: list[str] = []

    for (_, row), identity in zip(selected.iterrows(), identities):
        reuse_count = address_counts.get(normalize_address(identity.get("address")), 0)
        evidence, _official_domain = collect_evidence(identity, reuse_count, args.offline, args.sleep_seconds)
        all_evidence.extend(evidence)
        cache_path = cache_dir / f"{safe_filename(identity['candidate_id'])}.json"
        cache_path.write_text(json.dumps(evidence, indent=2, sort_keys=True), encoding="utf-8")

        confirms, not_confirms = summarize_confirmations(evidence)
        tests = explanation_tests(evidence)
        tier_after, tier_rationale = suggest_tier(evidence)
        corroboration = evidence_corroboration_analysis(evidence)
        if tier_after.startswith("Tier 2"):
            tier_counts["tier2"] += 1
        else:
            tier_counts["tier3"] += 1
        missing_keys.extend(
            str(item.get("raw_reference", ""))
            for item in evidence
            if item.get("status") == "not_checked_missing_api_key" and item.get("raw_reference")
        )
        statuses = {col: source_status(evidence, source) for source, col in SOURCE_STATUS_COLUMNS.items()}
        sources_with_matches = sorted({item.get("source_name", "") for item in evidence if item.get("matched")})
        unresolved = unresolved_questions(identity, evidence)

        enriched = row.to_dict()
        enriched.update(statuses)
        enriched.update(
            {
                "corroboration_checked": "yes",
                "corroboration_sources_checked": "; ".join(sorted(SOURCE_STATUS_COLUMNS)),
                "corroboration_sources_with_matches": "; ".join(source for source in sources_with_matches if source),
                "public_records_confirm": format_list(confirms, "No independent public-source match validated by configured sources."),
                "public_records_do_not_confirm": format_list(not_confirms[:30], "No negative source-coverage notes generated."),
                "identity_corroborated": yes_no(corroboration["identity_corroborated"]).lower(),
                "anomaly_relevant_corroboration_found": yes_no(corroboration["anomaly_relevant_corroboration_found"]).lower(),
                "benign_explanation_supported": yes_no(corroboration["benign_explanation_supported"]).lower(),
                "strongest_corroboration_scope": corroboration["strongest_corroboration_scope"],
                "strongest_tier_relevance": corroboration["strongest_tier_relevance"],
                "possible_innocent_explanations": "; ".join(POSSIBLE_INNOCENT_EXPLANATIONS),
                "innocent_explanations_tested": json.dumps(tests, sort_keys=True),
                "unresolved_questions": "; ".join(unresolved),
                "tier_before": "Tier 3 - contract-data candidate only",
                "tier_after_suggested": tier_after,
                "tier_change_rationale": tier_rationale,
                "analyst_review_required": "yes",
            }
        )
        for col in OUTPUT_COLUMNS:
            enriched.setdefault(col, "")
        enriched_rows.append(enriched)

        memo_path = memo_dir / f"{safe_filename(identity['candidate_id'])}.md"
        write_memo(memo_path, identity, evidence, confirms, not_confirms, tests, tier_after, tier_rationale)

    enriched_df = pd.DataFrame(enriched_rows)
    if not enriched_df.empty:
        ordered_cols = list(selected.columns) + [col for col in OUTPUT_COLUMNS if col not in selected.columns]
        extra_cols = [col for col in enriched_df.columns if col not in ordered_cols]
        enriched_df = enriched_df[ordered_cols + extra_cols]
    enriched_path = output_dir / "public_corroboration_enriched.csv"
    enriched_df.to_csv(enriched_path, index=False, quoting=csv.QUOTE_MINIMAL)

    evidence_path = output_dir / "public_corroboration_evidence.jsonl"
    with evidence_path.open("w", encoding="utf-8") as handle:
        for item in all_evidence:
            handle.write(json.dumps(item, sort_keys=True) + "\n")

    write_summary(output_dir / "public_corroboration_summary.md", selected, all_evidence, tier_counts, missing_keys)

    if not args.offline:
        usaspending_evidence = [item for item in all_evidence if item.get("source_name") == "USASpending"]
        usaspending_requests = {
            (
                item.get("candidate_id", ""),
                item.get("subject_role", ""),
                item.get("subject_name", ""),
                item.get("query", ""),
            )
            for item in usaspending_evidence
        }
        usaspending_matched = sum(1 for item in usaspending_evidence if item.get("matched"))
        usaspending_unmatched = sum(1 for item in usaspending_evidence if item.get("evidence_type") in {"ambiguous_match", "no_match", "request_error"})
        print(f"Candidates selected: {len(selected):,}")
        print(f"USAspending requests attempted: {len(usaspending_requests):,}")
        print(f"USAspending matched evidence count: {usaspending_matched:,}")
        print(f"USAspending ambiguous/no-match count: {usaspending_unmatched:,}")
        print(f"Candidates suggested Tier 2: {tier_counts.get('tier2', 0):,}")

    print(f"Wrote enriched CSV: {enriched_path}")
    print(f"Wrote evidence JSONL: {evidence_path}")
    print(f"Wrote summary: {output_dir / 'public_corroboration_summary.md'}")
    print(f"Wrote memos: {memo_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
