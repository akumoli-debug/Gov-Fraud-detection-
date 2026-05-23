#!/usr/bin/env python3
"""Merge prime/subaward pipeline outputs into a public corroboration worklist.

The scoring here is intentionally conservative. It ranks candidates for review
from contract-data signals, but it does not infer wrongdoing. Tier 1 and Tier 2
are reserved for later analyst-filled public corroboration fields.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import sys
from pathlib import Path
from typing import Any

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.triage_features import add_typology_scoring, filter_dhs, top_review_candidates
from src.amount_reconciliation import reconcile_dataframe


REVIEW_LANGUAGE = (
    "This worklist is public-source anomaly triage only. It identifies candidates "
    "for review, requires corroboration, and preserves innocent-explanation testing."
)

MASTER_COLUMNS = [
    "candidate_id",
    "entity_name",
    "entity_uei",
    "candidate_type",
    "flag_groups_hit",
    "flags_fired",
    "anomaly_score",
    "evidence_grade_current",
    "current_tier",
    "why_flagged_plain_english",
    "false_positive_risk",
    "innocent_explanations_to_test",
    "recommended_public_checks",
    "dhs_contract",
    "dhs_component",
    "best_award_amount",
    "amount_at_issue",
    "amount_at_issue_source",
    "amount_at_issue_basis",
    "amount_at_issue_award_key",
    "amount_at_issue_piid",
    "matched_prime_award_unique_key",
    "matched_prime_piid",
    "prime_award_total_for_matched_key",
    "amount_reconciliation_status",
    "amount_reconciliation_warning",
    "conflicting_prime_or_entity_amount",
    "amount_unknown",
    "amount_meets_min_award",
    "near_threshold_flag",
    "nearest_threshold",
    "threshold_distance_pct",
    "same_vendor_near_threshold_count",
    "possible_split_pattern",
    "subaward_to_prime_ratio",
    "subaward_to_prime_ratio_raw",
    "subaward_to_prime_ratio_deduped",
    "ratio_calculation_status",
    "deduped_cumulative_subaward_amount",
    "excluded_duplicate_self_subaward_amount",
    "zero_dollar_same_uei_artifact",
    "repeated_partner_count",
    "pass_through_review_flag",
    "workshare_review_needed",
    "scoring_feature_names",
    "scoring_features_json",
    "typology_score",
    "high_value_score",
    "innocent_explanation_discount",
    "priority_score",
]

PASSTHROUGH_COLUMNS = [
    "prime_award_unique_key",
    "contract_award_unique_key",
    "prime_award_piid",
    "subaward_unique_key",
    "subaward_number",
    "prime_awardee_name",
    "prime_awardee_uei",
    "subawardee_name",
    "subawardee_uei",
    "recipient_name",
    "recipient_uei",
    "agencies",
    "awarding_agency_name",
    "awarding_agency_name_first_non_empty",
    "awarding_sub_agency_name",
    "awarding_sub_agency_name_first_non_empty",
    "funding_agency_name",
    "funding_sub_agency_name",
    "prime_award_awarding_agency_name",
    "prime_award_awarding_sub_agency_name",
    "prime_award_awarding_office_name",
    "prime_award_funding_agency_name",
    "prime_award_funding_sub_agency_name",
    "best_available_value",
    "best_available_prime_value",
    "total_dollars",
    "subaward_amount",
    "prime_award_total_for_matched_key",
    "raw_subaward_amount",
    "_subaward_amount",
    "current_total_value_of_award",
    "potential_total_value_of_award",
    "total_dollars_obligated",
    "prime_current_total_value_of_award",
    "prime_total_dollars_obligated",
    "prime_federal_action_obligation_sum",
    "first_action_date",
    "latest_action_date",
    "prime_first_action_date",
    "subaward_action_date",
    "extent_competed",
    "extent_competed_first_non_empty",
    "type_of_set_aside",
    "type_of_set_aside_first_non_empty",
    "number_of_offers_received",
    "flag_not_competed",
    "flag_sole_source",
    "flag_limited_competition",
    "flag_one_offer",
    "flag_many_modifications",
    "prime_thin_history_subcontracts_core_work",
    "data_quality_warning",
    "pass_through_ratio",
    "subaward_to_prime_ratio",
    "subaward_to_prime_ratio_raw",
    "subaward_to_prime_ratio_deduped",
    "ratio_calculation_status",
    "deduped_cumulative_subaward_amount",
    "excluded_duplicate_self_subaward_amount",
    "zero_dollar_subaward_record",
    "same_uei_zero_dollar_data_quality_artifact",
    "zero_dollar_same_uei_artifact",
    "repeated_partner_count",
    "pass_through_review_flag",
    "workshare_review_needed",
    "probable_duplicate_self_reporting_artifact",
    "excluded_from_cumulative_subaward_totals",
    "excluded_from_ratio",
    "exclusion_reason",
    "subaward_amount_counted_for_cumulative",
    "near_threshold_flag",
    "nearest_threshold",
    "threshold_distance_pct",
    "same_vendor_near_threshold_count",
    "possible_split_pattern",
    "naics_code",
    "naics_code_first_non_empty",
    "naics_description",
    "naics_description_first_non_empty",
    "product_or_service_code",
    "product_or_service_code_first_non_empty",
    "product_or_service_code_description",
    "product_or_service_code_description_first_non_empty",
    "prime_award_base_transaction_description",
    "subaward_description",
]
for _col in PASSTHROUGH_COLUMNS:
    if _col not in MASTER_COLUMNS:
        MASTER_COLUMNS.append(_col)

WORKLIST_PUBLIC_FIELDS = [
    "state_sos_status",
    "incorporation_date",
    "registered_agent",
    "officers",
    "sam_entity_status",
    "sam_exclusion_match",
    "usaspending_full_history",
    "fpds_crosscheck",
    "sba_dsbs_status",
    "address_property_type",
    "google_maps_observation",
    "wayback_website_history",
    "whois_domain_age",
    "reverse_image_check",
    "claimed_client_partner_check",
    "courtlistener_pacer_check",
    "oversight_gov_check",
    "gao_bid_protest_check",
    "adverse_media_check",
    "analyst_notes",
    "innocent_explanations_ruled_out",
    "confidence_tier_after_review",
]

BOOLEAN_TRUE = {"1", "TRUE", "T", "YES", "Y"}
BOOLEAN_FALSE = {"0", "FALSE", "F", "NO", "N", ""}

FLAG_GROUP_PATTERNS = {
    "shared_ownership_or_control": [
        "same_prime_and_sub_uei",
        "same_prime_and_sub_parent_uei",
        "same_prime_and_sub_normalized_address",
        "officer_overlap_prime_sub",
        "shares_address",
        "shares_officer",
        "shares_parent",
        "same_uei",
        "same_registered_agent",
        "common_address",
        "common_officer",
        "related_party",
    ],
    "timing": [
        "subaward_before_prime_action_date",
        "award_date_anomaly",
        "registration_after_award",
        "late_registration",
        "thin_history",
        "new_entity",
    ],
    "value_or_pass_through": [
        "subaward_amount_exceeds_loaded_prime_value",
        "cumulative_subawards_exceed_prime_value",
        "high_pass_through_ratio",
        "high_pass_through_ratio_80",
        "high_pass_through_ratio_95",
        "high_pass_through_ratio_100",
        "amount_outlier",
        "obligation_spike",
        "price_outlier",
    ],
    "set_aside_or_eligibility": [
        "prime_setaside_with_large_noneligible_subawardee",
        "setaside",
        "noneligible",
        "sba",
        "dsbs",
        "eligibility",
    ],
    "competition_or_procurement": [
        "prime_weak_competition_supporting_signal",
        "limited_competition",
        "not_competed",
        "sole_source",
        "competition",
    ],
    "capability_or_core_work": [
        "prime_thin_history_subcontracts_core_work",
        "capability_mismatch",
        "core_work",
        "naics_mismatch",
        "psc_mismatch",
    ],
    "network_reuse_or_cluster": [
        "subawardee_officer_reused_across_many_subawardees",
        "officer_cluster",
        "address_cluster",
        "reused",
        "network_degree",
    ],
    "data_quality": [
        "data_quality_warning",
        "unmatched",
        "missing_prime_parts",
        "incomplete",
        "value_inconsistent",
    ],
}

LOW_RISK_PRIME_MODELS = [
    "systems integrator",
    "construction manager",
    "disaster-response prime",
    "large prime subcontracting model",
    "normal teaming arrangement",
    "mentor-protege or joint venture context",
]

DEFAULT_PUBLIC_CHECKS = (
    "Check USASpending full transaction history; FPDS award notice and modifications; "
    "SAM.gov registration, representations, certifications, and exclusions; SBA DSBS "
    "where set-aside eligibility is relevant; state business registry officers, "
    "registered agent, status, and incorporation date; address/property context; "
    "website/domain history; oversight, GAO bid protest, and public court/media sources."
)


def read_csv_or_empty(path: Path) -> tuple[pd.DataFrame, str | None]:
    if not path.exists():
        return pd.DataFrame(), f"Missing input: {path}"
    try:
        if path.stat().st_size == 0:
            return pd.DataFrame(), f"Input is empty: {path}"
        return pd.read_csv(path, dtype="string", keep_default_na=False), None
    except pd.errors.EmptyDataError:
        return pd.DataFrame(), f"Input has no parseable rows or header: {path}"


def stable_id(prefix: str, *parts: Any) -> str:
    raw = "|".join(str(part or "") for part in parts)
    return f"{prefix}-{hashlib.sha1(raw.encode('utf-8')).hexdigest()[:12]}"


def as_bool(value: Any) -> bool:
    if pd.isna(value):
        return False
    text = str(value).strip().upper()
    if text in BOOLEAN_TRUE:
        return True
    if text in BOOLEAN_FALSE:
        return False
    return bool(text) and text not in {"NAN", "NONE", "<NA>"}


def get_first(row: pd.Series, candidates: list[str], default: str = "") -> str:
    for col in candidates:
        if col in row.index:
            value = row.get(col)
            if pd.notna(value) and str(value).strip():
                return str(value).strip()
    return default


def fired_flags(row: pd.Series) -> list[str]:
    flags: list[str] = []
    known_flag_patterns = [pattern for patterns in FLAG_GROUP_PATTERNS.values() for pattern in patterns]
    for col, value in row.items():
        lowered = str(col).lower()
        if lowered.startswith("_"):
            continue
        if lowered in {"why_surfaced", "why_flagged", "recommended_public_checks", "innocent_explanations_to_test"}:
            continue
        likely_flag = (
            lowered.startswith("flag_")
            or lowered.endswith("_flag")
            or lowered.startswith("is_")
            or any(token in lowered for token in ["warning", "anomaly", "exceed", "overlap", "same_", "high_", "weak_", "thin_", "unmatched", "mismatch"])
            or any(pattern in lowered for pattern in known_flag_patterns)
        )
        if likely_flag and as_bool(value):
            flags.append(col)

    existing_reason = get_first(row, ["why_surfaced", "why_flagged_plain_english", "why_flagged", "finding_reason"])
    if not flags and existing_reason:
        flags.append("pipeline_candidate_reason")
    return sorted(set(flags))


def flag_groups_for(flags: list[str]) -> list[str]:
    groups: list[str] = []
    lowered_flags = [flag.lower() for flag in flags]
    for group, patterns in FLAG_GROUP_PATTERNS.items():
        if any(any(pattern in flag for pattern in patterns) for flag in lowered_flags):
            groups.append(group)
    return groups


def score_candidate(flags: list[str], groups: list[str], candidate_type: str) -> int:
    breadth = min(len(groups), 6) * 12
    depth = min(len(flags), 10) * 4
    relationship_bonus = 8 if candidate_type in {"relationship", "address_cluster", "officer_cluster"} else 0
    data_quality_penalty = 15 if "data_quality" in groups and len(groups) <= 2 else 0
    return max(0, min(100, 10 + breadth + depth + relationship_bonus - data_quality_penalty))


def evidence_grade_and_tier(row: dict[str, Any]) -> tuple[str, str]:
    public_fields = [field for field in WORKLIST_PUBLIC_FIELDS if field in row and str(row.get(field, "")).strip()]
    official_text = " ".join(str(row.get(field, "")) for field in public_fields).upper()
    official_terms = ["DOJ", "DHS OIG", "SAM EXCLUSION", "DEBAR", "COURTLISTENER", "GAO SUSTAINED", "SETTLEMENT", "INDICTMENT", "JUDGMENT"]
    if public_fields and any(term in official_text for term in official_terms):
        return "OFFICIAL_SOURCE_HISTORY_FOUND_REQUIRES_ANALYST_REVIEW", "Tier 1-eligible official-source history found"
    if public_fields:
        return "PUBLIC_CORROBORATION_REQUIRES_REVIEW", "Tier 2 - public-source corroboration found, requires analyst review"
    return "CONTRACT_DATA_ONLY_REQUIRES_PUBLIC_CORROBORATION", "Tier 3 - contract-data candidate only"


def false_positive_risk(groups: list[str]) -> str:
    risks = [
        "Contract-data-only signals can reflect reporting lag, incomplete prime parts, or source-field normalization issues.",
        "High subcontracting can be ordinary for " + ", ".join(LOW_RISK_PRIME_MODELS) + ".",
    ]
    if "shared_ownership_or_control" in groups:
        risks.append("Shared addresses, parents, or names can reflect affiliates, shared office suites, registered agents, or joint ventures.")
    if "set_aside_or_eligibility" in groups:
        risks.append("Set-aside eligibility may be recorded under an affiliate, mentor-protege structure, or separate certification source.")
    if "data_quality" in groups:
        risks.append("Data-quality warning must be resolved before any substantive interpretation.")
    return " ".join(risks)


def normalize_public_checks(existing: str) -> str:
    if existing:
        return existing
    return DEFAULT_PUBLIC_CHECKS


def build_prime_candidates(prime_entities: pd.DataFrame, prime_candidates: pd.DataFrame) -> list[dict[str, Any]]:
    if prime_candidates.empty:
        return []
    rows: list[dict[str, Any]] = []
    for _, row in prime_candidates.iterrows():
        flags = fired_flags(row)
        groups = flag_groups_for(flags)
        name = get_first(row, ["entity_name", "prime_awardee_name", "recipient_name", "awardee_or_recipient_legal_business_name", "normalized_entity_name"])
        uei = get_first(row, ["entity_uei", "prime_awardee_uei", "recipient_uei", "awardee_or_recipient_uei", "normalized_entity_uei"])
        candidate_type = "entity" if get_first(row, ["award_count", "total_dollars"]) else "prime"
        rows.append(
            candidate_row(
                candidate_id=stable_id("prime", uei, name, get_first(row, ["contract_award_unique_key", "award_id"])),
                entity_name=name,
                entity_uei=uei,
                candidate_type=candidate_type,
                flags=flags,
                groups=groups,
                why=get_first(row, ["why_flagged_plain_english", "why_surfaced", "why_flagged", "finding_reason"]),
                innocent=get_first(row, ["innocent_explanations_to_test", "innocent_explanations"]),
                checks=get_first(row, ["recommended_public_checks", "public_sources_to_check_next"]),
                source_row=row,
            )
        )
    return rows


def build_relationship_candidates(subaward_scored: pd.DataFrame, subaward_candidates: pd.DataFrame) -> list[dict[str, Any]]:
    source = subaward_candidates if not subaward_candidates.empty else candidate_subset(subaward_scored)
    rows: list[dict[str, Any]] = []
    for _, row in source.iterrows():
        flags = fired_flags(row)
        groups = flag_groups_for(flags)
        prime_name = get_first(row, ["prime_awardee_name", "normalized_prime_awardee_name"])
        sub_name = get_first(row, ["subawardee_name", "normalized_subawardee_name"])
        sub_uei = get_first(row, ["subawardee_uei", "normalized_subawardee_uei"])
        label = f"{prime_name} -> {sub_name}".strip(" ->")
        rows.append(
            candidate_row(
                candidate_id=stable_id(
                    "relationship",
                    get_first(row, ["prime_award_unique_key"]),
                    get_first(row, ["subaward_unique_key"]),
                    prime_name,
                    sub_name,
                ),
                entity_name=label,
                entity_uei=sub_uei,
                candidate_type="relationship",
                flags=flags,
                groups=groups,
                why=get_first(row, ["why_flagged_plain_english", "why_surfaced", "finding_reason"]),
                innocent=get_first(row, ["innocent_explanations_to_test", "innocent_explanations"]),
                checks=get_first(row, ["recommended_public_checks", "public_sources_to_check_next"]),
                source_row=row,
            )
        )
    return rows


def candidate_subset(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty or "relationship_review_category" not in df.columns:
        return pd.DataFrame()
    mask = df["relationship_review_category"].astype(str).str.contains("CANDIDATE|DATA_QUALITY", case=False, regex=True)
    return df[mask].copy()


def build_cluster_candidates(nodes: pd.DataFrame, edges: pd.DataFrame) -> list[dict[str, Any]]:
    if nodes.empty or edges.empty or "node_id" not in nodes.columns:
        return []
    if "edge_type" not in edges.columns or "target_node_id" not in edges.columns or "source_node_id" not in edges.columns:
        return []

    node_lookup = nodes.set_index("node_id").to_dict("index")
    rows: list[dict[str, Any]] = []
    cluster_specs = [
        ("address_cluster", "address", "SHARES_ADDRESS"),
        ("officer_cluster", "officer_name", "SHARES_OFFICER"),
    ]
    for candidate_type, node_type, edge_type in cluster_specs:
        cluster_nodes = nodes[nodes.get("node_type", pd.Series(dtype="object")).astype(str).eq(node_type)]
        for _, node in cluster_nodes.iterrows():
            node_id = str(node.get("node_id", ""))
            incident = edges[(edges["target_node_id"].astype(str).eq(node_id)) & (edges["edge_type"].astype(str).eq(edge_type))]
            connected_entities = incident["source_node_id"].dropna().astype(str).nunique()
            if connected_entities < 2:
                continue
            flags = [candidate_type, f"network_degree_{connected_entities}"]
            groups = flag_groups_for(flags)
            label = str(node.get("label", node_id))
            entity_names = [
                str(node_lookup.get(src, {}).get("label", src))
                for src in incident["source_node_id"].dropna().astype(str).drop_duplicates().head(6)
            ]
            rows.append(
                candidate_row(
                    candidate_id=stable_id(candidate_type, node_id),
                    entity_name=label,
                    entity_uei="",
                    candidate_type=candidate_type,
                    flags=flags,
                    groups=groups,
                    why=f"{label} connects {connected_entities} loaded entities in the contract network: {', '.join(entity_names)}.",
                    innocent="Shared addresses or officers can reflect co-working locations, registered agents, subsidiaries, affiliates, joint ventures, clerical reuse, or stale public data.",
                    checks=DEFAULT_PUBLIC_CHECKS,
                )
            )
    return rows


def candidate_row(
    candidate_id: str,
    entity_name: str,
    entity_uei: str,
    candidate_type: str,
    flags: list[str],
    groups: list[str],
    why: str,
    innocent: str,
    checks: str,
    source_row: pd.Series | None = None,
) -> dict[str, Any]:
    if not why:
        why = "Loaded contract data produced one or more review signals requiring public-source corroboration."
    if not innocent:
        innocent = (
            "Normal subcontracting, teaming, affiliate relationships, reporting lag, incomplete source files, "
            "and entity/address normalization collisions should be tested before escalation."
        )
    row = {
        "candidate_id": candidate_id,
        "entity_name": entity_name,
        "entity_uei": entity_uei,
        "candidate_type": candidate_type,
        "flag_groups_hit": "; ".join(groups),
        "flags_fired": "; ".join(flags),
        "anomaly_score": score_candidate(flags, groups, candidate_type),
        "why_flagged_plain_english": why,
        "false_positive_risk": false_positive_risk(groups),
        "innocent_explanations_to_test": innocent,
        "recommended_public_checks": normalize_public_checks(checks),
    }
    evidence, tier = evidence_grade_and_tier(row)
    row["evidence_grade_current"] = evidence
    row["current_tier"] = tier
    if source_row is not None:
        for col in PASSTHROUGH_COLUMNS:
            if col in source_row.index and col not in row:
                row[col] = source_row.get(col, "")
    return row


def dedupe_and_sort(rows: list[dict[str, Any]]) -> pd.DataFrame:
    if not rows:
        return pd.DataFrame(columns=MASTER_COLUMNS)
    df = pd.DataFrame(rows)
    if "priority_score" in df.columns:
        df = df.sort_values("priority_score", ascending=False)
    else:
        df = df.sort_values("anomaly_score", ascending=False)
    df = df.drop_duplicates(subset=["candidate_id"], keep="first")
    for col in MASTER_COLUMNS:
        if col not in df.columns:
            df[col] = ""
    return df[MASTER_COLUMNS].sort_values(["priority_score", "anomaly_score", "candidate_id"], ascending=[False, False, True])


def build_worklist(master: pd.DataFrame, max_candidates: int | None = None, min_award_amount: float = 1_000_000) -> pd.DataFrame:
    base = master.copy()
    if "amount_meets_min_award" in base.columns and "amount_unknown" in base.columns:
        meets = base["amount_meets_min_award"].astype(str).str.lower().isin({"true", "1", "yes"})
        unknown = base["amount_unknown"].astype(str).str.lower().isin({"true", "1", "yes"})
        base = base[meets | unknown].copy()
    if max_candidates is not None:
        base = base.head(max(max_candidates, 0)).copy()
    for field in WORKLIST_PUBLIC_FIELDS:
        base[field] = ""
    return base[list(master.columns) + WORKLIST_PUBLIC_FIELDS]


def write_csv(df: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False, quoting=csv.QUOTE_MINIMAL)


def write_referral_template(path: Path) -> None:
    text = """# Referral Memo Template

## Candidate

Name / UEI / candidate ID:

## Executive summary

Use neutral language. Describe why this is a candidate for review and what corroboration exists.

## What the contract data showed

Summarize contract-data flags, dates, amounts, relationships, and source files.

## What public records corroborated

List verified public records only, with dates accessed and links or screenshot references.

## What public records did NOT corroborate

List searched sources that did not support the contract-data concern or returned conflicting information.

## Innocent explanations considered

List plausible benign explanations, including normal subcontracting, affiliates, teaming, mentor-protege or joint venture structures, heavy-subcontracting prime models, reporting lag, and data-quality issues.

## Innocent explanations ruled out

Only include explanations that were tested and reasonably disconfirmed by public records.

## Remaining uncertainty

State unresolved gaps, missing documents, ambiguous records, and limits of public-source review.

## Confidence tier

Tier 3: contract-data candidate only. Tier 2: public corroboration started. Tier 1: verified public corroboration and innocent explanations reasonably ruled out.

## Recommended next step

Recommend public-source follow-up, analyst review, source refresh, or no further action.

## Appendix: source links and screenshots

Include source title, URL, date accessed, screenshot filename, and short note.
"""
    path.write_text(text, encoding="utf-8")


def write_executive_summary(path: Path, master: pd.DataFrame, nodes: pd.DataFrame, input_warnings: list[str]) -> None:
    total_entities = 0
    if not nodes.empty and "node_type" in nodes.columns:
        total_entities = nodes[nodes["node_type"].astype(str).str.contains("entity|address|officer", case=False, regex=True)].shape[0]
    if total_entities == 0:
        entity_cols = [col for col in ["entity_uei", "entity_name"] if col in master.columns]
        total_entities = master[entity_cols].drop_duplicates().shape[0] if entity_cols else 0

    tier3 = master["current_tier"].astype(str).str.startswith("Tier 3").sum() if not master.empty else 0
    requires_public = master["evidence_grade_current"].astype(str).str.contains("REQUIRES_PUBLIC", case=False, regex=False).sum() if not master.empty else 0
    strongest_patterns = strongest_pattern_lines(master)
    false_positive_risks = [
        "Contract-data-only candidates cannot exceed Tier 3.",
        "High pass-through can be normal for systems integrators, construction managers, disaster-response primes, and large primes.",
        "Shared addresses/officers may reflect affiliates, registered agents, shared offices, or source normalization collisions.",
        "Missing prime parts and stale source fields can create apparent mismatches that require source validation.",
    ]

    lines = [
        "# Executive Summary",
        "",
        REVIEW_LANGUAGE,
        "",
        "## Counts",
        "",
        f"- Total entities analyzed: {total_entities:,}",
        f"- Total candidate entities/relationships/clusters: {len(master):,}",
        f"- Tier 3 contract-only candidates: {tier3:,}",
        f"- Candidates requiring public corroboration: {requires_public:,}",
        "",
        "## Strongest Patterns",
        "",
        *(strongest_patterns if strongest_patterns else ["- No candidate patterns were available from loaded inputs."]),
        "",
        "## Biggest False-Positive Risks",
        "",
        *[f"- {risk}" for risk in false_positive_risks],
        "",
        "## Next Steps",
        "",
        "- Fill the public corroboration worklist from public records before changing any confidence tier.",
        "- Keep candidates at Tier 3 until public corroboration is documented.",
        "- Move to Tier 2 only after at least one public corroboration field is filled and source-linked.",
        "- Move to Tier 1 only after verified public corroboration and explicit disconfirmation of innocent explanations.",
        "- Resolve data-quality warnings, especially missing prime parts, before interpreting unmatched records or value mismatches.",
        "",
        "## Input Warnings",
        "",
        *([f"- {warning}" for warning in input_warnings] if input_warnings else ["- None."]),
        "",
    ]
    path.write_text("\n".join(lines), encoding="utf-8")


def feature_names(row: pd.Series) -> list[str]:
    names = str(row.get("scoring_feature_names", "")).split(";")
    return [name.strip() for name in names if name.strip()]


def amount_context_lines(row: pd.Series) -> list[str]:
    candidate_type = str(row.get("candidate_type", "")).lower()
    amount = pd.to_numeric(row.get("amount_at_issue", row.get("best_award_amount", "")), errors="coerce")
    amount_text = "amount unknown" if pd.isna(amount) else f"${float(amount):,.2f}"
    source = row.get("amount_at_issue_source", "") or "unresolved"
    lines = [f"- Amount at issue used for ranking: {amount_text} ({source})"]
    if candidate_type == "relationship":
        subaward_amount = pd.to_numeric(row.get("subaward_amount", row.get("raw_subaward_amount", "")), errors="coerce")
        prime_total = pd.to_numeric(row.get("prime_award_total_for_matched_key", row.get("best_available_prime_value", "")), errors="coerce")
        lines.append(f"- Subaward relationship amount: {'not available' if pd.isna(subaward_amount) else f'${float(subaward_amount):,.2f}'}")
        lines.append(f"- Matched prime award total: {'not available' if pd.isna(prime_total) else f'${float(prime_total):,.2f}'}")
    elif candidate_type == "entity":
        lines.append(f"- Entity aggregate exposure: {amount_text}")
    else:
        lines.append(f"- Prime award total/current/potential amount: {amount_text}")
    warning = str(row.get("amount_reconciliation_warning", "") or "").strip()
    if warning:
        lines.append(f"- Amount provenance warning: {warning}")
    return lines


def write_top_10_summary(path: Path, top: pd.DataFrame) -> None:
    lines = [
        "# Top 10 High-Priority Candidates",
        "",
        REVIEW_LANGUAGE,
        "",
        "Tier 2 candidates appear first when present, followed by the highest-priority Tier 3 candidates. This list is ranked after the full candidate file is scored.",
        "",
    ]
    if top.empty:
        lines.append("- No candidates available.")
    for idx, (_, row) in enumerate(top.iterrows(), start=1):
        flags = feature_names(row)[:3] or str(row.get("flags_fired", "")).split(";")[:3]
        lines.extend(
            [
                f"## {idx}. {row.get('candidate_id', '')}",
                "",
                f"- Entity names: {row.get('entity_name', '')}",
                f"- DHS component: {row.get('dhs_component', '') or 'DHS component not resolved from loaded fields'}",
                *amount_context_lines(row),
                f"- Top flags: {'; '.join(flag.strip() for flag in flags if str(flag).strip()) or 'not available'}",
                f"- Evidence status: {row.get('current_tier', '')}",
                f"- Why analyst review: {row.get('why_flagged_plain_english', '')}",
                f"- Innocent explanation: {row.get('innocent_explanations_to_test', '')}",
                f"- Next public-source checks: {row.get('recommended_public_checks', '')}",
                "",
            ]
        )
    lines.extend(
        [
            "## Safe Conclusion",
            "",
            "This public-source review identifies review signals only. It does not establish fraud, misconduct, or legal violation.",
            "",
        ]
    )
    path.write_text("\n".join(lines), encoding="utf-8")


def write_top_10_memos(path: Path, top: pd.DataFrame) -> None:
    lines = [
        "# Top 10 High-Priority Analyst Memos",
        "",
        REVIEW_LANGUAGE,
        "",
    ]
    if top.empty:
        lines.append("- No candidates available.")
    for idx, (_, row) in enumerate(top.iterrows(), start=1):
        amount = pd.to_numeric(row.get("amount_at_issue", row.get("best_award_amount", "")), errors="coerce")
        amount_text = "amount unknown" if pd.isna(amount) else f"${float(amount):,.2f}"
        prime_value = pd.to_numeric(row.get("prime_award_total_for_matched_key", row.get("prime_current_total_value_of_award", row.get("best_available_prime_value", ""))), errors="coerce")
        prime_value_text = "not available" if pd.isna(prime_value) else f"${float(prime_value):,.2f}"
        subaward_amount = pd.to_numeric(row.get("raw_subaward_amount", row.get("subaward_amount", "")), errors="coerce")
        subaward_amount_text = "not available" if pd.isna(subaward_amount) else f"${float(subaward_amount):,.2f}"
        deduped_amount = pd.to_numeric(row.get("deduped_cumulative_subaward_amount", ""), errors="coerce")
        deduped_amount_text = "not available" if pd.isna(deduped_amount) else f"${float(deduped_amount):,.2f}"
        typologies = feature_names(row)
        lines.extend(
            [
                f"## Memo {idx}: {row.get('candidate_id', '')}",
                "",
                "## Candidate identity",
                f"- Prime: {row.get('prime_awardee_name', '') or row.get('recipient_name', '') or row.get('entity_name', '')}",
                f"- Subawardee / relationship if applicable: {row.get('subawardee_name', '') or row.get('entity_name', '')}",
                f"- UEI / CAGE if available: {row.get('entity_uei', '') or row.get('prime_awardee_uei', '') or row.get('subawardee_uei', '')}",
                f"- DHS component: {row.get('dhs_component', '') or 'not resolved from loaded fields'}",
                f"- Award ID / PIID: {row.get('prime_award_unique_key', '') or row.get('contract_award_unique_key', '') or row.get('prime_award_piid', '')}",
                f"- Amount at issue used for ranking: {amount_text} ({row.get('amount_at_issue_source', '') or 'unresolved'})",
                f"- Prime current total value: {prime_value_text}",
                f"- Subaward relationship amount: {subaward_amount_text}",
                f"- Deduped cumulative subaward amount: {deduped_amount_text}",
                f"- Amount reconciliation status: {row.get('amount_reconciliation_status', '') or 'unresolved'}",
                f"- Amount provenance warning: {row.get('amount_reconciliation_warning', '') or 'none'}",
                f"- Ratio calculation status: {row.get('ratio_calculation_status', '') or 'not available'}",
                f"- Award date: {row.get('first_action_date', '') or row.get('prime_first_action_date', '') or row.get('subaward_action_date', '')}",
                f"- Competition type: {row.get('extent_competed', '') or row.get('extent_competed_first_non_empty', '')}",
                f"- Set-aside type: {row.get('type_of_set_aside', '') or row.get('type_of_set_aside_first_non_empty', '')}",
                "",
                "## Why this surfaced",
                f"- {row.get('why_flagged_plain_english', '')}",
                f"- Scoring features: {'; '.join(typologies) if typologies else row.get('flags_fired', '')}",
                "",
                "## DHS review-signal typology mapping",
                f"- no-bid / sole-source: {'sole_source_or_no_bid' in typologies}",
                f"- high-value new vendor: {'award_value_over_1m' in typologies or 'award_value_over_10m' in typologies or 'award_value_over_100m' in typologies}",
                f"- contract splitting / threshold clustering: {'contract_value_just_below_threshold' in typologies or 'repeated_near_threshold_pattern' in typologies}",
                f"- pass-through / subcontracting: {'subaward_ratio_over_50_percent' in typologies}",
                f"- pricing / false claims review: {'pricing_review_signal' in typologies}",
                f"- political / conflict-of-interest public signal: {'political_or_conflict_of_interest_public_signal' in typologies}",
                f"- transparency / data quality: {'transparency_or_data_quality' in typologies}",
                "",
                "## Public-source corroboration",
                "- Official sources: not yet established by this worklist stage unless documented in public fields.",
                "- Watchdog / media sources: requires source-specific follow-up.",
                "- Company / SAM / USASpending sources: requires validation against source records.",
                "",
                "## Innocent explanations to test",
                "- legitimate 8(a), tribal, ANC, NHO, WOSB, SDVOSB, HUBZone, or mentor-protege structure",
                "- urgent DHS need",
                "- legitimate subcontractor specialization",
                "- ceiling value not actual spend",
                "- data-quality mismatch",
                "- award modification not new award",
                "- follow-on work under existing vehicle",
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
    path.write_text("\n".join(lines), encoding="utf-8")


def strongest_pattern_lines(master: pd.DataFrame) -> list[str]:
    if master.empty or "flag_groups_hit" not in master.columns:
        return []
    counts: dict[str, int] = {}
    for value in master["flag_groups_hit"].fillna(""):
        for group in str(value).split(";"):
            group = group.strip()
            if group:
                counts[group] = counts.get(group, 0) + 1
    return [f"- {group}: {count:,} candidates" for group, count in sorted(counts.items(), key=lambda item: item[1], reverse=True)[:8]]


def run(
    output_dir: Path,
    max_candidates: int | None = None,
    dhs_only: bool = True,
    min_award_amount: float = 1_000_000,
    top_n: int = 10,
) -> int:
    paths = {
        "prime_entities": output_dir / "prime_entities_scored.csv",
        "prime_candidates": output_dir / "prime_candidates_for_public_corroboration.csv",
        "subaward_scored": output_dir / "subaward_relationships_scored.csv",
        "subaward_candidates": output_dir / "subaward_candidates_for_public_corroboration.csv",
        "edges": output_dir / "entity_network_edges.csv",
        "nodes": output_dir / "entity_network_nodes.csv",
    }

    frames: dict[str, pd.DataFrame] = {}
    warnings: list[str] = []
    for name, path in paths.items():
        frames[name], warning = read_csv_or_empty(path)
        if warning:
            warnings.append(warning)

    rows: list[dict[str, Any]] = []
    rows.extend(build_prime_candidates(frames["prime_entities"], frames["prime_candidates"]))
    rows.extend(build_relationship_candidates(frames["subaward_scored"], frames["subaward_candidates"]))
    rows.extend(build_cluster_candidates(frames["nodes"], frames["edges"]))
    master = dedupe_and_sort(rows)
    master, amount_warnings = reconcile_dataframe(master)
    master = add_typology_scoring(master, min_award_amount=min_award_amount)
    master, additional_amount_warnings = reconcile_dataframe(master)
    amount_warnings = pd.concat([amount_warnings, additional_amount_warnings], ignore_index=True, sort=False)
    master, removed_non_dhs = filter_dhs(master, dhs_only=dhs_only)
    if dhs_only:
        warnings.append(f"DHS-only filter removed {removed_non_dhs:,} non-DHS merged candidates.")
    master = top_review_candidates(master, top_n=len(master))
    worklist = build_worklist(master, max_candidates, min_award_amount=min_award_amount)
    top = top_review_candidates(worklist, top_n=top_n)

    write_csv(master, output_dir / "master_candidates.csv")
    write_csv(worklist, output_dir / "public_corroboration_worklist.csv")
    write_csv(amount_warnings.drop_duplicates(), output_dir / "amount_reconciliation_warnings.csv")
    write_csv(top, output_dir / "top_10_high_priority_candidates.csv")
    write_referral_template(output_dir / "referral_memo_template.md")
    write_executive_summary(output_dir / "executive_summary.md", master, frames["nodes"], warnings)
    write_top_10_memos(output_dir / "top_10_high_priority_memos.md", top)
    write_top_10_summary(output_dir / "top_10_high_priority_summary.md", top)

    print(f"Loaded candidates: {len(master):,}")
    print(f"Wrote worklist candidates: {len(worklist):,}")
    print(f"Wrote top candidates: {len(top):,}")
    print(f"Wrote {output_dir / 'master_candidates.csv'}")
    print(f"Wrote {output_dir / 'public_corroboration_worklist.csv'}")
    print(f"Wrote {output_dir / 'top_10_high_priority_candidates.csv'}")
    print(f"Wrote {output_dir / 'amount_reconciliation_warnings.csv'}")
    print(f"Wrote {output_dir / 'top_10_high_priority_memos.md'}")
    print(f"Wrote {output_dir / 'top_10_high_priority_summary.md'}")
    print(f"Wrote {output_dir / 'referral_memo_template.md'}")
    print(f"Wrote {output_dir / 'executive_summary.md'}")
    if warnings:
        print("Input warnings:")
        for warning in warnings:
            print(f"- {warning}")
    return 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build public-source corroboration worklist.")
    parser.add_argument("--output-dir", type=Path, default=Path("outputs"), help="Directory containing pipeline outputs.")
    parser.add_argument("--max-candidates", type=int, default=None, help="Maximum rows to include in the worklist. Defaults to all candidates.")
    parser.add_argument("--top-n", type=int, default=10, help="Number of final high-priority candidates to write after full-file scoring.")
    parser.add_argument("--min-award-amount", type=float, default=1_000_000, help="High-value review amount used for prioritization and worklist filtering.")
    parser.add_argument("--dhs-only", dest="dhs_only", action="store_true", default=True, help="Restrict worklist to DHS candidates. Default for this project.")
    parser.add_argument("--no-dhs-only", dest="dhs_only", action="store_false", help="Include non-DHS candidates.")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    return run(args.output_dir, args.max_candidates, args.dhs_only, args.min_award_amount, args.top_n)


if __name__ == "__main__":
    raise SystemExit(main())
