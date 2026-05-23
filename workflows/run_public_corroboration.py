#!/usr/bin/env python3
"""Run public-source corroboration triage for selected worklist candidates.

This workflow produces analyst-review leads only. It does not accuse entities of
wrongdoing, and it does not treat public-source snippets as proof of any claim.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import http.client
import json
import re
import ssl
import sys
import time
import urllib.error
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.clients import address_check, courtlistener, gao, opencorporates, oversight, public_operating_reality, sam_entity, usaspending, wayback, web_search
from src.triage_features import add_typology_scoring, filter_dhs, official_enforcement_history_found, top_review_candidates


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
    "exact_award_match_found",
    "relationship_match_found",
    "anomaly_context_match_found",
    "candidate_award_identifiers_used",
    "candidate_relationship_identifiers_used",
    "usaspending_exact_match_count",
    "usaspending_relationship_match_count",
    "external_corroboration_found",
    "local_context_only_evidence_count",
    "external_checked_evidence_count",
    "tier2_eligible_evidence_count",
    "possible_innocent_explanations",
    "innocent_explanations_tested",
    "unresolved_questions",
    "tier_before",
    "tier_after_suggested",
    "tier_change_rationale",
    "analyst_review_required",
    "operating_reality_score",
    "public_footprint_score",
    "capability_alignment_score",
    "operating_reality_flags",
    "operating_reality_summary",
    "ratio_calculation_status",
    "deduped_cumulative_subaward_amount",
    "excluded_duplicate_self_subaward_amount",
    "zero_dollar_same_uei_artifact",
    "prime_current_total_value",
    "prime_potential_total_value",
    "raw_subaward_amount",
    "subaward_to_prime_ratio_raw",
    "subaward_to_prime_ratio_deduped",
    "linkedin_manual_headcount_observed",
    "linkedin_manual_observation_date",
    "linkedin_manual_source_note",
    "linkedin_search_url_generated",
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
TIER_TWO_MATCH_BASES = {"award_id_exact", "relationship_context", "anomaly_context"}
EXTERNAL_TIER_TWO_SOURCES = {"USASpending", "CourtListener", "GAO", "Oversight.gov", "Web search"}
IDENTITY_CORROBORATION_SCOPES = {"identity_only", "award_history_only"}
BENIGN_EXPLANATION_SCOPE = "benign_explanation_support"
TIER_RELEVANCE_ORDER = {"none": 0, "low": 1, "medium": 2, "high": 3}
CORROBORATION_SCOPE_ORDER = {
    "none": 0,
    "ambiguous": 1,
    "local_context_only": 1,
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

RELATIONSHIP_DETAIL_COLUMNS = [
    "prime_award_unique_key",
    "contract_award_unique_key",
    "prime_award_piid",
    "prime_award_parent_piid",
    "prime_award_amount",
    "prime_current_total_value_of_award",
    "prime_total_dollars_obligated",
    "prime_federal_action_obligation_sum",
    "prime_first_action_date",
    "prime_latest_action_date",
    "prime_award_base_action_date",
    "prime_award_latest_action_date",
    "prime_award_period_of_performance_start_date",
    "prime_award_period_of_performance_current_end_date",
    "prime_award_awarding_agency_name",
    "prime_award_awarding_sub_agency_name",
    "prime_award_awarding_office_name",
    "prime_award_funding_agency_name",
    "prime_award_funding_sub_agency_name",
    "prime_award_funding_office_name",
    "prime_awardee_uei",
    "prime_awardee_parent_uei",
    "prime_awardee_name",
    "subaward_number",
    "subaward_amount",
    "raw_subaward_amount",
    "subaward_action_date",
    "subawardee_uei",
    "subawardee_parent_uei",
    "subawardee_name",
    "subaward_description",
    "subaward_sam_report_id",
    "subaward_sam_report_last_modified_date",
    "prime_award_naics_code",
    "prime_award_naics_description",
    "naics_code_first_non_empty",
    "naics_description_first_non_empty",
    "prime_award_base_transaction_description",
    "type_of_set_aside_first_non_empty",
    "type_of_set_aside_code_first_non_empty",
    "prime_weak_competition_supporting_signal",
    "prime_setaside_with_large_noneligible_subawardee",
    "prime_thin_history_subcontracts_core_work",
    "subaward_before_prime_action_date",
    "subaward_amount_exceeds_loaded_prime_value",
    "cumulative_subawards_exceed_prime_value",
    "cumulative_subawards_for_loaded_prime",
    "deduped_cumulative_subaward_amount",
    "excluded_duplicate_self_subaward_amount",
    "same_prime_and_sub_uei",
    "same_uei_zero_dollar_data_quality_artifact",
    "zero_dollar_subaward_record",
    "zero_dollar_same_uei_artifact",
    "same_prime_and_sub_parent_uei",
    "same_prime_and_sub_normalized_address",
    "officer_overlap_prime_sub",
    "subawardee_officer_reused_across_many_subawardees",
    "relationship_review_category",
    "relationship_signal_count",
    "dhs_component",
    "best_award_amount",
    "amount_unknown",
    "near_threshold_flag",
    "nearest_threshold",
    "threshold_distance_pct",
    "same_vendor_near_threshold_count",
    "possible_split_pattern",
    "subaward_to_prime_ratio",
    "subaward_to_prime_ratio_raw",
    "subaward_to_prime_ratio_deduped",
    "ratio_calculation_status",
    "repeated_partner_count",
    "pass_through_review_flag",
    "workshare_review_needed",
    "probable_duplicate_self_reporting_artifact",
    "excluded_from_cumulative_subaward_totals",
    "excluded_from_ratio",
    "exclusion_reason",
    "subaward_amount_counted_for_cumulative",
    "scoring_feature_names",
    "scoring_features_json",
    "priority_score",
]


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run public corroboration triage for worklist candidates.")
    parser.add_argument("--worklist", default="outputs/public_corroboration_worklist.csv")
    parser.add_argument("--output-dir", default="outputs")
    parser.add_argument("--limit", type=int, default=None, help="Maximum worklist rows to process. Defaults to all rows.")
    parser.add_argument("--min-score", type=float, default=None)
    parser.add_argument("--cache-dir", default=".cache/public_corroboration")
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--sleep-seconds", type=float, default=0.5)
    parser.add_argument("--resume", action="store_true", help="Skip candidate IDs already present in the enriched CSV and preserve prior evidence.")
    parser.add_argument("--memo-dir", default=None)
    parser.add_argument("--top-n", type=int, default=10, help="Number of final high-priority candidates to write after scoring/enrichment.")
    parser.add_argument("--min-award-amount", type=float, default=1_000_000, help="High-value review amount used for prioritization.")
    parser.add_argument("--dhs-only", dest="dhs_only", action="store_true", default=True, help="Restrict worklist to DHS candidates. Default for this project.")
    parser.add_argument("--no-dhs-only", dest="dhs_only", action="store_false", help="Include non-DHS candidates.")
    return parser.parse_args()


def read_worklist(path: Path) -> pd.DataFrame:
    if not path.exists():
        raise FileNotFoundError(f"Missing worklist: {path}")
    return pd.read_csv(path, dtype="string", keep_default_na=False)


def select_candidates(df: pd.DataFrame, limit: int | None, min_score: float | None) -> tuple[pd.DataFrame, str | None]:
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
    if limit is not None:
        working = working.head(max(limit, 0)).copy()
    return working.copy(), score_col


def stable_relationship_candidate_id(row: pd.Series) -> str:
    prime_name = get_first(row, ["prime_awardee_name", "normalized_prime_awardee_name"]) or ""
    sub_name = get_first(row, ["subawardee_name", "normalized_subawardee_name"]) or ""
    parts = [
        "relationship",
        get_first(row, ["prime_award_unique_key"]) or "",
        get_first(row, ["subaward_unique_key"]) or "",
        prime_name,
        sub_name,
    ]
    raw = "|".join(str(part or "") for part in parts)
    return f"relationship-{hashlib.sha1(raw.encode('utf-8')).hexdigest()[:12]}"


def normalize_relationship_join_name(value: Any) -> str:
    return re.sub(r"[^A-Z0-9]+", " ", str(value or "").upper()).strip()


def relationship_join_parts(value: Any) -> tuple[str, str]:
    text = str(value or "")
    if "->" not in text:
        return "", ""
    left, right = text.split("->", 1)
    return normalize_relationship_join_name(left), normalize_relationship_join_name(right)


def enrich_with_relationship_details(selected: pd.DataFrame, output_dir: Path) -> pd.DataFrame:
    detail_path = output_dir / "subaward_relationships_scored.csv"
    if not detail_path.exists():
        detail_path = PROJECT_ROOT / "outputs" / "subaward_relationships_scored.csv"
    if not detail_path.exists() or selected.empty or "candidate_id" not in selected.columns:
        return selected
    try:
        details = pd.read_csv(detail_path, dtype="string", keep_default_na=False)
    except (OSError, pd.errors.ParserError):
        return selected
    if details.empty:
        return selected

    details = details.copy()
    details["_candidate_id"] = details.apply(stable_relationship_candidate_id, axis=1)
    details["_prime_join"] = details.get("prime_awardee_name", pd.Series("", index=details.index)).map(normalize_relationship_join_name)
    details["_sub_join"] = details.get("subawardee_name", pd.Series("", index=details.index)).map(normalize_relationship_join_name)
    available_cols = [col for col in RELATIONSHIP_DETAIL_COLUMNS if col in details.columns]
    if not available_cols:
        return selected

    prefix_map = {col: f"detail_{col}" for col in available_cols if col in selected.columns}
    output_col = {col: prefix_map.get(col, col) for col in available_cols}

    exact_subset = details[["_candidate_id", *available_cols]].drop_duplicates("_candidate_id", keep="first")
    exact_subset = exact_subset.rename(columns={"_candidate_id": "candidate_id", **prefix_map})
    merged = selected.merge(exact_subset, on="candidate_id", how="left")

    if "entity_name" not in merged.columns:
        return merged

    keyed = merged.copy()
    join_parts = keyed["entity_name"].map(relationship_join_parts)
    keyed["_prime_join"] = join_parts.map(lambda parts: parts[0])
    keyed["_sub_join"] = join_parts.map(lambda parts: parts[1])
    label_subset = details[["_prime_join", "_sub_join", *available_cols]]
    label_subset = label_subset[(label_subset["_prime_join"] != "") & (label_subset["_sub_join"] != "")]
    label_subset = label_subset.drop_duplicates(["_prime_join", "_sub_join"], keep="first").rename(columns=prefix_map)
    if label_subset.empty:
        return keyed.drop(columns=["_prime_join", "_sub_join"], errors="ignore")

    keyed = keyed.merge(label_subset, on=["_prime_join", "_sub_join"], how="left", suffixes=("", "_relationship_detail"))
    for source_col, target_col in output_col.items():
        fallback_col = f"{target_col}_relationship_detail"
        if fallback_col in keyed.columns:
            if target_col in keyed.columns:
                current_text = keyed[target_col].astype("string").fillna("").str.strip()
                missing_current = current_text.eq("") | current_text.str.lower().isin({"nan", "none", "<na>"})
                keyed[target_col] = keyed[target_col].where(~missing_current, keyed[fallback_col])
            else:
                keyed[target_col] = keyed[fallback_col]
    return keyed.drop(
        columns=[
            "_prime_join",
            "_sub_join",
            *[f"{target_col}_relationship_detail" for target_col in output_col.values()],
        ],
        errors="ignore",
    )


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
        get_first(row, ["prime_entity_name", "prime_awardee_name", "prime_recipient_name", "prime_awardee_legal_business_name", "detail_prime_awardee_name"])
        or label_prime_name
    )
    sub_name = (
        get_first(row, ["subawardee_entity_name", "subawardee_name", "subrecipient_name", "subaward_recipient_name", "subawardee_legal_business_name", "detail_subawardee_name"])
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
            "detail_prime_awardee_uei",
            "prime_recipient_uei",
            "prime_awardee_or_recipient_uei",
            "normalized_prime_awardee_uei",
        ],
    )
    subawardee_uei = get_first(
        row,
        [
            "subawardee_uei",
            "detail_subawardee_uei",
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
        "detail_prime_award_unique_key",
        "contract_award_unique_key",
        "detail_contract_award_unique_key",
        "generated_unique_award_id",
        "subaward_unique_key",
        "subaward_id",
        "subaward_number",
        "detail_subaward_number",
        "prime_award_piid",
        "detail_prime_award_piid",
        "parent_award_id",
        "parent_award_piid",
        "prime_award_parent_piid",
        "detail_prime_award_parent_piid",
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
    anomaly_categories = get_first(row, ["flag_groups_hit", "anomaly_categories", "category"])
    relationship_identifiers = unique_nonempty(
        [
            get_first(row, ["prime_award_unique_key", "detail_prime_award_unique_key"]),
            get_first(row, ["contract_award_unique_key", "detail_contract_award_unique_key"]),
            get_first(row, ["prime_award_piid", "detail_prime_award_piid"]),
            get_first(row, ["subaward_number", "detail_subaward_number"]),
            prime_uei,
            subawardee_uei,
        ]
    )
    detail_fields = {
        key: get_first(row, [key, f"detail_{key}"])
        for key in RELATIONSHIP_DETAIL_COLUMNS
        if key in row.index or f"detail_{key}" in row.index
    }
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
        "relationship_identifiers": relationship_identifiers,
        "detail_fields": {key: value for key, value in detail_fields.items() if value},
        "anomaly_categories": anomaly_categories,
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
        "source",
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
        "note",
        "notes",
        "subject_role",
        "subject_name",
        "subject_uei",
        "relationship_label",
        "match_basis",
        "corroboration_scope",
        "tier_relevance",
        "evidence_origin",
        "matched_for_context_only",
        "raw_same_uei_row",
        "excluded_from_ratio",
        "exclusion_reason",
        "source_row_identifiers",
    ]
    for item in evidence:
        record = {field: item.get(field, "") for field in fields}
        record["candidate_id"] = identity["candidate_id"]
        record["source_name"] = record.get("source_name") or record.get("source") or ""
        record["source"] = record.get("source") or record.get("source_name") or ""
        record["notes"] = item.get("notes") or item.get("note") or ""
        record["note"] = item.get("note") or item.get("notes") or ""
        record["matched"] = bool(record["matched"])
        record["subject_role"] = item.get("subject_role") or subject_role or "unknown"
        record["subject_name"] = item.get("subject_name") or subject_name or ""
        record["subject_uei"] = item.get("subject_uei") or subject_uei or ""
        record["relationship_label"] = item.get("relationship_label") or identity.get("relationship_label") or ""
        record["match_basis"] = item.get("match_basis") or ("no_match" if not record["matched"] else "unknown")
        record["corroboration_scope"] = item.get("corroboration_scope") or ("none" if not record["matched"] else "identity_only")
        record["tier_relevance"] = item.get("tier_relevance") or ("none" if not record["matched"] else "low")
        record["evidence_origin"] = item.get("evidence_origin") or infer_evidence_origin(record)
        record["matched_for_context_only"] = bool(item.get("matched_for_context_only"))
        normalized.append(record)
    return normalized


def infer_evidence_origin(item: dict[str, Any]) -> str:
    status = str(item.get("status") or "")
    if status == "offline_search_url_generated":
        return "search_url_only"
    if status.startswith("checked_local") or item.get("source_name") == "Local candidate context":
        return "local_candidate_context"
    return "external_checked_source"


def evidence_note(item: dict[str, Any]) -> str:
    return str(item.get("notes") or item.get("note") or "").strip()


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


SOURCE_FAILURE_EXCEPTIONS = (
    http.client.RemoteDisconnected,
    urllib.error.URLError,
    urllib.error.HTTPError,
    TimeoutError,
    ConnectionResetError,
    ssl.SSLError,
    OSError,
)


def transient_source_error_record(source_name: str, query: str = "", url: str = "", reference: str = "", exc: BaseException | None = None) -> dict[str, Any]:
    note = "transient source error, requires source validation"
    details = f"{type(exc).__name__}: {exc}" if exc else ""
    notes = f"{note}. {details}" if details else note
    return {
        "source": source_name,
        "source_name": source_name,
        "query": query,
        "url": url,
        "status": "source_error",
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
        "raw_reference": reference,
        "note": note,
        "notes": notes,
    }


def safe_source_batch(source_name: str, query: str, url: str, reference: str, source_call: Any, *args: Any, **kwargs: Any) -> list[dict[str, Any]]:
    try:
        result = source_call(*args, **kwargs)
        if result is None:
            return []
        if isinstance(result, dict):
            return [result]
        return list(result)
    except SOURCE_FAILURE_EXCEPTIONS as exc:
        return [transient_source_error_record(source_name, query=query, url=url, reference=reference, exc=exc)]
    except Exception as exc:
        return [transient_source_error_record(source_name, query=query, url=url, reference=reference, exc=exc)]


def normalize_token(value: Any) -> str:
    return re.sub(r"[^A-Z0-9]+", "", str(value or "").upper())


def split_semicolon_values(value: str | None) -> list[str]:
    if not value:
        return []
    return [part.strip() for part in re.split(r"[;,]\s*", value) if part.strip()]


def anomaly_groups(identity: dict[str, Any]) -> set[str]:
    values = split_semicolon_values(identity.get("anomaly_categories"))
    groups = {value.lower() for value in values}
    flag_text = " ".join([str(identity.get("anomaly_flags") or ""), str(identity.get("anomaly_categories") or "")]).lower()
    for group in [
        "value_or_pass_through",
        "data_quality",
        "competition_or_procurement",
        "network_reuse_or_cluster",
        "set_aside_or_eligibility",
        "capability_or_core_work",
        "timing",
    ]:
        if group in flag_text:
            groups.add(group)
    return groups


def award_identifier_tokens(identity: dict[str, Any]) -> set[str]:
    values = list(identity.get("award_identifiers") or [])
    details = identity.get("detail_fields") or {}
    values.extend(
        [
            details.get("prime_award_unique_key"),
            details.get("contract_award_unique_key"),
            details.get("prime_award_piid"),
            details.get("prime_award_parent_piid"),
        ]
    )
    return {normalize_token(value) for value in values if normalize_token(value)}


def record_text(item: dict[str, Any]) -> str:
    fields = ["query", "url", "title", "snippet", "raw_reference", "notes", "subject_name", "subject_uei"]
    return " ".join(str(item.get(field, "")) for field in fields)


def relationship_specific_note(identity: dict[str, Any], item: dict[str, Any]) -> str:
    details = identity.get("detail_fields") or {}
    relationship = identity.get("relationship_label") or " -> ".join(
        part for part in [identity.get("prime_entity_name"), identity.get("subawardee_entity_name")] if part
    )
    prime = identity.get("prime_entity_name") or details.get("prime_awardee_name") or "prime entity"
    subawardee = identity.get("subawardee_entity_name") or details.get("subawardee_name") or "subawardee entity"
    prime_uei = identity.get("prime_uei") or details.get("prime_awardee_uei") or ""
    sub_uei = identity.get("subawardee_uei") or details.get("subawardee_uei") or ""
    award_reference = (
        item.get("raw_reference")
        or item.get("query")
        or details.get("prime_award_unique_key")
        or details.get("contract_award_unique_key")
        or details.get("prime_award_piid")
        or ""
    )
    entity_bits = [f"prime {prime}", f"subawardee {subawardee}"]
    if prime_uei:
        entity_bits.append(f"prime UEI {prime_uei}")
    if sub_uei:
        entity_bits.append(f"subawardee UEI {sub_uei}")
    if award_reference:
        entity_bits.append(f"award reference {award_reference}")
    return (
        "USASpending returned an externally checked award record tied to the candidate award context "
        f"and matching relationship identifiers for {relationship}. The checked identifiers include "
        f"{'; '.join(entity_bits)}. This supports relationship-specific corroboration rather than identity-only "
        "corroboration, but analyst validation against source award and subaward records is still required."
    )


def record_references_candidate_award(identity: dict[str, Any], item: dict[str, Any]) -> bool:
    text = normalize_token(record_text(item))
    return any(token and token in text for token in award_identifier_tokens(identity))


def record_references_relationship(identity: dict[str, Any], item: dict[str, Any]) -> bool:
    text = normalize_token(record_text(item))
    prime_tokens = [normalize_token(identity.get("prime_entity_name")), normalize_token(identity.get("prime_uei"))]
    sub_tokens = [normalize_token(identity.get("subawardee_entity_name")), normalize_token(identity.get("subawardee_uei"))]
    return any(token and token in text for token in prime_tokens) and any(token and token in text for token in sub_tokens)


def anomaly_context_scope(identity: dict[str, Any]) -> tuple[str, str, str] | None:
    groups = anomaly_groups(identity)
    details = identity.get("detail_fields") or {}
    if not groups:
        return None
    if groups == {"data_quality"}:
        return (
            "anomaly_context",
            BENIGN_EXPLANATION_SCOPE,
            "medium",
        )
    if groups & {
        "value_or_pass_through",
        "competition_or_procurement",
        "network_reuse_or_cluster",
        "set_aside_or_eligibility",
        "capability_or_core_work",
        "timing",
    }:
        if details.get("prime_award_unique_key") or details.get("contract_award_unique_key"):
            return ("anomaly_context", "anomaly_relevant", "high")
    if "data_quality" in groups:
        return ("anomaly_context", BENIGN_EXPLANATION_SCOPE, "medium")
    return None


def classify_candidate_context(identity: dict[str, Any], item: dict[str, Any]) -> dict[str, Any]:
    if item.get("source_name") != "USASpending" or not item.get("matched"):
        return item
    updated = dict(item)
    if record_references_relationship(identity, updated) and record_references_candidate_award(identity, updated):
        note = relationship_specific_note(identity, updated)
        updated.update(
            {
                "match_basis": "relationship_context",
                "corroboration_scope": "relationship_specific",
                "tier_relevance": "high",
                "notes": note,
                "note": note,
            }
        )
        return updated
    if record_references_candidate_award(identity, updated) and updated.get("match_basis") == "award_id_exact":
        updated.update({"corroboration_scope": "award_specific", "tier_relevance": "high"})
    return updated


def local_usaspending_relationship_records(identity: dict[str, Any]) -> list[dict[str, Any]]:
    details = identity.get("detail_fields") or {}
    if not details:
        return []
    prime_name = details.get("prime_awardee_name") or identity.get("prime_entity_name") or ""
    sub_name = details.get("subawardee_name") or identity.get("subawardee_entity_name") or ""
    prime_uei = details.get("prime_awardee_uei") or identity.get("prime_uei") or ""
    sub_uei = details.get("subawardee_uei") or identity.get("subawardee_uei") or ""
    award_id = details.get("prime_award_unique_key") or details.get("contract_award_unique_key") or details.get("prime_award_piid") or ""
    subaward_number = details.get("subaward_number") or ""
    if not (prime_name and sub_name and award_id):
        return []

    groups = anomaly_groups(identity)
    data_quality_only = groups == {"data_quality"}
    records: list[dict[str, Any]] = []
    base_snippet = (
        f"Prime award: {award_id}; prime: {prime_name} ({prime_uei}); "
        f"subawardee: {sub_name} ({sub_uei}); subaward number: {subaward_number}; "
        f"raw subaward amount: {details.get('raw_subaward_amount') or details.get('subaward_amount', '')}; "
        f"deduped cumulative subaward amount: {details.get('deduped_cumulative_subaward_amount') or details.get('cumulative_subawards_for_loaded_prime', '')}; "
        f"prime current total value: {details.get('prime_current_total_value_of_award') or details.get('prime_award_amount', '')}; "
        f"subaward date: {details.get('subaward_action_date', '')}; NAICS: {details.get('prime_award_naics_code') or details.get('naics_code_first_non_empty', '')} "
        f"{details.get('prime_award_naics_description') or details.get('naics_description_first_non_empty', '')}"
    )
    if not data_quality_only:
        records.append(
            {
                "source_name": "Local candidate context",
                "source": "Local candidate context",
                "query": award_id,
                "url": f"https://www.usaspending.gov/award/{award_id}/" if award_id.startswith("CONT_") else usaspending.display_url(award_id, "award"),
                "status": "checked_local_usaspending_subaward_data",
                "matched": False,
                "matched_for_context_only": True,
                "confidence": "high",
                "evidence_type": "local_candidate_context",
                "match_basis": "relationship_context",
                "corroboration_scope": "local_context_only",
                "tier_relevance": "none",
                "evidence_origin": "local_candidate_context",
                "title": f"{prime_name} -> {sub_name}",
                "snippet": base_snippet,
                "retrieved_at": utc_now(),
                "raw_reference": subaward_number or award_id,
                "raw_same_uei_row": bool(details.get("same_prime_and_sub_uei")),
                "excluded_from_ratio": bool(details.get("excluded_from_ratio") or details.get("excluded_from_cumulative_subaward_totals")),
                "exclusion_reason": details.get("exclusion_reason") or ("probable_duplicate_self_reporting_artifact" if details.get("probable_duplicate_self_reporting_artifact") else ""),
                "source_row_identifiers": {
                    "prime_award_unique_key": details.get("prime_award_unique_key", ""),
                    "subaward_unique_key": details.get("subaward_unique_key", ""),
                    "subaward_number": subaward_number,
                    "subaward_sam_report_id": details.get("subaward_sam_report_id", ""),
                },
                "notes": "Local USAspending-derived subaward data links the candidate prime, subawardee, and prime award. This is an analyst-review lead tied to the candidate relationship.",
            }
        )
    anomaly_scope = anomaly_context_scope(identity)
    if anomaly_scope:
        basis, scope, relevance = anomaly_scope
        notes = (
            "Candidate source data provides anomaly-context fields tied to the same award or relationship; analyst review should compare amounts, timing, procurement context, and source-system details."
            if scope == "anomaly_relevant"
            else "Candidate source data supports a possible data-quality or benign-explanation follow-up; this does not escalate the candidate by itself."
        )
        records.append(
            {
                "source_name": "Local candidate context",
                "source": "Local candidate context",
                "query": award_id,
                "url": f"https://www.usaspending.gov/award/{award_id}/" if award_id.startswith("CONT_") else usaspending.display_url(award_id, "award"),
                "status": "checked_local_usaspending_subaward_data",
                "matched": False,
                "matched_for_context_only": True,
                "confidence": "medium" if relevance == "medium" else "high",
                "evidence_type": "local_candidate_context",
                "match_basis": basis,
                "corroboration_scope": "local_context_only",
                "tier_relevance": "none",
                "evidence_origin": "local_candidate_context",
                "title": f"Candidate anomaly context for {award_id}",
                "snippet": base_snippet,
                "retrieved_at": utc_now(),
                "raw_reference": award_id,
                "raw_same_uei_row": bool(details.get("same_prime_and_sub_uei")),
                "excluded_from_ratio": bool(details.get("excluded_from_ratio") or details.get("excluded_from_cumulative_subaward_totals")),
                "exclusion_reason": details.get("exclusion_reason") or ("probable_duplicate_self_reporting_artifact" if details.get("probable_duplicate_self_reporting_artifact") else ""),
                "source_row_identifiers": {
                    "prime_award_unique_key": details.get("prime_award_unique_key", ""),
                    "subaward_unique_key": details.get("subaward_unique_key", ""),
                    "subaward_number": subaward_number,
                    "subaward_sam_report_id": details.get("subaward_sam_report_id", ""),
                },
                "notes": notes,
            }
        )
    return records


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
            usaspending_query = uei or name
            usaspending_query_type = "uei" if uei else "name"
            source_batches.append(
                (
                    safe_source_batch("SAM.gov", uei or name, "", uei, sam_entity.search_entity, entity_name=name, uei=uei, offline=offline or non_usaspending_offline),
                    role,
                    name,
                    uei,
                )
            )
            source_batches.append(
                (
                    safe_source_batch(
                        "USASpending",
                        usaspending_query,
                        usaspending.display_url(usaspending_query, usaspending_query_type),
                        uei,
                        usaspending.search_award_or_recipient,
                        entity_name=name,
                        uei=uei,
                        offline=offline,
                    ),
                    role,
                    name,
                    uei,
                )
            )
            if not offline and sleep_seconds > 0:
                time.sleep(sleep_seconds)
        if name:
            source_batches.append((safe_source_batch("OpenCorporates", name, "", "", opencorporates.search_company, entity_name=name, offline=offline or non_usaspending_offline), role, name, uei))
            source_batches.append((safe_source_batch("CourtListener", name, "", "", courtlistener.search_mentions, entity_name=name, offline=offline or non_usaspending_offline), role, name, uei))
            source_batches.append((safe_source_batch("GAO", name, "", "", gao.search_bid_protests, entity_name=name, offline=offline or non_usaspending_offline), role, name, uei))
            source_batches.append((safe_source_batch("Oversight.gov", name, "", "", oversight.search_reports, entity_name=name, offline=offline or non_usaspending_offline), role, name, uei))
            source_batches.append(
                (
                    safe_source_batch(
                        "Web search",
                        f'"{name}" official website capabilities NAICS PSC',
                        "",
                        "",
                        web_search.search,
                        f'"{name}" official website capabilities NAICS PSC',
                        evidence_type="web_presence",
                        offline=offline or non_usaspending_offline,
                    ),
                    role,
                    name,
                    uei,
                )
            )

    for award_id in award_identifiers:
        source_batches.append(
            (
                safe_source_batch(
                    "USASpending",
                    award_id,
                    usaspending.display_url(award_id, "award"),
                    award_id,
                    usaspending.search_award_or_recipient,
                    award_id=award_id,
                    offline=offline,
                ),
                "award",
                award_id,
                "",
            )
        )
        if not offline and sleep_seconds > 0:
            time.sleep(sleep_seconds)
        source_batches.append((safe_source_batch("GAO", award_id, "", award_id, gao.search_bid_protests, entity_name="", award_id=award_id, offline=offline or non_usaspending_offline), "award", award_id, ""))

    source_batches.append((safe_source_batch("Address check", address, "", "", address_check.geocode_address, address, offline=offline or non_usaspending_offline), "address", address, ""))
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
        source_batches.append((safe_source_batch("Address check", address, "", "", address_check.address_reuse_record, address, address_reuse_count), "address", address, ""))
    website_evidence = [item for batch, _role, _name, _uei in source_batches for item in batch if item.get("source_name") == "Web search" and item.get("evidence_type") == "web_presence"]
    official_domain = "" if offline else web_search.possible_domain(website_evidence)
    source_batches.append((safe_source_batch("Internet Archive Wayback", official_domain, "", "", wayback.check_domain, official_domain, offline=offline or non_usaspending_offline), "unknown", official_domain, ""))

    for term in ADVERSE_MEDIA_TERMS:
        for subject in subjects or [primary_subject]:
            name = subject.get("subject_name", "")
            if name:
                source_batches.append(
                    (
                        safe_source_batch(
                            "Web search",
                            f'"{name}" {term}',
                            "",
                            "",
                            web_search.search,
                            f'"{name}" {term}',
                            evidence_type="adverse_media",
                            offline=offline or non_usaspending_offline,
                        ),
                        subject.get("subject_role", "unknown"),
                        name,
                        subject.get("subject_uei", ""),
                    )
                )

    for batch, subject_role, subject_name, subject_uei in source_batches:
        all_evidence.extend(classify_candidate_context(identity, item) for item in evidence_with_candidate(identity, batch, subject_role, subject_name, subject_uei))
    all_evidence.extend(evidence_with_candidate(identity, local_usaspending_relationship_records(identity), "relationship", identity.get("relationship_label") or "", ""))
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
    if any(status in {"source_error", "ssl_error", "timeout"} for status in statuses):
        return "source_error"
    if any(item.get("evidence_type") == "ambiguous_match" for item in items):
        return "ambiguous_match"
    return statuses[0] if statuses else "checked_no_match"


def matching_public_evidence(evidence: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [item for item in evidence if tier2_eligible_evidence(item)]


def is_external_checked_evidence(item: dict[str, Any]) -> bool:
    source = item.get("source_name") or item.get("source")
    return bool(source) and (item.get("evidence_origin") or infer_evidence_origin(item)) == "external_checked_source"


def tier2_eligible_evidence(item: dict[str, Any]) -> bool:
    source = item.get("source_name") or item.get("source")
    return bool(
        item.get("matched")
        and source in EXTERNAL_TIER_TWO_SOURCES
        and (item.get("evidence_origin") or infer_evidence_origin(item)) == "external_checked_source"
        and (item.get("url") or item.get("raw_reference"))
        and evidence_note(item)
        and item.get("match_basis") in TIER_TWO_MATCH_BASES
        and item.get("corroboration_scope") in TIER_TWO_CORROBORATION_SCOPES
        and item.get("tier_relevance") in {"medium", "high"}
    )


def evidence_corroboration_analysis(evidence: list[dict[str, Any]]) -> dict[str, Any]:
    external_checked = [item for item in evidence if is_external_checked_evidence(item)]
    local_context = [item for item in evidence if item.get("evidence_origin") == "local_candidate_context"]
    matched = [item for item in external_checked if item.get("matched")]
    tier_qualifying = matching_public_evidence(evidence)
    identity_items = [
        item
        for item in matched
        if item.get("corroboration_scope") in IDENTITY_CORROBORATION_SCOPES
        or item.get("match_basis") in {"uei_exact", "normalized_name_with_award_context"}
    ]
    benign_items = [item for item in matched if item.get("corroboration_scope") == BENIGN_EXPLANATION_SCOPE]
    exact_award_items = [
        item
        for item in tier_qualifying
        if item.get("match_basis") == "award_id_exact" and item.get("corroboration_scope") == "award_specific"
    ]
    relationship_items = [item for item in tier_qualifying if item.get("corroboration_scope") == "relationship_specific"]
    anomaly_items = [item for item in tier_qualifying if item.get("corroboration_scope") == "anomaly_relevant"]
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
        "exact_award_match_found": bool(exact_award_items),
        "relationship_match_found": bool(relationship_items),
        "anomaly_context_match_found": bool(anomaly_items),
        "strongest_corroboration_scope": strongest_scope,
        "strongest_tier_relevance": strongest_relevance,
        "usaspending_exact_match_count": sum(1 for item in exact_award_items if item.get("source_name") == "USASpending"),
        "usaspending_relationship_match_count": sum(1 for item in relationship_items if item.get("source_name") == "USASpending"),
        "external_corroboration_found": bool(tier_qualifying),
        "local_context_only_evidence_count": len(local_context),
        "external_checked_evidence_count": len(external_checked),
        "tier2_eligible_evidence_count": len(tier_qualifying),
        "tier_qualifying_evidence": tier_qualifying,
        "identity_evidence": identity_items,
        "benign_evidence": benign_items,
    }


def agency_fields_from_identity(identity: dict[str, Any]) -> dict[str, str]:
    details = identity.get("detail_fields") or {}
    return {
        "agency_name": details.get("prime_award_awarding_agency_name", ""),
        "subagency_name": details.get("prime_award_awarding_sub_agency_name", ""),
        "awarding_office": details.get("prime_award_awarding_office_name", ""),
        "funding_agency": details.get("prime_award_funding_agency_name", ""),
        "funding_subagency": details.get("prime_award_funding_sub_agency_name", ""),
        "parent_award_agency": details.get("parent_award_awarding_agency_name", ""),
    }


def summarize_confirmations(evidence: list[dict[str, Any]]) -> tuple[list[str], list[str]]:
    confirms: list[str] = []
    not_confirms: list[str] = []
    for item in evidence:
        source = item.get("source_name", "Source")
        etype = item.get("evidence_type", "")
        title = item.get("title") or item.get("raw_reference") or item.get("url") or "result"
        if tier2_eligible_evidence(item):
            confirms.append(f"{source}: {etype.replace('_', ' ')} lead ({title}; scope={item.get('corroboration_scope')})")
        elif item.get("matched") and is_external_checked_evidence(item) and item.get("corroboration_scope") in IDENTITY_CORROBORATION_SCOPES:
            confirms.append(f"{source}: identity or general award-history lead ({title}; anomaly relevance unresolved)")
        elif item.get("matched") and is_external_checked_evidence(item) and item.get("corroboration_scope") == BENIGN_EXPLANATION_SCOPE:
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
    if official_enforcement_history_found(evidence):
        return (
            "Tier 1-eligible official enforcement history found, requires analyst review",
            "Official-source enforcement, exclusion, charging, settlement, judgment, sustained protest, or comparable history was found. This is public enforcement evidence only, not this system's finding.",
        )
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


def parse_float(value: Any) -> float | None:
    text = empty_to_none(value)
    if not text:
        return None
    try:
        return float(str(text).replace("$", "").replace(",", ""))
    except ValueError:
        return None


def format_money_value(value: Any) -> str:
    number = parse_float(value)
    return "not available" if number is None else f"${number:,.2f}"


def first_present(*values: Any) -> str:
    for value in values:
        clean = empty_to_none(value)
        if clean:
            return clean
    return ""


def operating_signal_line(signal: dict[str, Any], fallback: str = "not_checked") -> str:
    status = signal.get("status") or fallback
    notes = signal.get("notes") or "requires validation"
    url = signal.get("source_url") or ""
    return f"{status} ({notes}{'; source: ' + url if url else ''})"


def hard_contract_anomaly_present(row: dict[str, Any]) -> bool:
    text = " ".join(
        str(row.get(col, ""))
        for col in [
            "scoring_feature_names",
            "flags_fired",
            "why_surfaced",
            "anomaly_categories",
            "flag_groups_hit",
        ]
    ).lower()
    if any(
        term in text
        for term in [
            "subaward_ratio_over_50_percent",
            "high_pass_through",
            "same_prime_and_sub_normalized_address",
            "set_aside",
            "sole_source",
            "no_bid",
            "not competed",
            "weak_competition",
            "modification",
            "court_hit",
            "watchdog_hit",
            "sam_exclusion",
        ]
    ):
        return True
    numeric_ratio = parse_float(row.get("subaward_to_prime_ratio_deduped") or row.get("pass_through_ratio") or row.get("subaward_to_prime_ratio"))
    return bool(numeric_ratio is not None and numeric_ratio >= 0.50)


def flatten_operating_reality(operating: dict[str, Any], hard_anomaly: bool) -> dict[str, str]:
    raw_score = parse_float(operating.get("operating_reality_score")) or 0.0
    effective_score = raw_score if raw_score <= 0 or hard_anomaly else 0.0
    return {
        "operating_reality_score": f"{max(-25, min(25, effective_score)):.0f}",
        "public_footprint_score": str(operating.get("public_footprint_score", "")),
        "capability_alignment_score": str(operating.get("capability_alignment_score", "")),
        "operating_reality_flags": "; ".join(operating.get("operating_reality_flags") or []),
        "operating_reality_summary": str(operating.get("operating_reality_summary") or ""),
        "linkedin_manual_headcount_observed": str(operating.get("linkedin_manual_headcount_observed") or ""),
        "linkedin_manual_observation_date": str(operating.get("linkedin_manual_observation_date") or ""),
        "linkedin_manual_source_note": str(operating.get("linkedin_manual_source_note") or ""),
        "linkedin_search_url_generated": str(operating.get("linkedin_search_url_generated") or ""),
    }


def tier2_rationale_lines(evidence: list[dict[str, Any]]) -> list[str]:
    lines: list[str] = []
    for item in matching_public_evidence(evidence):
        source = item.get("source_name") or item.get("source") or "External source"
        why = evidence_note(item)
        if not why:
            continue
        lines.extend(
            [
                f"- Source: {source}",
                f"- Why it qualifies: {why}",
            ]
        )
    return unique_preserve(lines)


def write_memo(
    path: Path,
    identity: dict[str, Any],
    evidence: list[dict[str, Any]],
    confirms: list[str],
    not_confirms: list[str],
    tests: list[dict[str, Any]],
    tier_after: str,
    tier_rationale: str,
    operating_reality: dict[str, Any] | None = None,
) -> None:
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
    details = identity.get("detail_fields") or {}
    prime_current_total_value = details.get("prime_current_total_value_of_award") or details.get("prime_award_amount")
    prime_potential_total_value = details.get("prime_potential_total_value_of_award")
    raw_subaward_amount = details.get("raw_subaward_amount") or details.get("subaward_amount")
    deduped_cumulative_subaward_amount = details.get("deduped_cumulative_subaward_amount") or details.get("cumulative_subawards_for_loaded_prime")
    ratio_status = details.get("ratio_calculation_status") or ("not_calculated_due_to_missing_or_zero_subaward_amount" if not raw_subaward_amount else "calculated")
    operating_reality = operating_reality or public_operating_reality.evaluate({**details, **identity}, evidence)
    zero_same_uei_note = (
        "\nThe raw subaward record reports the same UEI for prime and subawardee, but the subaward amount is zero. "
        "This should not be treated as evidence of subcontracting, pass-through structure, or a high subaward ratio."
        if details.get("same_uei_zero_dollar_data_quality_artifact") or details.get("zero_dollar_same_uei_artifact")
        else ""
    )
    duplicate_self_note = (
        "\nThe same-UEI subaward row duplicates another reported subaward by number, amount, and date. "
        "It is preserved as a data-quality signal but excluded from cumulative ratio calculations unless separately validated."
        if details.get("probable_duplicate_self_reporting_artifact")
        else ""
    )
    dhs_component = (
        details.get("prime_award_awarding_sub_agency_name")
        or details.get("prime_award_awarding_agency_name")
        or "not resolved from loaded fields"
    )
    competition_type = details.get("extent_competed_first_non_empty") or details.get("extent_competed") or "not available"
    set_aside_type = details.get("type_of_set_aside_first_non_empty") or details.get("type_of_set_aside") or "not available"
    tier2_lines = tier2_rationale_lines(evidence)
    tier2_rationale_text = "\n".join(tier2_lines) if tier2_lines else "- Source: N/A\n- Why it qualifies: No Tier 2-eligible external source rationale was recorded."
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
- DHS component: {dhs_component}
- Award identifiers: {award_identifiers}
- Prime current total value: {format_money_value(prime_current_total_value)}
- Prime potential total value: {format_money_value(prime_potential_total_value)}
- Raw subaward amount: {format_money_value(raw_subaward_amount)}
- Deduped cumulative subaward amount: {format_money_value(deduped_cumulative_subaward_amount)}
- Subaward-to-prime ratio raw: {details.get("subaward_to_prime_ratio_raw") or details.get("subaward_to_prime_ratio") or "not available"}
- Subaward-to-prime ratio deduped: {details.get("subaward_to_prime_ratio_deduped") or details.get("pass_through_ratio") or "not available"}
- Ratio calculation status: {ratio_status}
- Award date: {details.get("prime_first_action_date") or details.get("subaward_action_date") or "not available"}
- Competition type: {competition_type}
- Set-aside type: {set_aside_type}

## Why this surfaced
The worklist identifies this as a candidate for public corroboration based on contract-data anomaly signals: {anomaly_text}. This description is cautious and requires source validation.
{zero_same_uei_note}
{duplicate_self_note}

## DHS review-signal typology mapping
- no-bid / sole-source: {"sole_source" in anomaly_text.lower() or "not_competed" in anomaly_text.lower()}
- high-value new vendor: {"award_value_over" in anomaly_text.lower() or "new_entity" in anomaly_text.lower()}
- contract splitting / threshold clustering: {"threshold" in anomaly_text.lower() or "split" in anomaly_text.lower()}
- pass-through / subcontracting: {"pass_through" in anomaly_text.lower() or "subcontract" in anomaly_text.lower()}
- pricing / false claims review: {"pricing" in anomaly_text.lower() or "modification" in anomaly_text.lower()}
- political / conflict-of-interest public signal: {"conflict" in anomaly_text.lower() or "lobby" in anomaly_text.lower()}
- transparency / data quality: {"data_quality" in anomaly_text.lower() or "missing" in anomaly_text.lower()}

## Public-source corroboration
- Official sources: separated in the source table below; Tier 1 eligibility requires DOJ, DHS OIG, GAO, court, SAM exclusion, settlement, judgment, charging, or equivalent official evidence.
- Watchdog / media sources: treated as leads only unless they specifically match the same vendor, award, relationship, or procurement pattern.
- Company / SAM / USASpending sources: used for identity, award, relationship, and benign-explanation checks.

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
- Local candidate context available: {yes_no(corroboration["local_context_only_evidence_count"] > 0)}
- External award-specific corroboration: {yes_no(corroboration["exact_award_match_found"])}
- External relationship-specific corroboration: {yes_no(corroboration["relationship_match_found"])}
- External anomaly-specific corroboration: {yes_no(corroboration["anomaly_context_match_found"])}
- Anomaly-relevant corroboration: {yes_no(corroboration["anomaly_relevant_corroboration_found"])}
- Benign explanation support: {yes_no(corroboration["benign_explanation_supported"])}
{tier2_rationale_text}
- Remaining uncertainty: Source leads still require analyst review against original award, subaward, modification, and entity records.
- Possible benign explanation: Data-entry timing, reporting lag, award modification history, entity normalization, normal subcontracting, JV/affiliate context, or source-data limitations may explain the contract-data signal.
- Why tier changed or did not change: {tier_rationale} The candidate requires analyst review.

## Public operating reality check
- Public footprint: {operating_reality.get("public_footprint_score", "not checked")} / 100; flags: {", ".join(operating_reality.get("operating_reality_flags") or [])}
- Capability alignment: {operating_reality.get("capability_alignment_score", "not checked")} / 100
- Headcount signal: {operating_signal_line(operating_reality.get("headcount_signal", {}))}
- Office/address signal: {operating_signal_line(operating_reality.get("office_signal", {}))}
- Careers/job-listing signal: {operating_signal_line(operating_reality.get("careers_signal", {}))}
- Past performance match: {operating_signal_line(operating_reality.get("past_performance_signal", {}))}
- Interpretation: {operating_reality.get("operating_reality_summary", "Public operating-reality signals require validation.")}
- Caution: These are soft public-footprint indicators. They do not establish fraud or misconduct and should be used only to prioritize analyst review.

## Limitations
Public records do not prove wrongdoing. This memo is for anomaly triage only, relies on public-source leads and configured API availability, and may reflect data-quality issues or benign explanations.

## Recommended next validation steps
- Review source award records, modifications, and subaward records.
- Confirm entity identity using UEI, legal name, address, and parent or subsidiary context.
- Validate search-result leads against original source pages before relying on them.
- Document any benign explanation that resolves the contract-data anomaly.

## Safe conclusion
This public-source review identifies review signals only. It does not establish fraud, misconduct, or legal violation.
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
        if analysis["exact_award_match_found"]:
            counts["exact_award"] += 1
        if analysis["relationship_match_found"]:
            counts["relationship"] += 1
        if analysis["local_context_only_evidence_count"] > 0:
            counts["local_context"] += 1
        if analysis["external_corroboration_found"]:
            counts["external_corroboration"] += 1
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
        f"- Candidates with exact award matches: {corroboration_counts.get('exact_award', 0):,}",
        f"- Candidates with relationship-specific matches: {corroboration_counts.get('relationship', 0):,}",
        f"- Candidates with local context only evidence: {corroboration_counts.get('local_context', 0):,}",
        f"- Candidates with Tier 2-eligible external corroboration: {corroboration_counts.get('external_corroboration', 0):,}",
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


def load_existing_enriched(path: Path) -> list[dict[str, Any]]:
    if not path.exists() or path.stat().st_size == 0:
        return []
    try:
        return pd.read_csv(path, dtype="string", keep_default_na=False).fillna("").to_dict("records")
    except (OSError, pd.errors.ParserError, pd.errors.EmptyDataError):
        return []


def load_existing_evidence(path: Path) -> list[dict[str, Any]]:
    if not path.exists() or path.stat().st_size == 0:
        return []
    records: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(item, dict):
            records.append(item)
    return records


def dedupe_enriched_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_candidate: dict[str, dict[str, Any]] = {}
    anonymous: list[dict[str, Any]] = []
    for row in rows:
        candidate_id = str(row.get("candidate_id") or "").strip()
        if not candidate_id:
            anonymous.append(row)
            continue
        by_candidate[candidate_id] = row
    return anonymous + list(by_candidate.values())


def evidence_dedupe_key(item: dict[str, Any]) -> tuple[str, ...]:
    return tuple(
        str(item.get(field) or "")
        for field in [
            "candidate_id",
            "source_name",
            "subject_role",
            "subject_name",
            "query",
            "url",
            "raw_reference",
            "evidence_type",
            "match_basis",
            "status",
            "notes",
        ]
    )


def dedupe_evidence(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[tuple[str, ...]] = set()
    deduped: list[dict[str, Any]] = []
    for item in records:
        key = evidence_dedupe_key(item)
        if key in seen:
            continue
        seen.add(key)
        deduped.append(item)
    return deduped


def tier_counts_from_enriched(rows: list[dict[str, Any]]) -> Counter[str]:
    counts: Counter[str] = Counter()
    for row in rows:
        tier = str(row.get("tier_after_suggested") or "")
        if tier.startswith("Tier 2"):
            counts["tier2"] += 1
        elif tier:
            counts["tier3"] += 1
    return counts


def missing_keys_from_evidence(records: list[dict[str, Any]]) -> list[str]:
    return [
        str(item.get("raw_reference", ""))
        for item in records
        if item.get("status") == "not_checked_missing_api_key" and item.get("raw_reference")
    ]


def enriched_dataframe(enriched_rows: list[dict[str, Any]], input_columns: list[str]) -> pd.DataFrame:
    enriched_df = pd.DataFrame(dedupe_enriched_rows(enriched_rows))
    if not enriched_df.empty:
        internal_detail_cols = set(RELATIONSHIP_DETAIL_COLUMNS) | {f"detail_{col}" for col in RELATIONSHIP_DETAIL_COLUMNS}
        ordered_cols = list(input_columns) + [col for col in OUTPUT_COLUMNS if col not in input_columns]
        extra_cols = [col for col in enriched_df.columns if col not in ordered_cols and col not in internal_detail_cols]
        for col in ordered_cols + extra_cols:
            if col not in enriched_df.columns:
                enriched_df[col] = ""
        enriched_df = enriched_df[ordered_cols + extra_cols]
    return enriched_df


def write_run_outputs(
    output_dir: Path,
    selected: pd.DataFrame,
    input_columns: list[str],
    enriched_rows: list[dict[str, Any]],
    all_evidence: list[dict[str, Any]],
) -> tuple[Path, Path]:
    enriched_path = output_dir / "public_corroboration_enriched.csv"
    evidence_path = output_dir / "public_corroboration_evidence.jsonl"
    enriched_dataframe(enriched_rows, input_columns).to_csv(enriched_path, index=False, quoting=csv.QUOTE_MINIMAL)
    with evidence_path.open("w", encoding="utf-8") as handle:
        for item in dedupe_evidence(all_evidence):
            handle.write(json.dumps(item, sort_keys=True) + "\n")
    write_summary(
        output_dir / "public_corroboration_summary.md",
        selected,
        dedupe_evidence(all_evidence),
        tier_counts_from_enriched(dedupe_enriched_rows(enriched_rows)),
        missing_keys_from_evidence(all_evidence),
    )
    return enriched_path, evidence_path


def write_public_top_outputs(output_dir: Path, enriched_rows: list[dict[str, Any]], top_n: int) -> None:
    enriched_df = pd.DataFrame(dedupe_enriched_rows(enriched_rows))
    if enriched_df.empty:
        top = enriched_df
    else:
        enriched_df = add_typology_scoring(enriched_df)
        top = top_review_candidates(enriched_df, top_n=top_n)
    top.to_csv(output_dir / "top_10_high_priority_candidates.csv", index=False, quoting=csv.QUOTE_MINIMAL)

    memo_lines = [
        "# Top 10 High-Priority Public Corroboration Memos",
        "",
        "These are public-source anomaly triage candidates for analyst review only.",
        "",
    ]
    summary_lines = [
        "# Top 10 High-Priority Summary",
        "",
        "Tier 2 candidates appear first when present, followed by the highest-priority Tier 3 candidates.",
        "",
    ]
    if top.empty:
        memo_lines.append("- No candidates available.")
        summary_lines.append("- No candidates available.")
    for idx, (_, row) in enumerate(top.iterrows(), start=1):
        flags = [part.strip() for part in str(row.get("scoring_feature_names", "") or row.get("flags_fired", "")).split(";") if part.strip()]
        amount = pd.to_numeric(row.get("amount_at_issue", row.get("best_award_amount", "")), errors="coerce")
        amount_text = "amount unknown" if pd.isna(amount) else f"${float(amount):,.2f}"
        amount_source = row.get("amount_at_issue_source", "") or "scoped amount"
        summary_lines.extend(
            [
                f"## {idx}. {row.get('candidate_id', '')}",
                "",
                f"- Entity names: {row.get('entity_name', '')}",
                f"- DHS component: {row.get('dhs_component', '') or row.get('subagency_name', '') or 'not resolved from loaded fields'}",
                f"- Amount at issue used for ranking: {amount_text} ({amount_source})",
                f"- Subaward relationship amount: {format_money_value(first_present(row.get('raw_subaward_amount'), row.get('subaward_amount')))}",
                f"- Matched prime award total: {format_money_value(first_present(row.get('prime_award_total_for_matched_key'), row.get('best_available_prime_value'), row.get('prime_current_total_value')))}",
                f"- Top 3 flags: {'; '.join(flags[:3]) if flags else 'not available'}",
                f"- Evidence status: {row.get('tier_after_suggested', '') or row.get('current_tier', '')}",
                f"- Why it deserves analyst review: {row.get('why_flagged_plain_english', '')}",
                f"- Innocent explanation: {row.get('possible_innocent_explanations', '') or row.get('innocent_explanations_to_test', '')}",
                f"- Next public-source checks: {row.get('unresolved_questions', '') or row.get('recommended_public_checks', '')}",
                "",
            ]
        )
        memo_lines.extend(
            [
                f"## Candidate {idx}: {row.get('candidate_id', '')}",
                "",
                "## Candidate identity",
                f"- Prime: {row.get('prime_awardee_name', '') or row.get('entity_name', '')}",
                f"- Subawardee / relationship if applicable: {row.get('subawardee_name', '') or row.get('entity_name', '')}",
                f"- UEI / CAGE if available: {row.get('entity_uei', '') or row.get('prime_uei', '') or row.get('subawardee_uei', '')}",
                f"- DHS component: {row.get('dhs_component', '') or row.get('subagency_name', '') or 'not resolved from loaded fields'}",
                f"- Award ID / PIID: {row.get('candidate_award_identifiers_used', '')}",
                f"- Amount at issue used for ranking: {amount_text} ({amount_source})",
                f"- Amount reconciliation status: {row.get('amount_reconciliation_status', '') or 'unresolved'}",
                f"- Amount provenance warning: {row.get('amount_reconciliation_warning', '') or 'none'}",
                f"- Prime current total value: {format_money_value(row.get('prime_current_total_value'))}",
                f"- Prime potential total value: {format_money_value(row.get('prime_potential_total_value'))}",
                f"- Raw subaward amount: {format_money_value(first_present(row.get('raw_subaward_amount'), row.get('subaward_amount')))}",
                f"- Deduped cumulative subaward amount: {format_money_value(row.get('deduped_cumulative_subaward_amount'))}",
                f"- Ratio calculation status: {first_present(row.get('ratio_calculation_status')) or 'not available'}",
                f"- Award date: {first_present(row.get('award_date'), row.get('prime_first_action_date'), row.get('subaward_action_date'))}",
                f"- Competition type: {first_present(row.get('extent_competed'), row.get('extent_competed_first_non_empty'))}",
                f"- Set-aside type: {first_present(row.get('type_of_set_aside'), row.get('type_of_set_aside_first_non_empty'))}",
                "",
                "## Why this surfaced",
                f"- {row.get('why_flagged_plain_english', '')}",
                f"- Scoring features: {'; '.join(flags) if flags else 'not available'}",
                "",
                "## Public-source corroboration",
                f"- Official sources: {row.get('public_records_confirm', '')}",
                f"- Watchdog / media sources: {row.get('oversight_status', '')}; {row.get('website_status', '')}",
                f"- Company / SAM / USASpending sources: {row.get('sam_status', '')}; {row.get('usaspending_status', '')}",
                "",
                "## Public operating reality check",
                f"- Public footprint: {row.get('public_footprint_score', '')}",
                f"- Capability alignment: {row.get('capability_alignment_score', '')}",
                f"- Interpretation: {row.get('operating_reality_summary', '')}",
                "- Caution: These are soft public-footprint indicators. They do not establish fraud or misconduct and should be used only to prioritize analyst review.",
                "",
                "## Innocent explanations to test",
                f"- {row.get('possible_innocent_explanations', '') or row.get('innocent_explanations_to_test', '')}",
                "",
                "## Analyst review questions",
                "- Who performed the core work?",
                "- Was there adequate competition?",
                "- Was the award split to avoid review thresholds?",
                "- Were invoices tied to actual deliverables?",
                "- Did the prime meet workshare / limitation-on-subcontracting requirements?",
                "- Are there COI, lobbying, or revolving-door concerns tied to this specific award?",
                "- Do contract file documents justify sole-source or urgency?",
                "",
                "## Safe conclusion",
                "This public-source review identifies review signals only. It does not establish fraud, misconduct, or legal violation.",
                "",
            ]
        )
    safe = "This public-source review identifies review signals only. It does not establish fraud, misconduct, or legal violation."
    summary_lines.extend(["## Safe Conclusion", "", safe, ""])
    (output_dir / "top_10_high_priority_memos.md").write_text("\n".join(memo_lines), encoding="utf-8")
    (output_dir / "top_10_high_priority_summary.md").write_text("\n".join(summary_lines), encoding="utf-8")


def main() -> int:
    args = parse_args()
    worklist_path = Path(args.worklist)
    output_dir = Path(args.output_dir)
    cache_dir = Path(args.cache_dir)
    memo_dir = Path(args.memo_dir) if args.memo_dir else output_dir / "public_corroboration_memos"
    cache_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)
    memo_dir.mkdir(parents=True, exist_ok=True)
    enriched_path = output_dir / "public_corroboration_enriched.csv"
    evidence_path = output_dir / "public_corroboration_evidence.jsonl"

    df = read_worklist(worklist_path)
    df = add_typology_scoring(df, min_award_amount=args.min_award_amount)
    df, removed_non_dhs = filter_dhs(df, dhs_only=args.dhs_only)
    selected, score_col = select_candidates(df, args.limit, args.min_score)
    selected = enrich_with_relationship_details(selected, output_dir)
    existing_enriched_rows = load_existing_enriched(enriched_path) if args.resume else []
    existing_evidence = load_existing_evidence(evidence_path) if args.resume else []
    processed_candidate_ids = {
        str(row.get("candidate_id") or "").strip()
        for row in existing_enriched_rows
        if str(row.get("candidate_id") or "").strip()
    }

    print(f"Loaded worklist rows: {len(df):,}")
    if args.dhs_only:
        print(f"DHS-only filter removed: {removed_non_dhs:,}")
    print(f"Columns: {', '.join(df.columns)}")
    print(f"Priority column: {score_col or 'none'}")
    print(f"Selected candidate count: {len(selected):,}")
    if args.resume:
        print(f"Resume enabled: loaded {len(processed_candidate_ids):,} already enriched candidate IDs.")

    identities = [extract_identity(row) for _, row in selected.iterrows()]
    for identity in identities:
        label = identity.get("entity_name") or "(unnamed)"
        status = "already enriched; skipping" if identity["candidate_id"] in processed_candidate_ids else "pending"
        print(f"Selected: {identity['candidate_id']} | {label} | {status}")

    address_counts = Counter(normalize_address(extract_identity(row).get("address")) for _, row in df.iterrows())

    enriched_rows: list[dict[str, Any]] = dedupe_enriched_rows(existing_enriched_rows)
    all_evidence: list[dict[str, Any]] = dedupe_evidence(existing_evidence)

    selected_pairs = [
        (row, identity)
        for (_, row), identity in zip(selected.iterrows(), identities)
        if not (args.resume and identity["candidate_id"] in processed_candidate_ids)
    ]
    if args.resume and processed_candidate_ids:
        print(f"Resume skip count: {len(selected) - len(selected_pairs):,}")

    for processed_index, (row, identity) in enumerate(selected_pairs, start=1):
        reuse_count = address_counts.get(normalize_address(identity.get("address")), 0)
        evidence, _official_domain = collect_evidence(identity, reuse_count, args.offline, args.sleep_seconds)
        all_evidence.extend(evidence)
        all_evidence = dedupe_evidence(all_evidence)
        cache_path = cache_dir / f"{safe_filename(identity['candidate_id'])}.json"
        cache_path.write_text(json.dumps(evidence, indent=2, sort_keys=True), encoding="utf-8")

        confirms, not_confirms = summarize_confirmations(evidence)
        tests = explanation_tests(evidence)
        tier_after, tier_rationale = suggest_tier(evidence)
        corroboration = evidence_corroboration_analysis(evidence)
        operating_reality = public_operating_reality.evaluate({**row.to_dict(), **identity, **(identity.get("detail_fields") or {})}, evidence)
        hard_anomaly = hard_contract_anomaly_present({**row.to_dict(), **(identity.get("detail_fields") or {})})
        operating_flat = flatten_operating_reality(operating_reality, hard_anomaly)
        statuses = {col: source_status(evidence, source) for source, col in SOURCE_STATUS_COLUMNS.items()}
        sources_with_matches = sorted({item.get("source_name", "") for item in evidence if item.get("matched")})
        unresolved = unresolved_questions(identity, evidence)

        enriched = row.to_dict()
        enriched.update(statuses)
        enriched.update(agency_fields_from_identity(identity))
        enriched.update(operating_flat)
        details = identity.get("detail_fields") or {}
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
                "exact_award_match_found": yes_no(corroboration["exact_award_match_found"]).lower(),
                "relationship_match_found": yes_no(corroboration["relationship_match_found"]).lower(),
                "anomaly_context_match_found": yes_no(corroboration["anomaly_context_match_found"]).lower(),
                "candidate_award_identifiers_used": "; ".join(identity.get("award_identifiers") or []),
                "candidate_relationship_identifiers_used": "; ".join(identity.get("relationship_identifiers") or []),
                "usaspending_exact_match_count": str(corroboration["usaspending_exact_match_count"]),
                "usaspending_relationship_match_count": str(corroboration["usaspending_relationship_match_count"]),
                "external_corroboration_found": yes_no(corroboration["external_corroboration_found"]).lower(),
                "local_context_only_evidence_count": str(corroboration["local_context_only_evidence_count"]),
                "external_checked_evidence_count": str(corroboration["external_checked_evidence_count"]),
                "tier2_eligible_evidence_count": str(corroboration["tier2_eligible_evidence_count"]),
                "possible_innocent_explanations": "; ".join(POSSIBLE_INNOCENT_EXPLANATIONS),
                "innocent_explanations_tested": json.dumps(tests, sort_keys=True),
                "unresolved_questions": "; ".join(unresolved),
                "tier_before": "Tier 3 - contract-data candidate only",
                "tier_after_suggested": tier_after,
                "tier_change_rationale": tier_rationale,
                "analyst_review_required": "yes",
                "prime_current_total_value": details.get("prime_current_total_value_of_award") or details.get("prime_award_amount") or "",
                "prime_potential_total_value": details.get("prime_potential_total_value_of_award") or "",
                "raw_subaward_amount": details.get("raw_subaward_amount") or details.get("subaward_amount") or row.get("subaward_amount", ""),
                "deduped_cumulative_subaward_amount": details.get("deduped_cumulative_subaward_amount") or details.get("cumulative_subawards_for_loaded_prime") or "",
                "subaward_to_prime_ratio_raw": details.get("subaward_to_prime_ratio_raw") or details.get("subaward_to_prime_ratio") or "",
                "subaward_to_prime_ratio_deduped": details.get("subaward_to_prime_ratio_deduped") or details.get("pass_through_ratio") or "",
                "ratio_calculation_status": details.get("ratio_calculation_status") or "",
                "excluded_duplicate_self_subaward_amount": details.get("excluded_duplicate_self_subaward_amount") or "",
                "zero_dollar_same_uei_artifact": yes_no(bool(details.get("zero_dollar_same_uei_artifact") or details.get("same_uei_zero_dollar_data_quality_artifact"))).lower(),
            }
        )
        for col in OUTPUT_COLUMNS:
            enriched.setdefault(col, "")
        enriched_rows.append(enriched)
        enriched_rows = dedupe_enriched_rows(enriched_rows)

        memo_path = memo_dir / f"{safe_filename(identity['candidate_id'])}.md"
        write_memo(memo_path, identity, evidence, confirms, not_confirms, tests, tier_after, tier_rationale, operating_reality)
        write_run_outputs(output_dir, selected, list(df.columns), enriched_rows, all_evidence)
        print(f"Processed {processed_index:,}/{len(selected_pairs):,}: {identity['candidate_id']}")

    enriched_path, evidence_path = write_run_outputs(output_dir, selected, list(df.columns), enriched_rows, all_evidence)
    write_public_top_outputs(output_dir, enriched_rows, args.top_n)
    tier_counts = tier_counts_from_enriched(dedupe_enriched_rows(enriched_rows))

    if not args.offline:
        usaspending_evidence = [item for item in all_evidence if item.get("source_name") == "USASpending"]
        usaspending_request_evidence = [item for item in usaspending_evidence if item.get("status") != "checked_local_usaspending_subaward_data"]
        usaspending_requests = {
            (
                item.get("candidate_id", ""),
                item.get("subject_role", ""),
                item.get("subject_name", ""),
                item.get("query", ""),
            )
            for item in usaspending_request_evidence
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
    print(f"Wrote top candidates: {output_dir / 'top_10_high_priority_candidates.csv'}")
    print(f"Wrote top memos: {output_dir / 'top_10_high_priority_memos.md'}")
    print(f"Wrote top summary: {output_dir / 'top_10_high_priority_summary.md'}")
    print(f"Wrote memos: {memo_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
