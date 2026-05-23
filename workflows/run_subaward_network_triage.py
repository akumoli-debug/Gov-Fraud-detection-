#!/usr/bin/env python3
"""Build subaward relationship/network review outputs from public contract files.

This workflow is intentionally conservative. It surfaces candidates for public
corroboration; it does not label fraud or wrongdoing.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import re
import string
import sys
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.triage_features import add_typology_scoring, filter_dhs
from src.amount_reconciliation import infer_piid_from_award_key, reconcile_dataframe


SUBAWARD_PREFIX = "Contracts_Subawards_"
PRIME_PREFIX = "Contracts_PrimeTransactions_"
REVIEW_LANGUAGE = (
    "This output is anomaly triage only. A surfaced relationship is a candidate "
    "for review and requires corroboration with public records and innocent-"
    "explanation testing."
)

NAME_SUFFIXES = {
    "JR",
    "SR",
    "II",
    "III",
    "IV",
    "V",
    "CPA",
    "ESQ",
    "MD",
    "PHD",
}

SMALL_BUSINESS_SET_ASIDE_TERMS = {
    "8A",
    "8(A)",
    "SMALL BUSINESS",
    "SDB",
    "DISADVANTAGED",
    "HUBZONE",
    "WOMEN",
    "WOSB",
    "EDWOSB",
    "VETERAN",
    "SDVOSB",
    "SERVICE DISABLED",
}

BUSINESS_TYPE_ELIGIBILITY_TERMS = {
    "SMALL",
    "8A",
    "8(A)",
    "DISADVANTAGED",
    "HUBZONE",
    "WOMEN",
    "WOSB",
    "EDWOSB",
    "VETERAN",
    "SDVOSB",
    "SERVICE DISABLED",
}

LARGE_SUBAWARD_MIN = 250_000


@dataclass(frozen=True)
class CsvSource:
    kind: str
    label: str
    path: Path
    zip_member: str | None = None

    @property
    def basename(self) -> str:
        return Path(self.zip_member or self.path.name).name


def normalize_text(value: Any) -> str:
    if pd.isna(value):
        return ""
    text = str(value).strip().upper()
    text = text.translate(str.maketrans("", "", string.punctuation))
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def normalize_uei(value: Any) -> str:
    return normalize_text(value).replace(" ", "")


def normalize_name(value: Any) -> str:
    text = normalize_text(value)
    text = re.sub(r"\b(INC|LLC|LTD|CORP|CORPORATION|CO|COMPANY|LP|LLP|PLC)\b", "", text)
    return re.sub(r"\s+", " ", text).strip()


def normalize_officer_name(value: Any) -> str:
    text = normalize_text(value)
    tokens = [token for token in text.split() if token and token not in NAME_SUFFIXES]
    return " ".join(sorted(tokens))


def normalize_address(value: Any) -> str:
    text = normalize_text(value)
    replacements = {
        r"\bSTREET\b": "ST",
        r"\bAVENUE\b": "AVE",
        r"\bROAD\b": "RD",
        r"\bDRIVE\b": "DR",
        r"\bLANE\b": "LN",
        r"\bBOULEVARD\b": "BLVD",
        r"\bSUITE\b": "STE",
        r"\bFLOOR\b": "FL",
    }
    for pattern, repl in replacements.items():
        text = re.sub(pattern, repl, text)
    return re.sub(r"\s+", " ", text).strip()


def clean_money(series: pd.Series) -> pd.Series:
    return pd.to_numeric(
        series.astype(str).str.replace(",", "", regex=False).str.replace("$", "", regex=False),
        errors="coerce",
    )


def first_present(row: pd.Series, candidates: list[str]) -> Any:
    for col in candidates:
        if col in row.index and pd.notna(row[col]) and str(row[col]).strip():
            return row[col]
    return ""


def existing_columns(df: pd.DataFrame, candidates: list[str]) -> list[str]:
    return [col for col in candidates if col in df.columns]


def find_cols(df: pd.DataFrame, *needles: str, startswith: str | None = None) -> list[str]:
    cols = []
    for col in df.columns:
        lowered = col.lower()
        if startswith and not lowered.startswith(startswith.lower()):
            continue
        if all(needle.lower() in lowered for needle in needles):
            cols.append(col)
    return cols


def discover_sources(raw_dir: Path) -> tuple[list[CsvSource], list[str]]:
    sources: list[CsvSource] = []
    warnings: list[str] = []
    if not raw_dir.exists():
        return sources, [f"Raw input directory does not exist: {raw_dir}"]

    for path in sorted(raw_dir.iterdir()):
        if path.is_dir():
            continue
        suffix = path.suffix.lower()
        if suffix == ".csv":
            kind = classify_filename(path.name)
            if kind:
                sources.append(CsvSource(kind=kind, label=path.name, path=path))
            else:
                warnings.append(f"Ignored CSV with unrecognized contract filename: {path.name}")
        elif suffix == ".zip":
            try:
                with zipfile.ZipFile(path) as zf:
                    for member in sorted(zf.namelist()):
                        if member.endswith("/") or not member.lower().endswith(".csv"):
                            continue
                        kind = classify_filename(Path(member).name)
                        if kind:
                            sources.append(CsvSource(kind=kind, label=f"{path.name}:{member}", path=path, zip_member=member))
                        else:
                            warnings.append(f"Ignored zipped CSV with unrecognized contract filename: {path.name}:{member}")
            except zipfile.BadZipFile:
                warnings.append(f"Could not read zip file: {path.name}")
    return sources, warnings


def classify_filename(name: str) -> str | None:
    if name.startswith(SUBAWARD_PREFIX):
        return "subaward"
    if name.startswith(PRIME_PREFIX):
        return "prime"
    return None


def read_source(source: CsvSource) -> pd.DataFrame:
    kwargs = {
        "dtype": "string",
        "keep_default_na": False,
        "na_values": ["", "NA", "N/A", "NULL", "null"],
        "low_memory": False,
    }
    if source.zip_member:
        with zipfile.ZipFile(source.path) as zf:
            with zf.open(source.zip_member) as handle:
                df = pd.read_csv(handle, **kwargs)
    else:
        df = pd.read_csv(source.path, **kwargs)
    df["_source_file"] = source.label
    return df


def load_contract_frames(raw_dir: Path) -> tuple[pd.DataFrame, pd.DataFrame, list[CsvSource], list[CsvSource], list[str]]:
    sources, warnings = discover_sources(raw_dir)
    sub_sources = [source for source in sources if source.kind == "subaward"]
    prime_sources = [source for source in sources if source.kind == "prime"]

    sub_frames = [read_source(source) for source in sub_sources]
    prime_frames = [read_source(source) for source in prime_sources]

    subawards = pd.concat(sub_frames, ignore_index=True, sort=False) if sub_frames else pd.DataFrame()
    primes = pd.concat(prime_frames, ignore_index=True, sort=False) if prime_frames else pd.DataFrame()
    return subawards, primes, sub_sources, prime_sources, warnings


def prime_part_warnings(prime_sources: list[CsvSource]) -> tuple[bool, list[str]]:
    warnings: list[str] = []
    incomplete = False
    part_pattern = re.compile(r"part(\d+)_of(\d+)", re.IGNORECASE)
    seen_by_total: dict[int, set[int]] = {}
    for source in prime_sources:
        match = part_pattern.search(source.basename)
        if match:
            part, total = int(match.group(1)), int(match.group(2))
            seen_by_total.setdefault(total, set()).add(part)
    for total, parts in sorted(seen_by_total.items()):
        if len(parts) < total:
            incomplete = True
            warnings.append(
                f"Loaded prime transaction parts {sorted(parts)} of expected {total}; prime matching and value checks are incomplete."
            )
        if total == 3 and parts == {1}:
            warnings.append(
                "Only prime part01_of03 is present. Do not treat unmatched subawards as suspicious."
            )
    return incomplete, warnings


def coalesce_columns(df: pd.DataFrame, candidates: list[str], default: str = "") -> pd.Series:
    present = existing_columns(df, candidates)
    if not present:
        return pd.Series([default] * len(df), index=df.index, dtype="object")
    result = df[present[0]].copy()
    for col in present[1:]:
        result = result.mask(result.isna() | (result.astype(str).str.strip() == ""), df[col])
    return result.fillna(default)


def add_normalized_entities(subawards: pd.DataFrame) -> pd.DataFrame:
    df = subawards.copy()
    entity_specs = {
        "prime_awardee_uei": ["prime_awardee_uei", "prime_recipient_uei", "awardee_or_recipient_uei"],
        "prime_awardee_name": ["prime_awardee_name", "prime_recipient_name", "awardee_or_recipient_legal_business_name"],
        "prime_awardee_parent_uei": ["prime_awardee_parent_uei", "prime_awardee_highest_level_owner_uei", "recipient_parent_uei"],
        "prime_awardee_parent_name": [
            "prime_awardee_parent_name",
            "prime_awardee_highest_level_owner_name",
            "recipient_parent_name",
        ],
        "subawardee_uei": ["subawardee_uei", "subawardee_or_recipient_uei"],
        "subawardee_name": ["subawardee_name", "subawardee_or_recipient_legal_business_name"],
        "subawardee_parent_uei": ["subawardee_parent_uei", "subawardee_highest_level_owner_uei"],
        "subawardee_parent_name": ["subawardee_parent_name", "subawardee_highest_level_owner_name"],
    }
    for target, candidates in entity_specs.items():
        if target not in df.columns:
            df[target] = coalesce_columns(df, candidates)

    for col in [
        "prime_awardee_uei",
        "prime_awardee_parent_uei",
        "subawardee_uei",
        "subawardee_parent_uei",
    ]:
        df[f"normalized_{col}"] = df[col].map(normalize_uei)
    for col in [
        "prime_awardee_name",
        "prime_awardee_parent_name",
        "subawardee_name",
        "subawardee_parent_name",
    ]:
        df[f"normalized_{col}"] = df[col].map(normalize_name)

    df["normalized_prime_awardee_address"] = build_address_series(df, "prime")
    df["normalized_subawardee_address"] = build_address_series(df, "subawardee")
    return df


def build_address_series(df: pd.DataFrame, role: str) -> pd.Series:
    if role == "prime":
        candidates = [
            ["prime_awardee_address_line_1", "prime_awardee_address_line_2", "prime_awardee_city_name", "prime_awardee_state_code", "prime_awardee_zip_code"],
            ["prime_awardee_address_line_1", "prime_awardee_city_name", "prime_awardee_state_code", "prime_awardee_zip_4_code"],
            ["recipient_address_line_1", "recipient_city_name", "recipient_state_code", "recipient_zip_4_code"],
        ]
    else:
        candidates = [
            ["subawardee_address_line_1", "subawardee_address_line_2", "subawardee_city_name", "subawardee_state_code", "subawardee_zip_code"],
            ["subawardee_address_line_1", "subawardee_city_name", "subawardee_state_code", "subawardee_zip_4_code"],
        ]

    best_present: list[str] = []
    for candidate_group in candidates:
        present = existing_columns(df, candidate_group)
        if len(present) > len(best_present):
            best_present = present
    if not best_present:
        fuzzy = [col for col in df.columns if role in col.lower() and any(part in col.lower() for part in ["address", "city", "state", "zip"])]
        best_present = fuzzy

    if not best_present:
        return pd.Series([""] * len(df), index=df.index, dtype="object")

    joined = df[best_present].fillna("").astype(str).agg(" ".join, axis=1)
    return joined.map(normalize_address)


def officer_columns(df: pd.DataFrame, role: str) -> list[str]:
    if role == "prime":
        prefixes = ["prime", "recipient", "awardee"]
        excluded = ["subawardee", "sub_"]
    else:
        prefixes = ["subawardee", "sub"]
        excluded = ["prime"]
    cols: list[str] = []
    for col in df.columns:
        lowered = col.lower()
        if "officer" not in lowered or "name" not in lowered:
            continue
        if any(term in lowered for term in excluded):
            continue
        if any(prefix in lowered for prefix in prefixes):
            cols.append(col)
    return sorted(set(cols))


def normalized_officer_set(row: pd.Series, cols: list[str]) -> set[str]:
    names = {normalize_officer_name(row[col]) for col in cols if col in row.index}
    return {name for name in names if name}


def aggregate_primes(primes: pd.DataFrame) -> pd.DataFrame:
    if primes.empty:
        return pd.DataFrame(columns=["contract_award_unique_key"])
    if "contract_award_unique_key" not in primes.columns:
        raise ValueError("Prime transaction files must contain contract_award_unique_key for the critical join.")

    df = primes.copy()
    for col in ["current_total_value_of_award", "total_dollars_obligated", "federal_action_obligation"]:
        if col in df.columns:
            df[col] = clean_money(df[col])
        else:
            df[col] = pd.NA
    if "action_date" in df.columns:
        df["_action_date"] = pd.to_datetime(df["action_date"], errors="coerce")
    else:
        df["_action_date"] = pd.NaT

    first_cols = [
        "recipient_uei",
        "recipient_name",
        "recipient_parent_uei",
        "recipient_parent_name",
        "awardee_or_recipient_uei",
        "awardee_or_recipient_legal_business_name",
        "ultimate_parent_uei",
        "ultimate_parent_legal_ename",
        "type_set_aside",
        "type_of_set_aside",
        "type_of_set_aside_description",
        "extent_competed",
        "extent_competed_description",
        "naics_code",
        "naics_description",
        "product_or_service_code",
        "product_or_service_code_description",
        "recipient_address_line_1",
        "recipient_city_name",
        "recipient_state_code",
        "recipient_zip_4_code",
    ]
    present_first_cols = existing_columns(df, first_cols)

    agg_spec: dict[str, Any] = {
        "current_total_value_of_award": "max",
        "total_dollars_obligated": "max",
        "federal_action_obligation": "sum",
        "_action_date": ["min", "max"],
    }
    for col in present_first_cols:
        agg_spec[col] = first_non_empty

    grouped = df.groupby("contract_award_unique_key", dropna=False).agg(agg_spec)
    grouped.columns = ["_".join(col).rstrip("_") if isinstance(col, tuple) else col for col in grouped.columns]
    grouped = grouped.reset_index()
    grouped = grouped.rename(
        columns={
            "_action_date_min": "prime_first_action_date",
            "_action_date_max": "prime_latest_action_date",
            "current_total_value_of_award_max": "prime_current_total_value_of_award",
            "total_dollars_obligated_max": "prime_total_dollars_obligated",
            "federal_action_obligation_sum": "prime_federal_action_obligation_sum",
        }
    )

    counts = df.groupby("contract_award_unique_key", dropna=False).size().rename("loaded_prime_transaction_count")
    grouped = grouped.merge(counts, on="contract_award_unique_key", how="left")
    grouped["best_available_prime_value"] = grouped[
        [
            "prime_current_total_value_of_award",
            "prime_total_dollars_obligated",
            "prime_federal_action_obligation_sum",
        ]
    ].max(axis=1, skipna=True)

    recipient_uei = coalesce_columns(grouped, ["recipient_uei_first_non_empty", "awardee_or_recipient_uei_first_non_empty"])
    recipient_name = coalesce_columns(
        grouped,
        ["recipient_name_first_non_empty", "awardee_or_recipient_legal_business_name_first_non_empty"],
    )
    grouped["normalized_loaded_prime_uei"] = recipient_uei.map(normalize_uei)
    grouped["normalized_loaded_prime_name"] = recipient_name.map(normalize_name)
    return grouped


def first_non_empty(values: pd.Series) -> str:
    for value in values:
        if pd.notna(value) and str(value).strip():
            return str(value)
    return ""


def add_relationship_features(
    subawards: pd.DataFrame,
    prime_agg: pd.DataFrame,
    prime_matching_incomplete: bool,
) -> pd.DataFrame:
    df = add_normalized_entities(subawards)
    if "prime_award_unique_key" not in df.columns:
        raise ValueError("Subaward files must contain prime_award_unique_key for the critical join.")
    if "subaward_amount" in df.columns:
        df["_subaward_amount"] = clean_money(df["subaward_amount"])
    else:
        amount_cols = find_cols(df, "subaward", "amount")
        df["_subaward_amount"] = clean_money(df[amount_cols[0]]) if amount_cols else pd.NA

    date_col = first_existing(df, ["subaward_action_date", "subaward_date", "action_date"])
    df["_subaward_action_date"] = pd.to_datetime(df[date_col], errors="coerce") if date_col else pd.NaT

    joined = df.merge(
        prime_agg,
        left_on="prime_award_unique_key",
        right_on="contract_award_unique_key",
        how="left",
        indicator="_prime_join_indicator",
    )
    ensure_join_columns(joined)

    joined["prime_key_matched_loaded_primes"] = joined["_prime_join_indicator"].eq("both")
    joined["subaward_before_prime_action_date"] = (
        joined["_subaward_action_date"].notna()
        & joined["prime_first_action_date"].notna()
        & (joined["_subaward_action_date"] < joined["prime_first_action_date"])
    )

    prime_uei_for_self_check = joined["normalized_prime_awardee_uei"].mask(
        joined["normalized_prime_awardee_uei"].eq(""),
        joined.get("normalized_loaded_prime_uei", pd.Series("", index=joined.index)),
    )
    joined["same_prime_and_sub_uei"] = (
        prime_uei_for_self_check.ne("")
        & prime_uei_for_self_check.eq(joined["normalized_subawardee_uei"])
    )
    joined["zero_dollar_subaward_record"] = joined["_subaward_amount"].isna() | joined["_subaward_amount"].le(0)
    joined["same_uei_zero_dollar_data_quality_artifact"] = (
        joined["zero_dollar_subaward_record"].astype(bool)
        & joined["same_prime_and_sub_uei"].astype(bool)
    )
    joined["zero_dollar_same_uei_artifact"] = joined["same_uei_zero_dollar_data_quality_artifact"]
    duplicate_keys = ["prime_award_unique_key", "subaward_number", "_subaward_amount", "_subaward_action_date"]
    for col in duplicate_keys:
        if col not in joined.columns:
            joined[col] = ""
    duplicate_group = joined.duplicated(subset=duplicate_keys, keep=False)
    joined["_duplicate_non_self_uei"] = ~joined["same_prime_and_sub_uei"].astype(bool) & joined["normalized_subawardee_uei"].ne("")
    duplicate_has_distinct_non_self_uei = joined.groupby(duplicate_keys, dropna=False)["_duplicate_non_self_uei"].transform(
        lambda values: values.astype(bool).any()
    )
    joined["probable_duplicate_self_reporting_artifact"] = (
        joined["same_prime_and_sub_uei"].astype(bool)
        & joined["_subaward_amount"].gt(0).fillna(False)
        & duplicate_group
        & duplicate_has_distinct_non_self_uei.astype(bool)
    )
    joined["excluded_from_cumulative_subaward_totals"] = joined["probable_duplicate_self_reporting_artifact"]
    joined["excluded_from_ratio"] = joined["probable_duplicate_self_reporting_artifact"]
    joined["exclusion_reason"] = joined["probable_duplicate_self_reporting_artifact"].map(
        lambda value: "probable_duplicate_self_reporting_artifact" if bool(value) else ""
    )
    joined["excluded_duplicate_self_subaward_amount"] = joined["_subaward_amount"].where(
        joined["probable_duplicate_self_reporting_artifact"],
        0,
    )
    joined["subaward_amount_counted_for_cumulative"] = joined["_subaward_amount"].mask(
        joined["probable_duplicate_self_reporting_artifact"],
        0,
    )

    joined["cumulative_subawards_for_loaded_prime"] = joined.groupby("prime_award_unique_key")["subaward_amount_counted_for_cumulative"].transform(
        lambda values: values.sum(min_count=1)
    )
    joined["deduped_cumulative_subaward_amount"] = joined["cumulative_subawards_for_loaded_prime"]
    joined["subaward_amount_exceeds_loaded_prime_value"] = (
        joined["_subaward_amount"].notna()
        & joined["_subaward_amount"].gt(0)
        & joined["best_available_prime_value"].notna()
        & (joined["_subaward_amount"] > joined["best_available_prime_value"])
    )
    joined["cumulative_subawards_exceed_prime_value"] = (
        ~joined["zero_dollar_subaward_record"].astype(bool)
        &
        joined["cumulative_subawards_for_loaded_prime"].notna()
        & joined["best_available_prime_value"].notna()
        & (joined["cumulative_subawards_for_loaded_prime"] > joined["best_available_prime_value"])
    )
    joined["subaward_to_prime_ratio_raw"] = joined["_subaward_amount"] / joined["best_available_prime_value"]
    joined["subaward_to_prime_ratio_deduped"] = joined["cumulative_subawards_for_loaded_prime"] / joined["best_available_prime_value"]
    invalid_denominator = joined["best_available_prime_value"].isna() | joined["best_available_prime_value"].le(0)
    joined.loc[invalid_denominator | joined["zero_dollar_subaward_record"].astype(bool), "subaward_to_prime_ratio_raw"] = pd.NA
    joined.loc[invalid_denominator | joined["zero_dollar_subaward_record"].astype(bool), "subaward_to_prime_ratio_deduped"] = pd.NA
    joined["pass_through_ratio"] = joined["subaward_to_prime_ratio_deduped"]
    joined["subaward_to_prime_ratio"] = joined["_subaward_amount"] / joined["best_available_prime_value"]
    joined.loc[invalid_denominator | joined["zero_dollar_subaward_record"].astype(bool), "subaward_to_prime_ratio"] = pd.NA
    joined["ratio_calculation_status"] = "calculated"
    joined.loc[invalid_denominator, "ratio_calculation_status"] = "not_calculated_due_to_missing_or_zero_prime_value"
    joined.loc[joined["zero_dollar_subaward_record"].astype(bool), "ratio_calculation_status"] = "not_calculated_due_to_missing_or_zero_subaward_amount"
    joined["pass_through_review_flag"] = (
        joined["subaward_to_prime_ratio"].ge(0.50).fillna(False)
        | joined["pass_through_ratio"].ge(0.50).fillna(False)
    ) & ~joined["zero_dollar_subaward_record"].astype(bool)
    joined["high_pass_through_ratio_80"] = joined["pass_through_ratio"].ge(0.80).fillna(False) & ~joined["zero_dollar_subaward_record"].astype(bool)
    joined["high_pass_through_ratio_95"] = joined["pass_through_ratio"].ge(0.95).fillna(False) & ~joined["zero_dollar_subaward_record"].astype(bool)
    joined["high_pass_through_ratio_100"] = joined["pass_through_ratio"].ge(1.00).fillna(False) & ~joined["zero_dollar_subaward_record"].astype(bool)
    joined["high_pass_through_ratio"] = joined["high_pass_through_ratio_80"]
    partner_keys = ["normalized_prime_awardee_uei", "normalized_subawardee_uei"]
    joined["repeated_partner_count"] = joined.groupby(partner_keys, dropna=False)["prime_award_unique_key"].transform("count")
    joined["workshare_review_needed"] = joined["pass_through_review_flag"]
    joined["matched_prime_award_unique_key"] = joined["prime_award_unique_key"]
    joined["matched_prime_piid"] = joined["prime_award_unique_key"].map(infer_piid_from_award_key)
    joined["prime_award_piid"] = joined["matched_prime_piid"]
    joined["subaward_amount"] = joined["_subaward_amount"]
    joined["raw_subaward_amount"] = joined["_subaward_amount"]
    joined["prime_award_total_for_matched_key"] = joined["best_available_prime_value"]
    joined["amount_at_issue"] = joined["_subaward_amount"].fillna(0)
    joined["amount_at_issue_source"] = "subaward_amount"
    joined["amount_at_issue_basis"] = "subaward relationship amount for exact matched prime award key"
    joined["amount_at_issue_award_key"] = joined["matched_prime_award_unique_key"]
    joined["amount_at_issue_piid"] = joined["matched_prime_piid"]
    joined["amount_reconciliation_status"] = joined.apply(
        lambda row: "ok" if str(row.get("prime_award_unique_key", "")).strip() and pd.notna(row.get("_subaward_amount")) and row.get("_subaward_amount", 0) > 0 else "unresolved",
        axis=1,
    )
    joined["amount_reconciliation_warning"] = joined.apply(
        lambda row: "" if row.get("amount_reconciliation_status") == "ok" else "relationship candidate missing award-key provenance or positive subaward amount",
        axis=1,
    )

    joined["same_prime_and_sub_parent_uei"] = (
        joined["normalized_prime_awardee_parent_uei"].ne("")
        & joined["normalized_prime_awardee_parent_uei"].eq(joined["normalized_subawardee_parent_uei"])
    )
    joined["same_prime_and_sub_normalized_address"] = (
        joined["normalized_prime_awardee_address"].ne("")
        & joined["normalized_prime_awardee_address"].eq(joined["normalized_subawardee_address"])
    )

    prime_officer_cols = officer_columns(joined, "prime")
    sub_officer_cols = officer_columns(joined, "subawardee")
    joined["_prime_officers"] = joined.apply(lambda row: normalized_officer_set(row, prime_officer_cols), axis=1)
    joined["_subawardee_officers"] = joined.apply(lambda row: normalized_officer_set(row, sub_officer_cols), axis=1)
    joined["officer_overlap_prime_sub"] = joined.apply(
        lambda row: bool(row["_prime_officers"] & row["_subawardee_officers"]),
        axis=1,
    )

    officer_to_subs: dict[str, set[str]] = {}
    for _, row in joined.iterrows():
        sub_id = entity_id(row, "subawardee")
        for officer in row["_subawardee_officers"]:
            officer_to_subs.setdefault(officer, set()).add(sub_id)
    reused_officers = {officer for officer, subs in officer_to_subs.items() if len(subs) >= 3}
    joined["subawardee_officer_reused_across_many_subawardees"] = joined["_subawardee_officers"].map(
        lambda names: bool(names & reused_officers)
    )

    joined["prime_setaside_with_large_noneligible_subawardee"] = joined.apply(flag_setaside_noneligible, axis=1)
    joined["prime_thin_history_subcontracts_core_work"] = flag_thin_history_core_work(joined)
    joined["prime_weak_competition_supporting_signal"] = joined.apply(flag_weak_competition, axis=1)

    joined["data_quality_warning"] = joined.apply(
        lambda row: data_quality_warning(row, prime_matching_incomplete),
        axis=1,
    )
    joined["relationship_signal_count"] = joined.apply(signal_count, axis=1)
    joined["relationship_review_category"] = joined.apply(review_category, axis=1)
    joined["why_surfaced"] = joined.apply(why_surfaced, axis=1)
    joined["innocent_explanations_to_test"] = joined.apply(innocent_explanations, axis=1)
    joined["innocent_explanation"] = "JV/mentor-protege/8(a)/tribal structure may legally explain relationship; review actual workshare."
    joined["public_sources_to_check_next"] = joined.apply(public_sources_next, axis=1)
    return joined.drop(columns=["_prime_join_indicator", "_duplicate_non_self_uei"], errors="ignore")


def ensure_join_columns(df: pd.DataFrame) -> None:
    defaults: dict[str, Any] = {
        "prime_first_action_date": pd.NaT,
        "prime_latest_action_date": pd.NaT,
        "prime_current_total_value_of_award": pd.NA,
        "prime_total_dollars_obligated": pd.NA,
        "prime_federal_action_obligation_sum": pd.NA,
        "best_available_prime_value": pd.NA,
        "loaded_prime_transaction_count": pd.NA,
    }
    for col, default in defaults.items():
        if col not in df.columns:
            df[col] = default


def first_existing(df: pd.DataFrame, candidates: list[str]) -> str | None:
    for col in candidates:
        if col in df.columns:
            return col
    return None


def flag_setaside_noneligible(row: pd.Series) -> bool:
    text = normalize_text(
        " ".join(
            str(row.get(col, ""))
            for col in [
                "type_set_aside_first_non_empty",
                "type_of_set_aside_first_non_empty",
                "type_of_set_aside_description_first_non_empty",
            ]
        )
    )
    if not any(term in text for term in SMALL_BUSINESS_SET_ASIDE_TERMS):
        return False
    amount = row.get("_subaward_amount")
    best_value = row.get("best_available_prime_value")
    large = pd.notna(amount) and amount >= LARGE_SUBAWARD_MIN
    if pd.notna(amount) and pd.notna(best_value) and best_value > 0:
        large = large or amount / best_value >= 0.25
    business_types = normalize_text(
        " ".join(
            str(row.get(col, ""))
            for col in [
                "subawardee_business_types",
                "subawardee_business_types_description",
                "business_types",
                "business_types_description",
            ]
        )
    )
    if not large or not business_types:
        return False
    return not any(term in business_types for term in BUSINESS_TYPE_ELIGIBILITY_TERMS)


def flag_thin_history_core_work(df: pd.DataFrame) -> pd.Series:
    prime_award_counts = df.groupby("normalized_prime_awardee_uei")["prime_award_unique_key"].nunique()
    counts = df["normalized_prime_awardee_uei"].map(prime_award_counts).fillna(0)
    thin_history = df["normalized_prime_awardee_uei"].ne("") & counts.le(2)
    prime_work = (
        coalesce_columns(df, ["naics_code_first_non_empty"])
        + " "
        + coalesce_columns(df, ["product_or_service_code_first_non_empty"])
        + " "
        + coalesce_columns(df, ["naics_description_first_non_empty"])
        + " "
        + coalesce_columns(df, ["product_or_service_code_description_first_non_empty"])
    ).map(normalize_text)
    sub_work = (
        coalesce_columns(df, ["subaward_naics_code", "naics_code"])
        + " "
        + coalesce_columns(df, ["subaward_description", "description"])
        + " "
        + coalesce_columns(df, ["subaward_project_description", "project_description"])
    ).map(normalize_text)

    def overlaps(left: str, right: str) -> bool:
        if not left or not right:
            return False
        left_tokens = {tok for tok in left.split() if len(tok) >= 4}
        right_tokens = {tok for tok in right.split() if len(tok) >= 4}
        return bool(left_tokens & right_tokens)

    core_work = [overlaps(left, right) for left, right in zip(prime_work, sub_work, strict=False)]
    return thin_history & pd.Series(core_work, index=df.index)


def flag_weak_competition(row: pd.Series) -> bool:
    text = normalize_text(
        " ".join(
            str(row.get(col, ""))
            for col in ["extent_competed_first_non_empty", "extent_competed_description_first_non_empty"]
        )
    )
    if not text:
        return False
    return any(term in text for term in ["NOT COMPETED", "SOLE SOURCE", "FOLLOW ON", "ONE SOURCE", "NONCOMPETITIVE"])


def data_quality_warning(row: pd.Series, prime_matching_incomplete: bool) -> str:
    if not row.get("prime_key_matched_loaded_primes", False):
        return "UNMATCHED_PRIME_KEY_LOADED_PRIME_PARTS_INCOMPLETE" if prime_matching_incomplete else "UNMATCHED_PRIME_KEY"
    if row.get("same_uei_zero_dollar_data_quality_artifact", False):
        return "SAME_UEI_ZERO_DOLLAR_DATA_QUALITY_ARTIFACT"
    if row.get("zero_dollar_subaward_record", False):
        return "ZERO_DOLLAR_SUBAWARD_RECORD"
    if row.get("subaward_amount_exceeds_loaded_prime_value", False):
        if prime_matching_incomplete:
            return "SUBAWARD_AMOUNT_EXCEEDS_LOADED_PRIME_VALUE_BUT_PRIME_PARTS_INCOMPLETE"
        return "SUBAWARD_AMOUNT_EXCEEDS_LOADED_PRIME_VALUE"
    if row.get("cumulative_subawards_exceed_prime_value", False):
        if prime_matching_incomplete:
            return "CUMULATIVE_SUBAWARDS_EXCEED_LOADED_PRIME_VALUE_BUT_PRIME_PARTS_INCOMPLETE"
        return "CUMULATIVE_SUBAWARDS_EXCEED_LOADED_PRIME_VALUE"
    return ""


def signal_count(row: pd.Series) -> int:
    signals = [
        "subaward_before_prime_action_date",
        "same_prime_and_sub_uei",
        "same_prime_and_sub_parent_uei",
        "same_prime_and_sub_normalized_address",
        "officer_overlap_prime_sub",
        "subawardee_officer_reused_across_many_subawardees",
        "prime_setaside_with_large_noneligible_subawardee",
        "prime_thin_history_subcontracts_core_work",
        "prime_weak_competition_supporting_signal",
    ]
    count = sum(bool(row.get(signal, False)) for signal in signals)
    high_pass = bool(row.get("high_pass_through_ratio", False)) or bool(row.get("pass_through_review_flag", False))
    if high_pass and count > 0:
        count += 1
    return count


def review_category(row: pd.Series) -> str:
    if row.get("data_quality_warning"):
        return "DATA_QUALITY_WARNING_REQUIRES_SOURCE_VALIDATION"
    convergent = row.get("relationship_signal_count", 0) >= 2
    shared_control = any(
        bool(row.get(signal, False))
        for signal in [
            "same_prime_and_sub_uei",
            "same_prime_and_sub_parent_uei",
            "same_prime_and_sub_normalized_address",
            "officer_overlap_prime_sub",
        ]
    )
    pass_through_plus = (bool(row.get("high_pass_through_ratio", False)) or bool(row.get("pass_through_review_flag", False))) and any(
        bool(row.get(signal, False))
        for signal in [
            "prime_setaside_with_large_noneligible_subawardee",
            "prime_thin_history_subcontracts_core_work",
            "prime_weak_competition_supporting_signal",
            "subaward_before_prime_action_date",
            "same_prime_and_sub_parent_uei",
            "officer_overlap_prime_sub",
        ]
    )
    if convergent or shared_control or pass_through_plus:
        return "CANDIDATE_FOR_PUBLIC_CORROBORATION"
    if row.get("high_pass_through_ratio", False) or row.get("pass_through_review_flag", False):
        return "HIGH_PASS_THROUGH_CONTEXT_ONLY_REQUIRES_CORROBORATION"
    return "NO_CONVERGENT_PUBLIC_REVIEW_SIGNAL"


def why_surfaced(row: pd.Series) -> str:
    reasons: list[str] = []
    reason_map = {
        "subaward_before_prime_action_date": "subaward date precedes loaded prime first action date",
        "zero_dollar_subaward_record": "zero-dollar subaward record preserved as a data-quality anomaly",
        "same_uei_zero_dollar_data_quality_artifact": "same UEI appears for prime and subawardee on a zero-dollar row; this is a data-quality artifact and not subcontracting evidence",
        "subaward_amount_exceeds_loaded_prime_value": "subaward amount exceeds loaded prime value",
        "cumulative_subawards_exceed_prime_value": "cumulative subawards exceed loaded prime value",
        "probable_duplicate_self_reporting_artifact": "same prime/subaward identifiers and amount/date appear duplicated, with the same-UEI row excluded from cumulative subaward totals unless separately validated",
        "high_pass_through_ratio_80": "cumulative subawards are at least 80% of loaded prime value",
        "high_pass_through_ratio_95": "cumulative subawards are at least 95% of loaded prime value",
        "high_pass_through_ratio_100": "cumulative subawards are at least 100% of loaded prime value",
        "pass_through_review_flag": "subaward or cumulative subawards are at least 50% of loaded prime value, requiring workshare review",
        "same_prime_and_sub_uei": "prime and subawardee have the same UEI",
        "same_prime_and_sub_parent_uei": "prime and subawardee share parent UEI",
        "same_prime_and_sub_normalized_address": "prime and subawardee share normalized address",
        "officer_overlap_prime_sub": "prime and subawardee officer names overlap",
        "subawardee_officer_reused_across_many_subawardees": "subawardee officer reused across many loaded subawardees",
        "prime_setaside_with_large_noneligible_subawardee": "set-aside prime has a large subawardee without loaded eligibility text",
        "prime_thin_history_subcontracts_core_work": "thin loaded prime history plus apparent core-work subcontracting",
        "prime_weak_competition_supporting_signal": "loaded prime competition text suggests limited competition",
    }
    for col, label in reason_map.items():
        if bool(row.get(col, False)):
            reasons.append(label)
    if row.get("data_quality_warning"):
        reasons.append(f"data quality warning: {row.get('data_quality_warning')}")
    return "; ".join(reasons) if reasons else "No convergent relationship signal in loaded public-source fields."


def innocent_explanations(row: pd.Series) -> str:
    explanations = [
        "normal teaming, mentor-protege, joint venture, affiliate, or approved subcontracting structure",
        "systems integrator, construction manager, disaster-response, or other prime model with heavy subcontracting",
        "timing differences between subaward reporting and prime transaction publication",
        "entity/address normalization collision or stale public profile data",
    ]
    if row.get("data_quality_warning"):
        explanations.append("incomplete prime file parts or loaded value fields that do not reflect the full award lifecycle")
    if row.get("same_uei_zero_dollar_data_quality_artifact"):
        explanations.append("same-UEI zero-dollar rows can be source-system artifacts and should not be treated as subcontracting, pass-through, or ratio evidence")
    if row.get("prime_setaside_with_large_noneligible_subawardee"):
        explanations.append("subawardee eligibility text may be missing, stale, or recorded under an affiliate")
    return "; ".join(explanations)


def public_sources_next(row: pd.Series) -> str:
    return "; ".join(
        [
            "USASpending award profile and downloadable transaction history",
            "SAM.gov entity registration, representations, certifications, and exclusion status",
            "FPDS award notice, set-aside, competition, NAICS/PSC, and modification history",
            "state business registry for officers, registered agents, addresses, and parent entities",
            "contract file/public solicitation materials for subcontracting plan, teaming, and consent-to-subcontract context",
        ]
    )


def entity_id(row: pd.Series, role: str) -> str:
    if role == "prime":
        uei = row.get("normalized_prime_awardee_uei", "")
        name = row.get("normalized_prime_awardee_name", "")
    elif role == "subawardee":
        uei = row.get("normalized_subawardee_uei", "")
        name = row.get("normalized_subawardee_name", "")
    elif role == "prime_parent":
        uei = row.get("normalized_prime_awardee_parent_uei", "")
        name = row.get("normalized_prime_awardee_parent_name", "")
    else:
        uei = row.get("normalized_subawardee_parent_uei", "")
        name = row.get("normalized_subawardee_parent_name", "")
    if uei:
        return f"ENTITY:UEI:{uei}"
    return f"ENTITY:NAME:{stable_hash(name)}" if name else ""


def stable_hash(value: str) -> str:
    return hashlib.sha1(value.encode("utf-8")).hexdigest()[:16]


def build_graph(scored: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    nodes: dict[str, dict[str, Any]] = {}
    edge_rows: list[dict[str, Any]] = []

    def add_node(node_id: str, node_type: str, label: str, **extra: Any) -> None:
        if not node_id:
            return
        current = nodes.setdefault(
            node_id,
            {"node_id": node_id, "node_type": node_type, "label": label, "source_count": 0},
        )
        current["source_count"] += 1
        for key, value in extra.items():
            if value and not current.get(key):
                current[key] = value

    def add_edge(source: str, target: str, edge_type: str, row: pd.Series, evidence: str = "") -> None:
        if not source or not target:
            return
        edge_rows.append(
            {
                "source_node_id": source,
                "target_node_id": target,
                "edge_type": edge_type,
                "prime_award_unique_key": row.get("prime_award_unique_key", ""),
                "subaward_unique_key": row.get("subaward_unique_key", ""),
                "amount": row.get("_subaward_amount", ""),
                "evidence": evidence,
            }
        )

    for _, row in scored.iterrows():
        prime = entity_id(row, "prime")
        sub = entity_id(row, "subawardee")
        prime_parent = entity_id(row, "prime_parent")
        sub_parent = entity_id(row, "sub_parent")
        award = f"AWARD:{row.get('prime_award_unique_key', '')}" if row.get("prime_award_unique_key") else ""
        prime_addr = f"ADDRESS:{stable_hash(row.get('normalized_prime_awardee_address', ''))}" if row.get("normalized_prime_awardee_address") else ""
        sub_addr = f"ADDRESS:{stable_hash(row.get('normalized_subawardee_address', ''))}" if row.get("normalized_subawardee_address") else ""

        add_node(prime, "prime_entity", row.get("prime_awardee_name", ""), uei=row.get("normalized_prime_awardee_uei", ""))
        add_node(sub, "subawardee_entity", row.get("subawardee_name", ""), uei=row.get("normalized_subawardee_uei", ""))
        add_node(prime_parent, "parent_entity", row.get("prime_awardee_parent_name", ""), uei=row.get("normalized_prime_awardee_parent_uei", ""))
        add_node(sub_parent, "parent_entity", row.get("subawardee_parent_name", ""), uei=row.get("normalized_subawardee_parent_uei", ""))
        add_node(award, "award", row.get("prime_award_unique_key", ""))
        add_node(prime_addr, "address", row.get("normalized_prime_awardee_address", ""))
        add_node(sub_addr, "address", row.get("normalized_subawardee_address", ""))

        add_edge(prime, award, "PRIME_WON_AWARD", row, "critical join uses subawards.prime_award_unique_key to primes.contract_award_unique_key")
        add_edge(prime, sub, "PRIME_TO_SUBAWARD", row, row.get("why_surfaced", ""))
        add_edge(prime, prime_addr, "SHARES_ADDRESS", row, row.get("normalized_prime_awardee_address", ""))
        add_edge(sub, sub_addr, "SHARES_ADDRESS", row, row.get("normalized_subawardee_address", ""))
        add_edge(prime, prime_parent, "SHARES_PARENT", row, "")
        add_edge(sub, sub_parent, "SHARES_PARENT", row, "")
        if row.get("same_prime_and_sub_uei", False):
            add_edge(prime, sub, "SAME_UEI", row, "same normalized UEI")
        for officer in row.get("_prime_officers", set()):
            officer_id = f"OFFICER:{stable_hash(officer)}"
            add_node(officer_id, "officer_name", officer)
            add_edge(prime, officer_id, "SHARES_OFFICER", row, officer)
        for officer in row.get("_subawardee_officers", set()):
            officer_id = f"OFFICER:{stable_hash(officer)}"
            add_node(officer_id, "officer_name", officer)
            add_edge(sub, officer_id, "SHARES_OFFICER", row, officer)

    return pd.DataFrame(nodes.values()), pd.DataFrame(edge_rows)


def write_schema_profile(
    output_dir: Path,
    subawards: pd.DataFrame,
    primes: pd.DataFrame,
    sub_sources: list[CsvSource],
    prime_sources: list[CsvSource],
    warnings: list[str],
    prime_matching_incomplete: bool,
) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    prime_keys = set(primes.get("contract_award_unique_key", pd.Series(dtype="object")).dropna().astype(str))
    sub_prime_keys = subawards.get("prime_award_unique_key", pd.Series(dtype="object")).dropna().astype(str)
    matched_rows = sub_prime_keys.isin(prime_keys).sum() if prime_keys else 0
    matched_unique = len(set(sub_prime_keys) & prime_keys) if prime_keys else 0

    profile_lines = [
        "# Subaward Schema Profile",
        "",
        REVIEW_LANGUAGE,
        "",
        "## Counts",
        "",
        f"- Subaward rows: {len(subawards):,}",
        f"- Subaward columns: {len(subawards.columns):,}",
        f"- Unique subaward prime_award_unique_key count: {sub_prime_keys.nunique():,}",
        f"- Unique subawardee_uei count: {subawards.get('subawardee_uei', pd.Series(dtype='object')).dropna().nunique():,}",
        f"- Unique prime_awardee_uei count: {subawards.get('prime_awardee_uei', pd.Series(dtype='object')).dropna().nunique():,}",
        f"- Prime rows loaded: {len(primes):,}",
        f"- Prime columns loaded: {len(primes.columns):,}",
        f"- Unique prime contract_award_unique_key count: {len(prime_keys):,}",
        f"- Subaward rows with prime keys matching loaded primes: {matched_rows:,}",
        f"- Unique subaward prime keys matching loaded primes: {matched_unique:,}",
        f"- Prime matching incomplete: {prime_matching_incomplete}",
        "",
        "## Loaded Files",
        "",
        "### Subawards",
        *[f"- {source.label}" for source in sub_sources],
        "",
        "### Prime Transactions",
        *[f"- {source.label}" for source in prime_sources],
        "",
        "## Warnings",
        "",
        *([f"- {warning}" for warning in warnings] if warnings else ["- None"]),
        "",
        "## Subaward Columns",
        "",
        *[f"- {col}" for col in subawards.columns],
        "",
        "## Prime Columns",
        "",
        *[f"- {col}" for col in primes.columns],
        "",
    ]
    (output_dir / "schema_profile_subawards.md").write_text("\n".join(profile_lines), encoding="utf-8")

    print(f"Subaward rows: {len(subawards):,}")
    print(f"Subaward columns: {len(subawards.columns):,}")
    print(f"Unique prime_award_unique_key: {sub_prime_keys.nunique():,}")
    print(f"Unique subawardee_uei: {subawards.get('subawardee_uei', pd.Series(dtype='object')).dropna().nunique():,}")
    print(f"Unique prime_awardee_uei: {subawards.get('prime_awardee_uei', pd.Series(dtype='object')).dropna().nunique():,}")
    print(f"Subaward rows matching loaded prime contract_award_unique_key: {matched_rows:,}")
    print(f"Unique subaward prime keys matching loaded primes: {matched_unique:,}")


def write_findings(
    output_dir: Path,
    scored: pd.DataFrame,
    warnings: list[str],
    prime_matching_incomplete: bool,
) -> None:
    candidates = scored[
        scored["relationship_review_category"].isin(
            ["CANDIDATE_FOR_PUBLIC_CORROBORATION", "DATA_QUALITY_WARNING_REQUIRES_SOURCE_VALIDATION"]
        )
    ].copy()
    candidates["_sort_amount"] = pd.to_numeric(candidates["_subaward_amount"], errors="coerce").fillna(0)
    candidates = candidates.sort_values(["relationship_signal_count", "_sort_amount"], ascending=[False, False]).head(25)

    unmatched = scored[~scored["prime_key_matched_loaded_primes"]]["prime_award_unique_key"].dropna().drop_duplicates().head(100)
    data_quality = scored[scored["data_quality_warning"].astype(str).ne("")]

    lines = [
        "# Subaward Findings",
        "",
        REVIEW_LANGUAGE,
        "",
        "## Summary",
        "",
        f"- Loaded relationship rows scored: {len(scored):,}",
        f"- Top candidates listed below: {len(candidates):,}",
        f"- Data quality warning rows: {len(data_quality):,}",
        f"- Prime matching incomplete: {prime_matching_incomplete}",
        "",
        "High pass-through is treated as context only unless it converges with another signal such as set-aside context, shared ownership/control, thin loaded prime history, weak competition text, or apparent timing inconsistency.",
        "",
        "## Top 25 Relationship Candidates",
        "",
    ]
    if candidates.empty:
        lines.append("- None surfaced under the convergent-evidence rule.")
    for idx, (_, row) in enumerate(candidates.iterrows(), start=1):
        amount = row.get("_subaward_amount")
        amount_text = f"${amount:,.2f}" if pd.notna(amount) else "amount not loaded"
        lines.extend(
            [
                f"### {idx}. {safe_md(row.get('prime_awardee_name'))} -> {safe_md(row.get('subawardee_name'))}",
                "",
                f"- Review category: {row.get('relationship_review_category')}",
                f"- Prime award key: `{row.get('prime_award_unique_key', '')}`",
                f"- Subaward key: `{row.get('subaward_unique_key', '')}`",
                f"- Subaward amount: {amount_text}",
                f"- Why surfaced: {safe_md(row.get('why_surfaced'))}",
                f"- Innocent explanations to test: {safe_md(row.get('innocent_explanations_to_test'))}",
                f"- Public sources to check next: {safe_md(row.get('public_sources_to_check_next'))}",
                "",
            ]
        )

    lines.extend(
        [
            "## Unmatched Prime Keys Due To Missing Prime Parts",
            "",
        ]
    )
    if prime_matching_incomplete and not unmatched.empty:
        lines.extend([f"- `{key}`" for key in unmatched])
    elif prime_matching_incomplete:
        lines.append("- None among loaded subaward rows.")
    else:
        lines.append("- Prime files do not appear incomplete from part naming; unmatched keys, if any, require source validation but are not attributed to missing parts here.")

    lines.extend(["", "## Data Quality Warnings", ""])
    if data_quality.empty:
        lines.append("- None.")
    else:
        warning_counts = data_quality["data_quality_warning"].value_counts()
        lines.extend([f"- {warning}: {count:,} rows" for warning, count in warning_counts.items()])

    lines.extend(["", "## Pipeline Warnings", ""])
    lines.extend([f"- {warning}" for warning in warnings] if warnings else ["- None."])
    lines.append("")
    (output_dir / "subaward_findings.md").write_text("\n".join(lines), encoding="utf-8")


def safe_md(value: Any) -> str:
    if pd.isna(value):
        return ""
    return str(value).replace("\n", " ").strip()


def write_csv(df: pd.DataFrame, path: Path) -> None:
    serializable = df.copy()
    for col in serializable.columns:
        if serializable[col].map(lambda value: isinstance(value, set)).any():
            serializable[col] = serializable[col].map(lambda value: "; ".join(sorted(value)) if isinstance(value, set) else value)
    serializable.to_csv(path, index=False, quoting=csv.QUOTE_MINIMAL)


def write_no_input_outputs(
    output_dir: Path,
    subawards: pd.DataFrame,
    primes: pd.DataFrame,
    sub_sources: list[CsvSource],
    prime_sources: list[CsvSource],
    warnings: list[str],
    message: str,
) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    write_schema_profile(output_dir, subawards, primes, sub_sources, prime_sources, warnings + [message], True)
    write_csv(pd.DataFrame(), output_dir / "subaward_relationships_scored.csv")
    write_csv(pd.DataFrame(), output_dir / "entity_network_nodes.csv")
    write_csv(pd.DataFrame(), output_dir / "entity_network_edges.csv")
    write_csv(pd.DataFrame(), output_dir / "subaward_candidates_for_public_corroboration.csv")
    lines = [
        "# Subaward Findings",
        "",
        REVIEW_LANGUAGE,
        "",
        "## Summary",
        "",
        f"- {message}",
        "- No candidates were scored because required input files were not loaded.",
        "",
        "## Top 25 Relationship Candidates",
        "",
        "- None; input files are missing.",
        "",
        "## Unmatched Prime Keys Due To Missing Prime Parts",
        "",
        "- None; input files are missing.",
        "",
        "## Data Quality Warnings",
        "",
        f"- {message}",
        "",
        "## Pipeline Warnings",
        "",
        *[f"- {warning}" for warning in warnings],
        "",
    ]
    (output_dir / "subaward_findings.md").write_text("\n".join(lines), encoding="utf-8")


def run(
    raw_dir: Path,
    output_dir: Path,
    dhs_only: bool = True,
    min_award_amount: float = 1_000_000,
    limit: int | None = None,
    top_n: int | None = None,
) -> int:
    output_dir.mkdir(parents=True, exist_ok=True)
    subawards, primes, sub_sources, prime_sources, warnings = load_contract_frames(raw_dir)
    if limit is not None:
        if not subawards.empty:
            subawards = subawards.head(max(limit, 0)).copy()
        if not primes.empty:
            primes = primes.head(max(limit, 0)).copy()
        warnings.append(f"Input rows limited by --limit to {max(limit, 0):,} rows per loaded file type.")
    part_incomplete, part_warnings = prime_part_warnings(prime_sources)
    warnings.extend(part_warnings)

    if subawards.empty:
        message = f"No subaward files named {SUBAWARD_PREFIX}*.csv were found in {raw_dir}"
        write_no_input_outputs(output_dir, subawards, primes, sub_sources, prime_sources, warnings, message)
        print(message, file=sys.stderr)
        return 1
    if "prime_award_unique_key" not in subawards.columns:
        print("Subaward files are missing required prime_award_unique_key column.", file=sys.stderr)
        return 1
    if primes.empty:
        warnings.append("No prime transaction files loaded. Prime joins and value checks are unavailable.")
        prime_matching_incomplete = True
        prime_agg = pd.DataFrame(columns=["contract_award_unique_key"])
    else:
        if "contract_award_unique_key" not in primes.columns:
            print("Prime transaction files are missing required contract_award_unique_key column.", file=sys.stderr)
            return 1
        prime_matching_incomplete = part_incomplete
        prime_agg = aggregate_primes(primes)

    write_schema_profile(
        output_dir,
        subawards,
        primes,
        sub_sources,
        prime_sources,
        warnings,
        prime_matching_incomplete,
    )
    scored = add_typology_scoring(
        add_relationship_features(subawards, prime_agg, prime_matching_incomplete),
        min_award_amount=min_award_amount,
    )
    scored, amount_warnings = reconcile_dataframe(scored)
    scored, removed_non_dhs = filter_dhs(scored, dhs_only=dhs_only)
    if dhs_only:
        warnings.append(f"DHS-only filter removed {removed_non_dhs:,} non-DHS subaward relationship rows.")
    nodes, edges = build_graph(scored)

    scored_path = output_dir / "subaward_relationships_scored.csv"
    candidates_path = output_dir / "subaward_candidates_for_public_corroboration.csv"
    write_csv(scored, scored_path)
    write_csv(amount_warnings, output_dir / "amount_reconciliation_warnings.csv")
    write_csv(nodes, output_dir / "entity_network_nodes.csv")
    write_csv(edges, output_dir / "entity_network_edges.csv")
    candidates = scored[
        scored["relationship_review_category"].isin(
            ["CANDIDATE_FOR_PUBLIC_CORROBORATION", "DATA_QUALITY_WARNING_REQUIRES_SOURCE_VALIDATION"]
        )
    ].copy()
    if top_n is not None:
        candidates = candidates.nlargest(max(top_n, 0), "priority_score") if "priority_score" in candidates.columns else candidates.head(max(top_n, 0))
    write_csv(candidates, candidates_path)
    write_findings(output_dir, scored, warnings, prime_matching_incomplete)

    print(f"Wrote {scored_path}")
    print(f"Wrote {output_dir / 'entity_network_edges.csv'}")
    print(f"Wrote {output_dir / 'entity_network_nodes.csv'}")
    print(f"Wrote {candidates_path}")
    print(f"Wrote {output_dir / 'amount_reconciliation_warnings.csv'}")
    print(f"Wrote {output_dir / 'subaward_findings.md'}")
    print(f"Wrote {output_dir / 'schema_profile_subawards.md'}")
    return 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run public-source subaward relationship triage.")
    parser.add_argument("--raw-dir", type=Path, default=Path("data/raw"), help="Directory containing raw CSV and zip files.")
    parser.add_argument("--output-dir", type=Path, default=Path("outputs"), help="Directory for generated outputs.")
    parser.add_argument("--dhs-only", dest="dhs_only", action="store_true", default=True, help="Restrict triage to DHS awards. Default for this project.")
    parser.add_argument("--no-dhs-only", dest="dhs_only", action="store_false", help="Include non-DHS awards.")
    parser.add_argument("--min-award-amount", type=float, default=1_000_000, help="High-value review amount used for prioritization.")
    parser.add_argument("--limit", type=int, default=None, help="Maximum raw rows to process. Defaults to all rows.")
    parser.add_argument("--top-n", type=int, default=None, help="Optional cap on candidate rows written by this stage. Defaults to all candidates.")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    return run(args.raw_dir, args.output_dir, args.dhs_only, args.min_award_amount, args.limit, args.top_n)


if __name__ == "__main__":
    raise SystemExit(main())
