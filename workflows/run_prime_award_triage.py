#!/usr/bin/env python3
"""Build prime award anomaly triage outputs from public contract data.

This workflow is anomaly triage only. It surfaces candidates for public-source
review. It does not label fraud or infer wrongdoing. All flags require
corroboration with public records and innocent-explanation testing before any
further interpretation.
"""

from __future__ import annotations

import argparse
import csv
import re
import string
import sys
import zipfile
from pathlib import Path
from typing import Any

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.triage_features import add_typology_scoring, filter_dhs
from src.amount_reconciliation import infer_piid_from_award_key, reconcile_dataframe


PRIME_CSV_PATTERNS = ("Contracts_PrimeTransactions", "PrimeTransactions")
REVIEW_LANGUAGE = (
    "This output is anomaly triage only. A surfaced award or entity is a candidate "
    "for public-source review. It requires corroboration with public records and "
    "innocent-explanation testing. Public contract data cannot prove fraud or wrongdoing."
)

NOT_COMPETED_TERMS = frozenset({
    "NOT COMPETED",
    "NOT COMPETED UNDER SAP",
    "NOT AVAILABLE FOR COMPETITION",
    "FOLLOW ON TO COMPETED ACTION",
})

SOLE_SOURCE_TERMS = frozenset({
    "SOLE SOURCE",
    "ONLY ONE SOURCE",
    "ONE SOURCE",
    "UNSOLICITED RESEARCH",
})

LIMITED_COMPETITION_TERMS = frozenset({
    "URGENCY",
    "AUTHORIZED BY STATUTE",
    "INTERNATIONAL AGREEMENT",
    "AUTHORIZED RESALE",
    "NATIONAL SECURITY",
})

SET_ASIDE_TERMS = frozenset({
    "SMALL BUSINESS",
    "8A",
    "8(A)",
    "HUBZONE",
    "WOMEN",
    "VETERAN",
    "SDVOSB",
    "DISADVANTAGED",
    "SDB",
    "WOSB",
    "EDWOSB",
    "SERVICE DISABLED",
})

DEFAULT_PUBLIC_CHECKS = (
    "Check USASpending full transaction history and award profile; FPDS award notice, "
    "competition justification, set-aside rationale, NAICS/PSC, and modification history; "
    "SAM.gov registration, representations, certifications, and exclusions; "
    "state business registry for officers, registered agent, status, and incorporation date; "
    "address and property context; oversight.gov, GAO bid protest records, and public "
    "court and media sources."
)

CANDIDATE_REVIEW_SCORE_THRESHOLD = 25

FLAG_WEIGHTS: dict[str, int] = {
    "flag_not_competed": 22,
    "flag_sole_source": 18,
    "flag_limited_competition": 10,
    "flag_one_offer": 12,
    "flag_high_dollar_value_p99": 20,
    "flag_high_dollar_value_p95": 10,
    "flag_round_number_value": 6,
    "flag_many_modifications": 10,
    "flag_high_recipient_concentration": 12,
    "flag_repeated_agency_awards": 8,
    "flag_address_reuse": 12,
    "flag_missing_recipient": 12,
    "flag_missing_agency": 6,
    "flag_missing_psc": 6,
    "flag_missing_naics": 6,
    "flag_missing_address": 6,
    "flag_setaside": 4,
}

REASON_MAP: dict[str, str] = {
    "flag_not_competed": "award not competed or not available for competition",
    "flag_sole_source": "sole-source or only-one-source justification in competition text",
    "flag_limited_competition": "limited-competition basis in competition text",
    "flag_one_offer": "only one offer received",
    "flag_high_dollar_value_p99": "award value at or above the 99th percentile in this dataset",
    "flag_high_dollar_value_p95": "award value at or above the 95th percentile in this dataset",
    "flag_round_number_value": "award value is divisible by $1,000 (round number pattern)",
    "flag_many_modifications": "five or more loaded transactions recorded for this award key",
    "flag_high_recipient_concentration": (
        "recipient accounts for more than 10% of total loaded dollars or more than 50 awards"
    ),
    "flag_repeated_agency_awards": (
        "same awarding agency has five or more awards to this recipient in the loaded data"
    ),
    "flag_address_reuse": "recipient address shared by three or more distinct UEIs in the loaded data",
    "flag_missing_recipient": "missing recipient UEI and recipient name",
    "flag_missing_agency": "missing awarding agency name",
    "flag_missing_psc": "missing product or service code",
    "flag_missing_naics": "missing NAICS code",
    "flag_missing_address": "missing recipient address line 1",
    "flag_setaside": "set-aside type present (additional context required)",
}

FIRST_COLS = [
    "recipient_uei",
    "recipient_name",
    "recipient_parent_uei",
    "recipient_parent_name",
    "awarding_agency_code",
    "awarding_agency_name",
    "awarding_sub_agency_code",
    "awarding_sub_agency_name",
    "awarding_office_name",
    "type_of_set_aside",
    "type_of_set_aside_code",
    "extent_competed",
    "extent_competed_code",
    "naics_code",
    "naics_description",
    "product_or_service_code",
    "product_or_service_code_description",
    "recipient_address_line_1",
    "recipient_address_line_2",
    "recipient_city_name",
    "recipient_state_code",
    "recipient_zip_4_code",
    "award_type",
    "award_type_code",
    "type_of_contract_pricing",
    "contracting_officers_determination_of_business_size",
    "number_of_offers_received",
    "highly_compensated_officer_1_name",
    "highly_compensated_officer_2_name",
    "highly_compensated_officer_3_name",
    "highly_compensated_officer_4_name",
    "highly_compensated_officer_5_name",
]


# ---------------------------------------------------------------------------
# Text / money normalization helpers
# ---------------------------------------------------------------------------

def normalize_text(value: Any) -> str:
    if pd.isna(value):
        return ""
    text = str(value).strip().upper()
    text = text.translate(str.maketrans("", "", string.punctuation))
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def normalize_uei(value: Any) -> str:
    return normalize_text(value).replace(" ", "")


def clean_money(series: pd.Series) -> pd.Series:
    return pd.to_numeric(
        series.astype(str).str.replace(",", "", regex=False).str.replace("$", "", regex=False),
        errors="coerce",
    )


def first_non_empty(values: pd.Series) -> str:
    for value in values:
        if pd.notna(value) and str(value).strip():
            return str(value)
    return ""


def get_col(df: pd.DataFrame, *names: str) -> pd.Series:
    """Return first column in df that matches any name, else empty strings."""
    for name in names:
        if name in df.columns:
            return df[name]
    return pd.Series([""] * len(df), index=df.index, dtype="object")


def text_any(series: pd.Series, terms: frozenset[str]) -> pd.Series:
    return series.map(lambda v: any(term in normalize_text(v) for term in terms))


def is_missing(series: pd.Series) -> pd.Series:
    return series.map(lambda v: pd.isna(v) or str(v).strip() == "")


# ---------------------------------------------------------------------------
# Source discovery and loading
# ---------------------------------------------------------------------------

def is_prime_csv(name: str) -> bool:
    return any(pattern in name for pattern in PRIME_CSV_PATTERNS)


def discover_prime_sources(raw_dir: Path) -> tuple[list[tuple[Path, str | None]], list[str]]:
    sources: list[tuple[Path, str | None]] = []
    warnings: list[str] = []
    if not raw_dir.exists():
        return sources, [f"Raw input directory does not exist: {raw_dir}"]
    for path in sorted(raw_dir.iterdir()):
        if path.is_dir():
            continue
        if path.suffix.lower() == ".csv" and is_prime_csv(path.name):
            sources.append((path, None))
        elif path.suffix.lower() == ".zip":
            try:
                with zipfile.ZipFile(path) as zf:
                    for member in sorted(zf.namelist()):
                        if member.endswith("/") or not member.lower().endswith(".csv"):
                            continue
                        if is_prime_csv(Path(member).name):
                            sources.append((path, member))
            except zipfile.BadZipFile:
                warnings.append(f"Could not read zip file: {path.name}")
    if not sources:
        warnings.append(f"No prime transaction CSV files found in {raw_dir}")
    return sources, warnings


def read_prime_source(path: Path, member: str | None) -> tuple[pd.DataFrame, str]:
    label = f"{path.name}:{member}" if member else path.name
    kwargs: dict[str, Any] = {
        "dtype": "string",
        "keep_default_na": False,
        "na_values": ["", "NA", "N/A", "NULL", "null"],
        "low_memory": False,
    }
    try:
        if member:
            with zipfile.ZipFile(path) as zf:
                with zf.open(member) as handle:
                    df = pd.read_csv(handle, **kwargs)
        else:
            df = pd.read_csv(path, **kwargs)
        df["_source_file"] = label
        return df, label
    except Exception as exc:
        return pd.DataFrame(), label


def load_prime_frames(raw_dir: Path) -> tuple[pd.DataFrame, list[str], list[str]]:
    sources, warnings = discover_prime_sources(raw_dir)
    frames: list[pd.DataFrame] = []
    labels: list[str] = []
    for path, member in sources:
        df, label = read_prime_source(path, member)
        if not df.empty:
            frames.append(df)
            labels.append(label)
    if not frames:
        return pd.DataFrame(), labels, warnings
    combined = pd.concat(frames, ignore_index=True, sort=False)
    return combined, labels, warnings


# ---------------------------------------------------------------------------
# Award-level aggregation
# ---------------------------------------------------------------------------

def aggregate_by_award(primes: pd.DataFrame) -> pd.DataFrame:
    """Collapse raw prime transactions to one row per contract_award_unique_key."""
    df = primes.copy()

    money_cols = [
        "federal_action_obligation",
        "total_dollars_obligated",
        "current_total_value_of_award",
        "base_and_exercised_options_value",
        "base_and_all_options_value",
        "potential_total_value_of_award",
    ]
    for col in money_cols:
        if col in df.columns:
            df[col] = clean_money(df[col])
        else:
            df[col] = pd.NA

    # Always create _action_date so agg_spec always includes a list, giving us a MultiIndex
    df["_action_date"] = pd.to_datetime(
        df["action_date"] if "action_date" in df.columns else pd.Series(pd.NaT, index=df.index),
        errors="coerce",
    )

    present_first = [c for c in FIRST_COLS if c in df.columns]

    agg_spec: dict[str, Any] = {"_action_date": ["min", "max"]}
    for col in present_first:
        agg_spec[col] = first_non_empty
    if "federal_action_obligation" in df.columns:
        agg_spec["federal_action_obligation"] = "sum"
    for col in [
        "total_dollars_obligated",
        "current_total_value_of_award",
        "base_and_exercised_options_value",
        "base_and_all_options_value",
        "potential_total_value_of_award",
    ]:
        if col in df.columns:
            agg_spec[col] = "max"

    grouped = df.groupby("contract_award_unique_key", dropna=False).agg(agg_spec)
    grouped.columns = [
        "_".join(str(c) for c in col).rstrip("_") if isinstance(col, tuple) else str(col)
        for col in grouped.columns
    ]
    grouped = grouped.reset_index()

    renames: dict[str, str] = {}
    if "_action_date_min" in grouped.columns:
        renames["_action_date_min"] = "first_action_date"
    if "_action_date_max" in grouped.columns:
        renames["_action_date_max"] = "latest_action_date"
    if "federal_action_obligation_sum" in grouped.columns:
        renames["federal_action_obligation_sum"] = "total_federal_action_obligation"
    for col in [
        "total_dollars_obligated",
        "current_total_value_of_award",
        "base_and_exercised_options_value",
        "base_and_all_options_value",
        "potential_total_value_of_award",
    ]:
        agg_col = f"{col}_max"
        if agg_col in grouped.columns:
            renames[agg_col] = col
    grouped = grouped.rename(columns=renames)

    tx_counts = df.groupby("contract_award_unique_key", dropna=False).size().rename("transaction_count")
    grouped = grouped.merge(tx_counts, on="contract_award_unique_key", how="left")

    value_cols = [
        c for c in [
            "current_total_value_of_award",
            "total_dollars_obligated",
            "base_and_all_options_value",
            "total_federal_action_obligation",
        ]
        if c in grouped.columns
    ]
    if value_cols:
        grouped["best_available_value"] = (
            grouped[value_cols].apply(pd.to_numeric, errors="coerce").max(axis=1, skipna=True)
        )
    else:
        grouped["best_available_value"] = pd.NA
    grouped["candidate_type"] = "prime"
    grouped["amount_at_issue"] = grouped["best_available_value"]
    grouped["amount_at_issue_source"] = "prime_award_total/current/potential"
    grouped["amount_at_issue_basis"] = "best_available_value for one contract_award_unique_key"
    grouped["amount_at_issue_award_key"] = grouped["contract_award_unique_key"]
    grouped["amount_at_issue_piid"] = grouped["contract_award_unique_key"].map(infer_piid_from_award_key)
    grouped["amount_reconciliation_status"] = grouped["best_available_value"].map(lambda value: "ok" if pd.notna(value) else "unresolved")
    grouped["amount_reconciliation_warning"] = grouped["amount_reconciliation_status"].map(
        lambda status: "" if status == "ok" else "prime candidate missing amount provenance"
    )

    uei_candidates = ["recipient_uei_first_non_empty", "recipient_uei"]
    name_candidates = ["recipient_name_first_non_empty", "recipient_name"]
    raw_uei = get_col(grouped, *uei_candidates)
    raw_name = get_col(grouped, *name_candidates)
    grouped["_norm_uei"] = raw_uei.map(normalize_uei)
    grouped["_norm_name"] = raw_name.map(str)
    return grouped


# ---------------------------------------------------------------------------
# Award-level scoring
# ---------------------------------------------------------------------------

def score_awards(award_agg: pd.DataFrame) -> pd.DataFrame:
    df = award_agg.copy()

    val = pd.to_numeric(df.get("best_available_value", pd.Series(pd.NA, index=df.index)), errors="coerce")
    p95 = val.quantile(0.95)
    p99 = val.quantile(0.99)

    extent = get_col(df, "extent_competed_first_non_empty", "extent_competed")
    set_aside = get_col(df, "type_of_set_aside_first_non_empty", "type_of_set_aside")
    uei_series = get_col(df, "recipient_uei_first_non_empty", "recipient_uei", "_norm_uei").astype(str)
    addr_series = get_col(df, "recipient_address_line_1_first_non_empty", "recipient_address_line_1").fillna("").astype(str).str.strip()
    agency_series = get_col(df, "awarding_agency_name_first_non_empty", "awarding_agency_name").astype(str)

    # Competition flags
    df["flag_not_competed"] = text_any(extent, NOT_COMPETED_TERMS)
    df["flag_sole_source"] = text_any(extent, SOLE_SOURCE_TERMS)
    df["flag_limited_competition"] = text_any(extent, LIMITED_COMPETITION_TERMS)
    df["flag_setaside"] = text_any(set_aside, SET_ASIDE_TERMS)

    # Offer count
    offers = pd.to_numeric(
        get_col(df, "number_of_offers_received_first_non_empty", "number_of_offers_received"),
        errors="coerce",
    )
    df["flag_one_offer"] = offers.eq(1).fillna(False)

    # Dollar value quantiles
    df["flag_high_dollar_value_p95"] = val.ge(p95).fillna(False) & val.notna()
    df["flag_high_dollar_value_p99"] = val.ge(p99).fillna(False) & val.notna()

    # Round number: value > $10k and divisible by $1,000
    def _is_round(v: Any) -> bool:
        try:
            n = float(v)
            return not pd.isna(n) and n > 10_000 and (n % 1_000 == 0)
        except (TypeError, ValueError):
            return False

    df["flag_round_number_value"] = val.map(_is_round)

    # Many modifications
    tx = pd.to_numeric(df.get("transaction_count", pd.Series(pd.NA, index=df.index)), errors="coerce")
    df["flag_many_modifications"] = tx.ge(5).fillna(False)

    # Missing field flags
    df["flag_missing_recipient"] = (
        is_missing(get_col(df, "recipient_uei_first_non_empty", "recipient_uei", "_norm_uei"))
        & is_missing(get_col(df, "recipient_name_first_non_empty", "recipient_name", "_norm_name"))
    )
    df["flag_missing_agency"] = is_missing(get_col(df, "awarding_agency_name_first_non_empty", "awarding_agency_name"))
    df["flag_missing_psc"] = is_missing(get_col(df, "product_or_service_code_first_non_empty", "product_or_service_code"))
    df["flag_missing_naics"] = is_missing(get_col(df, "naics_code_first_non_empty", "naics_code"))
    df["flag_missing_address"] = is_missing(get_col(df, "recipient_address_line_1_first_non_empty", "recipient_address_line_1"))

    # Address reuse: same address string claimed by 3+ distinct UEIs
    addr_uei_df = pd.DataFrame({"addr": addr_series, "uei": uei_series})
    nonempty_addr = addr_uei_df[addr_uei_df["addr"].ne("")]
    if not nonempty_addr.empty:
        addr_uei_counts = nonempty_addr.groupby("addr")["uei"].nunique()
        reused_addrs = set(addr_uei_counts[addr_uei_counts >= 3].index)
        df["flag_address_reuse"] = addr_series.map(lambda a: bool(a) and a in reused_addrs)
    else:
        df["flag_address_reuse"] = False

    # High recipient concentration: >10% of total dataset dollars or >50 awards
    total_dollars = val.sum()
    uei_dollar = val.groupby(uei_series).sum()
    uei_count = uei_series.value_counts()
    concentrated_by_dollar = set(uei_dollar[uei_dollar > total_dollars * 0.10].index) if total_dollars > 0 else set()
    concentrated_by_count = set(uei_count[uei_count >= 50].index)
    concentrated = concentrated_by_dollar | concentrated_by_count
    df["flag_high_recipient_concentration"] = uei_series.map(lambda u: bool(u) and u in concentrated)

    # Repeated agency awards: same agency+uei pair 5+ times
    pair_counts = pd.DataFrame({"agency": agency_series, "uei": uei_series}).groupby(
        ["agency", "uei"], dropna=False
    ).size()
    repeated_pairs = set(pair_counts[pair_counts >= 5].index)
    df["flag_repeated_agency_awards"] = [
        bool(a) and bool(u) and (a, u) in repeated_pairs
        for a, u in zip(agency_series, uei_series)
    ]

    # Review score
    active_flags = [col for col in FLAG_WEIGHTS if col in df.columns]

    def _score(row: pd.Series) -> int:
        return min(100, sum(FLAG_WEIGHTS[col] for col in active_flags if bool(row.get(col, False))))

    df["review_score"] = df[active_flags].apply(_score, axis=1)

    # Reasons, limitations, innocent_explanations_to_test
    def _reasons(row: pd.Series) -> str:
        fired = [REASON_MAP[col] for col in active_flags if bool(row.get(col, False)) and col in REASON_MAP]
        return "; ".join(fired) if fired else "no flags fired"

    df["reasons"] = df[active_flags].apply(_reasons, axis=1)
    df["limitations"] = (
        "Contract-data-only triage. Flags can reflect normal procurement practices, "
        "lawful sole-source justifications, normal heavy-modification contracts, "
        "teaming or mentor-protege arrangements, reporting lag, or source-field "
        "normalization issues."
    )
    df["innocent_explanations_to_test"] = (
        "Lawful sole-source justification (only one responsible source, unusual urgency, "
        "follow-on to competed action, international agreement, or authorized by statute); "
        "normal heavy-modification contract; programmatic budget-line round number; "
        "shared address reflecting co-located offices, registered agent, or affiliates; "
        "high concentration reflecting agency reliance on specialized provider."
    )

    flag_count = df[active_flags].apply(lambda row: int(row.astype(str).isin({"True"}).sum()), axis=1)
    df["candidate_for_public_corroboration"] = (
        (df["review_score"] >= CANDIDATE_REVIEW_SCORE_THRESHOLD) & (flag_count >= 1)
    )

    return df


# ---------------------------------------------------------------------------
# Entity-level aggregation
# ---------------------------------------------------------------------------

def aggregate_entities(awards_scored: pd.DataFrame) -> pd.DataFrame:
    df = awards_scored.copy()
    uei_col = next(
        (c for c in ["recipient_uei_first_non_empty", "recipient_uei", "_norm_uei"] if c in df.columns),
        None,
    )
    name_col = next(
        (c for c in ["recipient_name_first_non_empty", "recipient_name", "_norm_name"] if c in df.columns),
        None,
    )
    agency_col = next(
        (c for c in ["awarding_agency_name_first_non_empty", "awarding_agency_name"] if c in df.columns),
        None,
    )
    if not uei_col:
        return pd.DataFrame()

    df["_uei_key"] = df[uei_col].fillna("").astype(str).str.strip()
    df["_val"] = pd.to_numeric(df.get("best_available_value", pd.Series(pd.NA, index=df.index)), errors="coerce").fillna(0)
    df["_score"] = pd.to_numeric(df.get("review_score", pd.Series(0, index=df.index)), errors="coerce").fillna(0)
    df["_is_candidate"] = df.get("candidate_for_public_corroboration", pd.Series(False, index=df.index)).astype(bool)

    entity_rows: list[dict[str, Any]] = []
    for uei_key, group in df.groupby("_uei_key", dropna=False):
        name = str(group[name_col].iloc[0]) if name_col and name_col in group.columns else ""
        agencies: list[str] = []
        if agency_col and agency_col in group.columns:
            agencies = sorted(group[agency_col].fillna("").astype(str).str.strip().unique().tolist())
            agencies = [a for a in agencies if a]
        total_dollars = group["_val"].sum()
        award_count = len(group)
        flagged_count = int(group["_is_candidate"].sum())
        max_score = int(group["_score"].max())
        avg_score = float(group["_score"].mean())
        reason_parts = [
            r for r in group.get("reasons", pd.Series(dtype="object")).fillna("").astype(str).unique()
            if r and r != "no flags fired"
        ]
        all_reasons = "; ".join(dict.fromkeys("; ".join(reason_parts).split("; ")))

        flagged_ratio = flagged_count / award_count if award_count > 0 else 0.0
        entity_score = int(min(100, max_score * 0.5 + avg_score * 0.3 + flagged_ratio * 20))

        is_candidate = flagged_count > 0 or entity_score >= CANDIDATE_REVIEW_SCORE_THRESHOLD
        entity_rows.append(
            {
                "recipient_uei": uei_key,
                "entity_name": name,
                "award_count": award_count,
                "total_dollars": round(total_dollars, 2),
                "candidate_type": "entity",
                "amount_at_issue": round(total_dollars, 2),
                "amount_at_issue_source": "entity_aggregate",
                "amount_at_issue_basis": f"aggregate across {award_count} awards",
                "amount_at_issue_award_key": "",
                "amount_at_issue_piid": "",
                "amount_reconciliation_status": "ok" if award_count > 0 else "unresolved",
                "amount_reconciliation_warning": "" if award_count > 0 else "entity aggregate missing award provenance",
                "agencies": "; ".join(agencies[:5]),
                "flagged_award_count": flagged_count,
                "max_review_score": max_score,
                "avg_review_score": round(avg_score, 1),
                "entity_review_score": entity_score,
                "reasons": all_reasons or "no flags fired",
                "candidate_for_public_corroboration": is_candidate,
                "why_flagged_plain_english": all_reasons if all_reasons else "No flags in loaded data.",
                "innocent_explanations_to_test": (
                    "Normal procurement patterns, large agency program portfolios, lawful "
                    "sole-source justifications, heavy-modification contracts, or reporting lag. "
                    "Corroborate with public sources before any further interpretation."
                ),
                "recommended_public_checks": DEFAULT_PUBLIC_CHECKS,
            }
        )

    entity_df = pd.DataFrame(entity_rows)
    if not entity_df.empty:
        entity_df = entity_df.sort_values("entity_review_score", ascending=False).reset_index(drop=True)
    return entity_df


# ---------------------------------------------------------------------------
# Candidate selection
# ---------------------------------------------------------------------------

def select_candidates(
    awards_scored: pd.DataFrame,
    entities_scored: pd.DataFrame,
    top_n: int | None = None,
) -> pd.DataFrame:
    """Top entities by entity_review_score, with per-entity aggregate flags attached."""
    if entities_scored.empty:
        return pd.DataFrame()

    candidates = entities_scored[
        entities_scored["candidate_for_public_corroboration"].astype(str).isin({"True", "1", "true", "TRUE"})
    ].copy()
    if candidates.empty:
        candidates = entities_scored.copy()
    if top_n is not None:
        candidates = candidates.head(top_n)

    # Attach aggregate boolean flag columns from award level
    flag_cols = [col for col in FLAG_WEIGHTS if col in awards_scored.columns]
    if flag_cols and not awards_scored.empty:
        uei_col = next(
            (c for c in ["recipient_uei_first_non_empty", "recipient_uei", "_norm_uei"] if c in awards_scored.columns),
            None,
        )
        if uei_col:
            awards_flags = awards_scored[[uei_col] + flag_cols].copy()
            awards_flags = awards_flags.rename(columns={uei_col: "_uei_key"})
            awards_flags["_uei_key"] = awards_flags["_uei_key"].fillna("").astype(str).str.strip()
            flag_agg = awards_flags.groupby("_uei_key")[flag_cols].any().reset_index()
            flag_agg = flag_agg.rename(columns={"_uei_key": "recipient_uei"})
            candidates = candidates.merge(flag_agg, on="recipient_uei", how="left")

    candidates = candidates.rename(columns={"recipient_uei": "entity_uei"})
    candidates["candidate_type"] = "entity"
    candidates["public_corroboration_next_steps"] = DEFAULT_PUBLIC_CHECKS
    return candidates


# ---------------------------------------------------------------------------
# Output writers
# ---------------------------------------------------------------------------

def write_csv(df: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False, quoting=csv.QUOTE_MINIMAL)


def write_schema_profile(
    output_dir: Path,
    primes: pd.DataFrame,
    labels: list[str],
    award_agg: pd.DataFrame,
    warnings: list[str],
) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)

    n_rows = len(primes)
    n_cols = len(primes.columns) if not primes.empty else 0
    unique_keys = (
        primes["contract_award_unique_key"].dropna().nunique()
        if "contract_award_unique_key" in primes.columns
        else 0
    )
    unique_recipients = (
        primes["recipient_uei"].dropna().nunique()
        if "recipient_uei" in primes.columns
        else 0
    )

    date_range = "not available"
    if "action_date" in primes.columns:
        dates = pd.to_datetime(primes["action_date"], errors="coerce").dropna()
        if not dates.empty:
            date_range = f"{dates.min().date()} to {dates.max().date()}"

    total_dollars = 0.0
    if "best_available_value" in award_agg.columns:
        total_dollars = float(pd.to_numeric(award_agg["best_available_value"], errors="coerce").sum())

    expected_columns = [
        "contract_award_unique_key",
        "recipient_uei",
        "recipient_name",
        "awarding_agency_name",
        "federal_action_obligation",
        "total_dollars_obligated",
        "current_total_value_of_award",
        "action_date",
        "extent_competed",
        "type_of_set_aside",
        "number_of_offers_received",
        "naics_code",
        "product_or_service_code",
        "recipient_address_line_1",
    ]
    missing_expected = [col for col in expected_columns if col not in primes.columns]

    lines = [
        "# Prime Award Schema Profile",
        "",
        REVIEW_LANGUAGE,
        "",
        "## Counts",
        "",
        f"- Total rows loaded: {n_rows:,}",
        f"- Total columns: {n_cols:,}",
        f"- Unique contract_award_unique_key values: {unique_keys:,}",
        f"- Unique recipient_uei values: {unique_recipients:,}",
        f"- Action date range: {date_range}",
        f"- Aggregated award rows (one per key): {len(award_agg):,}",
        f"- Total best-available value across aggregated awards: ${total_dollars:,.2f}",
        "",
        "## Loaded Files",
        "",
        *([f"- {label}" for label in labels] if labels else ["- None"]),
        "",
        "## Missing Expected Columns",
        "",
        *([f"- {col}" for col in missing_expected] if missing_expected else ["- None"]),
        "",
        "## Warnings",
        "",
        *([f"- {w}" for w in warnings] if warnings else ["- None"]),
        "",
        "## Columns In Loaded Data",
        "",
        *[f"- {col}" for col in primes.columns],
        "",
    ]
    (output_dir / "schema_profile_prime.md").write_text("\n".join(lines), encoding="utf-8")


def write_prime_findings(
    output_dir: Path,
    awards_scored: pd.DataFrame,
    entities_scored: pd.DataFrame,
    warnings: list[str],
) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)

    total_awards = len(awards_scored)
    total_entities = len(entities_scored) if not entities_scored.empty else 0

    n_candidates = 0
    if not awards_scored.empty and "candidate_for_public_corroboration" in awards_scored.columns:
        n_candidates = int(
            awards_scored["candidate_for_public_corroboration"].astype(str).isin({"True"}).sum()
        )

    # Flag distribution
    flag_cols = [col for col in FLAG_WEIGHTS if col in awards_scored.columns]
    flag_counts: dict[str, int] = {}
    if not awards_scored.empty:
        for col in flag_cols:
            flag_counts[col] = int(awards_scored[col].astype(str).isin({"True"}).sum())

    # Top 15 awards by review_score
    top_awards = (
        awards_scored.nlargest(15, "review_score")
        if not awards_scored.empty and "review_score" in awards_scored.columns
        else pd.DataFrame()
    )
    # Top 10 entities
    top_entities = (
        entities_scored.nlargest(10, "entity_review_score")
        if not entities_scored.empty and "entity_review_score" in entities_scored.columns
        else pd.DataFrame()
    )

    lines = [
        "# Prime Award Findings",
        "",
        REVIEW_LANGUAGE,
        "",
        "## Methodology",
        "",
        "This script loads prime contract transaction CSVs from USASpending bulk download ZIP files.",
        "It aggregates rows by contract_award_unique_key (one row per award), then applies",
        "rule-based anomaly flags and combines them into a review_score (0–100).",
        "Scores reflect the number and severity of signals in the loaded data only.",
        "A high score does not establish wrongdoing. All candidates require public-source",
        "corroboration before any further interpretation.",
        "",
        "Flags applied (see flag distribution below for counts):",
        "- flag_not_competed: extent_competed text contains not-competed or follow-on terms",
        "- flag_sole_source: extent_competed text contains sole-source or only-one-source terms",
        "- flag_limited_competition: extent_competed text contains urgency, statute, or similar terms",
        "- flag_one_offer: number_of_offers_received equals 1",
        "- flag_high_dollar_value_p95 / p99: best available award value at 95th or 99th percentile",
        "- flag_round_number_value: value >$10k and divisible by $1,000",
        "- flag_many_modifications: five or more loaded transactions for the same award key",
        "- flag_high_recipient_concentration: recipient has >10% of dataset dollars or >50 awards",
        "- flag_repeated_agency_awards: same agency+recipient pair appears 5+ times",
        "- flag_address_reuse: recipient address shared by 3+ distinct UEIs in loaded data",
        "- flag_missing_recipient / agency / psc / naics / address: required field absent",
        "- flag_setaside: set-aside type present (additional context required)",
        "",
        "## Summary",
        "",
        f"- Total awards scored: {total_awards:,}",
        f"- Total unique entities scored: {total_entities:,}",
        f"- Awards meeting candidate threshold (review_score >= {CANDIDATE_REVIEW_SCORE_THRESHOLD}): {n_candidates:,}",
        "",
        "## Flag Distribution",
        "",
        *(
            [f"- {col}: {count:,} awards" for col, count in sorted(flag_counts.items(), key=lambda x: x[1], reverse=True)]
            if flag_counts
            else ["- No flags computed (no award data loaded)."]
        ),
        "",
        "## Top 15 Awards By Review Score",
        "",
    ]

    uei_col = next((c for c in ["recipient_uei_first_non_empty", "recipient_uei"] if c in top_awards.columns), None)
    name_col = next((c for c in ["recipient_name_first_non_empty", "recipient_name"] if c in top_awards.columns), None)
    agency_col = next((c for c in ["awarding_agency_name_first_non_empty", "awarding_agency_name"] if c in top_awards.columns), None)

    if top_awards.empty:
        lines.append("- No awards scored.")
    for idx, (_, row) in enumerate(top_awards.iterrows(), start=1):
        val = row.get("best_available_value", "")
        try:
            val_text = f"${float(val):,.2f}" if pd.notna(val) and str(val).strip() else "not loaded"
        except (TypeError, ValueError):
            val_text = str(val)
        name = str(row.get(name_col, "") if name_col else "")
        uei = str(row.get(uei_col, "") if uei_col else "")
        agency = str(row.get(agency_col, "") if agency_col else "")
        lines.extend(
            [
                f"### {idx}. {row.get('contract_award_unique_key', '')}",
                "",
                f"- Recipient: {name} ({uei})",
                f"- Agency: {agency}",
                f"- Best available value: {val_text}",
                f"- Review score: {row.get('review_score', '')}",
                f"- Reasons: {row.get('reasons', '')}",
                f"- Limitations: {row.get('limitations', '')}",
                f"- Innocent explanations to test: {row.get('innocent_explanations_to_test', '')}",
                "",
            ]
        )

    lines.extend(["## Top 10 Entities By Entity Review Score", ""])
    if top_entities.empty:
        lines.append("- No entities scored.")
    for idx, (_, row) in enumerate(top_entities.iterrows(), start=1):
        try:
            dollars_text = f"${float(row.get('total_dollars', 0) or 0):,.2f}"
        except (TypeError, ValueError):
            dollars_text = str(row.get("total_dollars", ""))
        lines.extend(
            [
                f"### {idx}. {row.get('entity_name', '')} ({row.get('recipient_uei', '')})",
                "",
                f"- Award count: {row.get('award_count', '')}",
                f"- Total dollars: {dollars_text}",
                f"- Flagged award count: {row.get('flagged_award_count', '')}",
                f"- Entity review score: {row.get('entity_review_score', '')}",
                f"- Reasons: {row.get('reasons', '')}",
                "",
            ]
        )

    lines.extend(
        [
            "## False Positive Risks",
            "",
            "- Not-competed and sole-source awards can reflect lawful justifications documented in the contract file.",
            "- High dollar values may reflect large program scope normal for the agency and contract type.",
            "- Round dollar values are common in programmatic budget-line awards.",
            "- Many modifications are normal for long-duration or indefinite-delivery contracts.",
            "- High recipient concentration can reflect an agency's reliance on a specialized provider.",
            "- Address reuse can reflect shared offices, registered agents, or co-located affiliates.",
            "- Missing field flags can reflect source extraction, field normalization, or reporting lag.",
            "",
            "## Limitations",
            "",
            "- Triage uses only the loaded prime transaction file(s). Incomplete parts produce incomplete totals.",
            "- Dollar values may reflect base value only, not all exercised options, depending on the field used.",
            "- Entity concentration is measured within the loaded dataset only, not the full USASpending database.",
            "- review_score is a simple additive rule-based index, not a probabilistic fraud score.",
            "- No inference of fraud, deception, or wrongdoing is made or implied.",
            "- All candidates require public-source corroboration: USASpending, FPDS, SAM.gov,",
            "  state SOS, and other authoritative public records.",
            "",
            "## Pipeline Warnings",
            "",
            *([f"- {w}" for w in warnings] if warnings else ["- None."]),
            "",
        ]
    )
    (output_dir / "prime_findings.md").write_text("\n".join(lines), encoding="utf-8")


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

def run(
    raw_dir: Path,
    output_dir: Path,
    dhs_only: bool = True,
    min_award_amount: float = 1_000_000,
    limit: int | None = None,
    top_n: int | None = None,
) -> int:
    output_dir.mkdir(parents=True, exist_ok=True)

    primes, labels, warnings = load_prime_frames(raw_dir)
    if limit is not None and not primes.empty:
        primes = primes.head(max(limit, 0)).copy()
        warnings.append(f"Input rows limited by --limit to {len(primes):,} prime rows.")

    if primes.empty:
        msg = f"No prime transaction CSV files were loaded from {raw_dir}"
        write_csv(pd.DataFrame(), output_dir / "prime_awards_scored.csv")
        write_csv(pd.DataFrame(), output_dir / "prime_entities_scored.csv")
        write_csv(pd.DataFrame(), output_dir / "prime_candidates_for_public_corroboration.csv")
        write_schema_profile(output_dir, pd.DataFrame(), labels, pd.DataFrame(), warnings + [msg])
        write_prime_findings(output_dir, pd.DataFrame(), pd.DataFrame(), warnings + [msg])
        print(msg)
        return 1

    if "contract_award_unique_key" not in primes.columns:
        print("Prime transaction files are missing required contract_award_unique_key column.")
        return 1

    primes, removed_non_dhs = filter_dhs(primes, dhs_only=dhs_only)
    if dhs_only:
        warnings.append(f"DHS-only filter removed {removed_non_dhs:,} non-DHS prime transaction rows.")
    if primes.empty:
        msg = "No DHS prime transaction rows remained after the DHS-only filter."
        write_csv(pd.DataFrame(), output_dir / "prime_awards_scored.csv")
        write_csv(pd.DataFrame(), output_dir / "prime_entities_scored.csv")
        write_csv(pd.DataFrame(), output_dir / "prime_candidates_for_public_corroboration.csv")
        write_schema_profile(output_dir, pd.DataFrame(), labels, pd.DataFrame(), warnings + [msg])
        write_prime_findings(output_dir, pd.DataFrame(), pd.DataFrame(), warnings + [msg])
        print(msg)
        return 0

    award_agg = aggregate_by_award(primes)
    awards_scored = add_typology_scoring(score_awards(award_agg), min_award_amount=min_award_amount)
    awards_scored, amount_warnings = reconcile_dataframe(awards_scored)
    entities_scored = aggregate_entities(awards_scored)
    entities_scored = add_typology_scoring(entities_scored, min_award_amount=min_award_amount)
    entities_scored, entity_amount_warnings = reconcile_dataframe(entities_scored)
    amount_warnings = pd.concat([amount_warnings, entity_amount_warnings], ignore_index=True, sort=False)
    candidates = select_candidates(awards_scored, entities_scored, top_n=top_n)

    # Drop internal helper columns before writing
    drop_cols = [c for c in ["_norm_uei", "_norm_name"] if c in awards_scored.columns]
    awards_out = awards_scored.drop(columns=drop_cols, errors="ignore")

    write_schema_profile(output_dir, primes, labels, award_agg, warnings)
    write_csv(awards_out, output_dir / "prime_awards_scored.csv")
    write_csv(entities_scored, output_dir / "prime_entities_scored.csv")
    write_csv(candidates, output_dir / "prime_candidates_for_public_corroboration.csv")
    write_csv(amount_warnings, output_dir / "amount_reconciliation_warnings.csv")
    write_prime_findings(output_dir, awards_scored, entities_scored, warnings)

    print(f"Prime transaction rows loaded: {len(primes):,}")
    print(f"Unique awards aggregated: {len(awards_scored):,}")
    print(f"Unique entities scored: {len(entities_scored):,}")
    print(f"Candidates for public corroboration: {len(candidates):,}")
    print(f"Wrote {output_dir / 'schema_profile_prime.md'}")
    print(f"Wrote {output_dir / 'prime_awards_scored.csv'}")
    print(f"Wrote {output_dir / 'prime_entities_scored.csv'}")
    print(f"Wrote {output_dir / 'prime_candidates_for_public_corroboration.csv'}")
    print(f"Wrote {output_dir / 'amount_reconciliation_warnings.csv'}")
    print(f"Wrote {output_dir / 'prime_findings.md'}")
    return 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run public-source prime award anomaly triage.")
    parser.add_argument(
        "--raw-dir",
        type=Path,
        default=Path("data/raw"),
        help="Directory containing raw CSV and ZIP files.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("outputs"),
        help="Directory for generated outputs.",
    )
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
