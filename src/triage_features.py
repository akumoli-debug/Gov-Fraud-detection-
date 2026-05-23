"""Shared DHS public-source anomaly triage feature helpers.

These helpers produce review signals only. They do not classify conduct as
wrongdoing and they intentionally keep public-source and official-source gates
separate from local contract-data anomalies.
"""

from __future__ import annotations

import json
import math
import re
from datetime import timedelta
from typing import Any, Iterable

import pandas as pd

from src.config import RELATIONSHIP_AMOUNT_FIELD


DHS_COMPONENT_TERMS = (
    "DEPARTMENT OF HOMELAND SECURITY",
    "HOMELAND SECURITY",
    "DHS",
    "FEDERAL EMERGENCY MANAGEMENT AGENCY",
    "FEMA",
    "IMMIGRATION AND CUSTOMS ENFORCEMENT",
    "ICE",
    "CUSTOMS AND BORDER PROTECTION",
    "CBP",
    "TRANSPORTATION SECURITY ADMINISTRATION",
    "TSA",
    "CITIZENSHIP AND IMMIGRATION SERVICES",
    "USCIS",
    "CYBERSECURITY AND INFRASTRUCTURE SECURITY AGENCY",
    "CISA",
    "SECRET SERVICE",
    "USSS",
    "COAST GUARD",
    "USCG",
    "DHS HEADQUARTERS",
    "OFFICE OF THE SECRETARY",
    "FEDERAL LAW ENFORCEMENT TRAINING CENTER",
    "FLETC",
    "COUNTERING WEAPONS OF MASS DESTRUCTION",
    "CWMD",
)

DHS_CONTEXT_TERMS = {
    "immigration enforcement": ("IMMIGRATION", "DETENTION", "REMOVAL", "BORDER"),
    "detention": ("DETENTION", "DETENTION CENTER", "CUSTODY"),
    "aviation": ("AVIATION", "AIRPORT", "SCREENING", "PASSENGER"),
    "advertising_media": ("ADVERTISING", "MEDIA", "PUBLIC RELATIONS", "OUTREACH"),
    "surveillance_biometrics": ("SURVEILLANCE", "BIOMETRIC", "FACIAL", "FINGERPRINT"),
    "emergency_procurement": ("EMERGENCY", "DISASTER", "HURRICANE", "FLOOD", "WILDFIRE"),
    "professional_services": ("PROFESSIONAL", "CONSULTING", "MANAGEMENT", "SUPPORT SERVICES"),
}

AMOUNT_COLUMNS = (
    "obligated_amount",
    "total_obligated_amount",
    "best_award_amount",
    "total_dollars_obligated",
    "current_total_value_of_award",
    "potential_total_value_of_award",
    "base_and_all_options_value",
    "base_and_exercised_options_value",
    "federal_action_obligation",
    "total_federal_action_obligation",
    "subaward_amount",
    "award_amount",
    "total_dollars",
    "_subaward_amount",
    "best_available_value",
    "best_available_prime_value",
    "prime_award_amount",
    "prime_current_total_value_of_award",
    "prime_total_dollars_obligated",
    "prime_federal_action_obligation_sum",
    "detail_subaward_amount",
    "detail_prime_award_amount",
    "detail_prime_current_total_value_of_award",
    "detail_prime_total_dollars_obligated",
)

THRESHOLDS = (100_000, 250_000, 1_000_000, 5_000_000)
LEGAL_STRUCTURE_TERMS = (
    "8A",
    "8 A",
    "8(A)",
    "TRIBAL",
    "TRIBALLY",
    "ANC",
    "ALASKA NATIVE",
    "NATIVE HAWAIIAN",
    "NHO",
    "SDVOSB",
    "WOSB",
    "EDWOSB",
    "HUBZONE",
    "MENTOR",
    "PROTEGE",
    "PROTÉGÉ",
    "JOINT VENTURE",
    "JV",
    "SMALL BUSINESS",
)

COMPETITION_TERMS = {
    "sole_source_or_no_bid": (
        "SOLE SOURCE",
        "ONLY ONE SOURCE",
        "ONE SOURCE",
        "NO BID",
        "NO-BID",
        "NOT COMPETED",
        "NOT AVAILABLE FOR COMPETITION",
        "NONCOMPETITIVE",
        "8A SOLE SOURCE",
    ),
    "urgent_or_unusual": (
        "URGENCY",
        "UNUSUAL AND COMPELLING",
        "COMPELLING URGENCY",
        "EMERGENCY",
    ),
    "follow_on": (
        "FOLLOW ON",
        "FOLLOW-ON",
    ),
    "limited_competition": (
        "LIMITED COMPETITION",
        "AUTHORIZED BY STATUTE",
        "INTERNATIONAL AGREEMENT",
        "NATIONAL SECURITY",
    ),
}

OFFICIAL_TIER1_SOURCES = {
    "DOJ",
    "DHS OIG",
    "OIG",
    "COURTLISTENER",
    "GAO",
    "SAM EXCLUSIONS",
    "SAM.GOV EXCLUSIONS",
    "SAM",
}


def normalize_text(value: Any) -> str:
    if value is None:
        return ""
    try:
        if pd.isna(value):
            return ""
    except (TypeError, ValueError):
        pass
    text = str(value).upper()
    text = re.sub(r"[^A-Z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def parse_money(value: Any) -> float | None:
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    text = str(value).strip()
    if not text or text.lower() in {"nan", "none", "<na>"}:
        return None
    text = text.replace("$", "").replace(",", "")
    try:
        number = float(text)
    except ValueError:
        return None
    if math.isnan(number):
        return None
    return number


def truthy(value: Any) -> bool:
    if value is None:
        return False
    try:
        if pd.isna(value):
            return False
    except (TypeError, ValueError):
        pass
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "y"}
    return bool(value)


def first_nonempty(row: pd.Series, candidates: Iterable[str]) -> str:
    for col in candidates:
        if col in row.index:
            value = row.get(col)
            if value is not None and not pd.isna(value) and str(value).strip():
                return str(value).strip()
    return ""


def best_award_amount(row: pd.Series, candidates: Iterable[str] = AMOUNT_COLUMNS) -> float | None:
    """Return the correctly scoped amount for ranking.

    Relationship/subaward candidates must use the exact relationship amount by
    default. Prime totals and entity aggregates are shown separately elsewhere
    and must not inflate relationship-level thresholds.
    """
    candidate_type = normalize_text(row.get("candidate_type"))
    if candidate_type in {"RELATIONSHIP", "SUBAWARD_RELATIONSHIP"} or (
        row.get("prime_award_unique_key") is not None and row.get("subawardee_name") is not None
    ):
        for col in [RELATIONSHIP_AMOUNT_FIELD, "_subaward_amount", "raw_subaward_amount", "subaward_amount_counted_for_cumulative"]:
            if col in row.index:
                value = parse_money(row.get(col))
                if value is not None:
                    return value
        return None
    if "amount_at_issue" in row.index:
        value = parse_money(row.get("amount_at_issue"))
        if value is not None:
            return value
    values = [parse_money(row.get(col)) for col in candidates if col in row.index]
    values = [value for value in values if value is not None]
    if not values:
        return None
    return max(values)


def add_amount_features(df: pd.DataFrame, min_award_amount: float = 1_000_000) -> pd.DataFrame:
    result = df.copy()
    if result.empty:
        for col in ["best_award_amount", "amount_unknown", "amount_meets_min_award", "high_value_score"]:
            result[col] = []
        return result
    result["best_award_amount"] = result.apply(best_award_amount, axis=1)
    amount = pd.to_numeric(result["best_award_amount"], errors="coerce")
    result["amount_unknown"] = amount.isna()
    result["amount_meets_min_award"] = amount.ge(min_award_amount).fillna(False)
    result["high_value_score"] = 0
    result.loc[amount.ge(1_000_000).fillna(False), "high_value_score"] = 10
    result.loc[amount.ge(10_000_000).fillna(False), "high_value_score"] = 15
    result.loc[amount.ge(100_000_000).fillna(False), "high_value_score"] = 20
    return result


def agency_context_text(row: pd.Series) -> str:
    agency_cols = [
        "awarding_agency_name",
        "awarding_agency_name_first_non_empty",
        "funding_agency_name",
        "funding_agency_name_first_non_empty",
        "department_name",
        "awarding_sub_agency_name",
        "awarding_sub_agency_name_first_non_empty",
        "funding_sub_agency_name",
        "funding_sub_agency_name_first_non_empty",
        "awarding_office_name",
        "awarding_office_name_first_non_empty",
        "prime_award_awarding_agency_name",
        "prime_award_awarding_sub_agency_name",
        "prime_award_awarding_office_name",
        "prime_award_funding_agency_name",
        "prime_award_funding_sub_agency_name",
        "detail_prime_award_awarding_agency_name",
        "detail_prime_award_awarding_sub_agency_name",
        "agency_name",
        "subagency_name",
        "agencies",
    ]
    return " ".join(normalize_text(row.get(col)) for col in agency_cols if col in row.index)


def is_dhs_row(row: pd.Series) -> bool:
    text = agency_context_text(row)
    return any(term in text for term in DHS_COMPONENT_TERMS)


def add_dhs_features(df: pd.DataFrame) -> pd.DataFrame:
    result = df.copy()
    if result.empty:
        result["dhs_contract"] = []
        result["dhs_component"] = []
        return result
    result["dhs_contract"] = result.apply(is_dhs_row, axis=1)
    result["dhs_component"] = result.apply(dhs_component, axis=1)
    return result


def dhs_component(row: pd.Series) -> str:
    text = agency_context_text(row)
    for term in DHS_COMPONENT_TERMS:
        if term in text:
            return term.title()
    return ""


def filter_dhs(df: pd.DataFrame, dhs_only: bool = True) -> tuple[pd.DataFrame, int]:
    if not dhs_only or df.empty:
        return add_dhs_features(df), 0
    featured = add_dhs_features(df)
    kept = featured[featured["dhs_contract"].astype(bool)].copy()
    return kept, len(featured) - len(kept)


def nearest_threshold_below(value: Any, thresholds: Iterable[float] = THRESHOLDS) -> tuple[bool, float | None, float | None]:
    amount = parse_money(value)
    if amount is None or amount <= 0:
        return False, None, None
    best_threshold: float | None = None
    best_distance: float | None = None
    for threshold in thresholds:
        if amount <= threshold:
            distance = (threshold - amount) / threshold
            if 0 <= distance <= 0.02 and (best_distance is None or distance < best_distance):
                best_threshold = float(threshold)
                best_distance = distance
    return best_threshold is not None, best_threshold, best_distance


def add_threshold_features(
    df: pd.DataFrame,
    vendor_cols: Iterable[str] = ("recipient_uei", "recipient_uei_first_non_empty", "entity_uei", "prime_awardee_uei", "subawardee_uei"),
    agency_cols: Iterable[str] = ("awarding_sub_agency_name_first_non_empty", "awarding_agency_name_first_non_empty", "prime_award_awarding_sub_agency_name", "dhs_component"),
    naics_cols: Iterable[str] = ("naics_code_first_non_empty", "naics_code", "prime_award_naics_code"),
    psc_cols: Iterable[str] = ("product_or_service_code_first_non_empty", "product_or_service_code"),
    date_cols: Iterable[str] = ("action_date", "first_action_date", "subaward_action_date", "prime_first_action_date"),
) -> pd.DataFrame:
    result = add_amount_features(df) if "best_award_amount" not in df.columns else df.copy()
    if result.empty:
        for col in ["near_threshold_flag", "nearest_threshold", "threshold_distance_pct", "same_vendor_near_threshold_count", "possible_split_pattern"]:
            result[col] = []
        return result
    threshold_info = result["best_award_amount"].map(nearest_threshold_below)
    result["near_threshold_flag"] = threshold_info.map(lambda item: item[0])
    result["nearest_threshold"] = threshold_info.map(lambda item: item[1] if item[1] is not None else "")
    result["nearest_threshold"] = result["nearest_threshold"].astype(str)
    result["threshold_distance_pct"] = threshold_info.map(lambda item: round(item[2] * 100, 4) if item[2] is not None else "")
    result["_threshold_vendor_key"] = result.apply(lambda row: normalize_text(first_nonempty(row, vendor_cols)), axis=1)
    result["_threshold_agency_key"] = result.apply(lambda row: normalize_text(first_nonempty(row, agency_cols)), axis=1)
    result["_threshold_naics_key"] = result.apply(lambda row: normalize_text(first_nonempty(row, naics_cols)), axis=1)
    result["_threshold_psc_key"] = result.apply(lambda row: normalize_text(first_nonempty(row, psc_cols)), axis=1)
    result["_threshold_date"] = result.apply(lambda row: first_nonempty(row, date_cols), axis=1)
    result["_threshold_month"] = pd.to_datetime(result["_threshold_date"], errors="coerce").dt.to_period("M").astype(str)
    result.loc[result["_threshold_month"].eq("NaT"), "_threshold_month"] = ""

    keys = [
        "_threshold_vendor_key",
        "_threshold_agency_key",
        "_threshold_naics_key",
        "_threshold_psc_key",
        "_threshold_month",
        "nearest_threshold",
    ]
    near = result[result["near_threshold_flag"].astype(bool)].copy()
    if near.empty:
        result["same_vendor_near_threshold_count"] = 0
    else:
        counts = near.groupby(keys, dropna=False).size().rename("_near_threshold_count").reset_index()
        result = result.merge(counts, on=keys, how="left")
        result["same_vendor_near_threshold_count"] = pd.to_numeric(result["_near_threshold_count"], errors="coerce").fillna(0).astype(int)
        result = result.drop(columns=["_near_threshold_count"], errors="ignore")
    result["possible_split_pattern"] = result["near_threshold_flag"].astype(bool) & result["same_vendor_near_threshold_count"].ge(2)
    return result.drop(columns=[col for col in result.columns if col.startswith("_threshold_")], errors="ignore")


def competition_signal_text(row: pd.Series) -> str:
    cols = [
        "extent_competed",
        "extent_competed_first_non_empty",
        "extent_competed_description",
        "extent_competed_description_first_non_empty",
        "solicitation_procedures",
        "type_of_set_aside",
        "type_of_set_aside_first_non_empty",
        "type_of_set_aside_description",
        "type_of_set_aside_description_first_non_empty",
        "other_than_full_and_open_competition",
        "fair_opportunity_limited_sources",
    ]
    return " ".join(normalize_text(row.get(col)) for col in cols if col in row.index)


def legal_structure_text(row: pd.Series) -> str:
    cols = [
        "type_of_set_aside",
        "type_of_set_aside_first_non_empty",
        "type_of_set_aside_description",
        "type_of_set_aside_description_first_non_empty",
        "business_types",
        "business_types_description",
        "subawardee_business_types",
        "subawardee_business_types_description",
        "recipient_business_types",
        "contracting_officers_determination_of_business_size",
    ]
    return " ".join(normalize_text(row.get(col)) for col in cols if col in row.index)


def has_legal_structure_explanation(row: pd.Series) -> bool:
    text = legal_structure_text(row)
    return any(term in text for term in LEGAL_STRUCTURE_TERMS)


def add_competition_features(df: pd.DataFrame) -> pd.DataFrame:
    result = df.copy()
    if result.empty:
        return result
    text = result.apply(competition_signal_text, axis=1)
    result["sole_source_or_no_bid_flag"] = text.map(lambda value: any(term in value for term in COMPETITION_TERMS["sole_source_or_no_bid"]))
    result["urgent_or_unusual_competition_flag"] = text.map(lambda value: any(term in value for term in COMPETITION_TERMS["urgent_or_unusual"]))
    result["follow_on_competition_flag"] = text.map(lambda value: any(term in value for term in COMPETITION_TERMS["follow_on"]))
    result["limited_competition_flag"] = text.map(lambda value: any(term in value for term in COMPETITION_TERMS["limited_competition"]))
    result["legal_structure_innocent_explanation_flag"] = result.apply(has_legal_structure_explanation, axis=1)
    return result


def high_risk_dhs_contexts(row: pd.Series) -> list[str]:
    cols = [
        "naics_description",
        "naics_description_first_non_empty",
        "product_or_service_code_description",
        "product_or_service_code_description_first_non_empty",
        "transaction_description",
        "base_transaction_description",
        "prime_award_base_transaction_description",
        "subaward_description",
        "description",
    ]
    text = " ".join(normalize_text(row.get(col)) for col in cols if col in row.index)
    contexts = []
    for label, terms in DHS_CONTEXT_TERMS.items():
        if any(term in text for term in terms):
            contexts.append(label)
    return contexts


def public_conflict_signal_present(row: pd.Series) -> bool:
    cols = [
        "conflict_signal_public_source",
        "political_or_conflict_of_interest_source",
        "watchdog_conflict_source",
        "official_ethics_source",
        "public_records_confirm",
    ]
    text = " ".join(normalize_text(row.get(col)) for col in cols if col in row.index)
    if not text:
        return False
    required = ("LOBBY", "REVOLV", "CAMPAIGN", "FAVORITISM", "ETHICS", "CONFLICT")
    return any(term in text for term in required)


def official_enforcement_history_found(evidence: Iterable[dict[str, Any]]) -> bool:
    for item in evidence:
        source = normalize_text(item.get("source_name") or item.get("source"))
        if not item.get("matched"):
            continue
        if not any(official in source for official in OFFICIAL_TIER1_SOURCES):
            continue
        text = normalize_text(" ".join(str(item.get(col, "")) for col in ["evidence_type", "title", "snippet", "notes", "note", "status"]))
        if any(term in text for term in ["ENFORCEMENT", "SETTLEMENT", "INDICTMENT", "CONVICTION", "CIVIL COMPLAINT", "EXCLUSION", "DEBAR", "SUSTAINED PROTEST", "JUDGMENT", "FALSE CLAIMS"]):
            return True
    return False


def feature_record(
    feature_name: str,
    score_delta: int,
    evidence_basis: str,
    source_type: str = "local_data",
    confidence: str = "medium",
    caveat: str = "",
) -> dict[str, Any]:
    return {
        "feature_name": feature_name,
        "score_delta": score_delta,
        "evidence_basis": evidence_basis,
        "source_type": source_type,
        "confidence": confidence,
        "caveat": caveat or "Review signal only; test innocent explanations before any escalation.",
    }


def scoring_features_for_row(row: pd.Series) -> list[dict[str, Any]]:
    features: list[dict[str, Any]] = []
    amount = parse_money(row.get("best_award_amount"))
    raw_subaward_amount = parse_money(row.get("raw_subaward_amount"))
    if raw_subaward_amount is None:
        raw_subaward_amount = parse_money(row.get("_subaward_amount"))
    if raw_subaward_amount is None:
        raw_subaward_amount = parse_money(row.get("subaward_amount"))
    zero_dollar_subaward = truthy(row.get("zero_dollar_subaward_record")) or (raw_subaward_amount is None and any(col in row.index for col in ["subaward_amount", "_subaward_amount", "raw_subaward_amount"])) or (raw_subaward_amount is not None and raw_subaward_amount <= 0)
    same_uei_zero_artifact = truthy(row.get("same_uei_zero_dollar_data_quality_artifact")) or truthy(row.get("zero_dollar_same_uei_artifact"))
    if amount is None:
        features.append(feature_record("amount_unknown", -5, "No reliable award amount was available.", confidence="low", caveat="Missing amount lowers confidence and should not exclude the candidate."))
    elif amount >= 100_000_000:
        features.append(feature_record("award_value_over_100m", 20, f"Best available amount is ${amount:,.2f}.", confidence="high"))
    elif amount >= 10_000_000:
        features.append(feature_record("award_value_over_10m", 15, f"Best available amount is ${amount:,.2f}.", confidence="high"))
    elif amount >= 1_000_000:
        features.append(feature_record("award_value_over_1m", 10, f"Best available amount is ${amount:,.2f}.", confidence="high"))

    if truthy(row.get("sole_source_or_no_bid_flag")) or truthy(row.get("flag_sole_source")) or truthy(row.get("flag_not_competed")):
        features.append(feature_record("sole_source_or_no_bid", 15, "Competition fields indicate sole-source, no-bid, not-competed, or equivalent language.", caveat="Sole-source and 8(a) sole-source awards can be lawful when justified in the contract file."))
    if truthy(row.get("flag_one_offer")):
        features.append(feature_record("one_bid_or_limited_competition", 10, "Only one offer was recorded.", caveat="One-offer procurements can occur for specialized needs or limited markets."))
    if truthy(row.get("limited_competition_flag")) or truthy(row.get("flag_limited_competition")):
        features.append(feature_record("limited_competition_or_urgency", 10, "Competition text indicates limited competition, urgency, statute, or similar basis.", caveat="Urgent DHS needs or statutory authorities may justify limited competition."))
    if truthy(row.get("near_threshold_flag")):
        threshold = row.get("nearest_threshold", "")
        distance = row.get("threshold_distance_pct", "")
        features.append(feature_record("contract_value_just_below_threshold", 20, f"Award value is below threshold {threshold} by {distance}%.", caveat="Threshold clustering is an oversight-review signal only, not proof of splitting."))
    if truthy(row.get("possible_split_pattern")):
        features.append(feature_record("repeated_near_threshold_pattern", 15, f"Same vendor/context has {row.get('same_vendor_near_threshold_count', '')} near-threshold awards.", caveat="Repeated awards may reflect separate legitimate requirements or ordering patterns."))
    if zero_dollar_subaward:
        features.append(feature_record("zero_dollar_subaward_record", 0, "Raw subaward amount is missing, null, or zero; ratio and pass-through review flags are suppressed.", confidence="high", caveat="Zero-dollar subaward rows are data-quality signals only and require source validation."))
    if same_uei_zero_artifact:
        features.append(feature_record("same_uei_zero_dollar_data_quality_artifact", 0, "The same UEI appears for prime and subawardee on a zero-dollar subaward record.", confidence="high", caveat="Do not treat this as evidence of subcontracting, pass-through structure, or a high subaward ratio."))
    ratio = parse_money(row.get("subaward_to_prime_ratio_deduped"))
    if ratio is None:
        ratio = parse_money(row.get("subaward_to_prime_ratio")) or parse_money(row.get("pass_through_ratio"))
    if not zero_dollar_subaward and (truthy(row.get("pass_through_review_flag")) or truthy(row.get("high_pass_through_ratio")) or (ratio is not None and ratio >= 0.50)):
        basis = f"Subaward-to-prime ratio is {ratio:.2%}." if ratio is not None else "Subaward share exceeds configured review threshold."
        features.append(feature_record("subaward_ratio_over_50_percent", 15, basis, caveat="Prime/sub workshare can be legitimate under teaming, JV, mentor-protege, or specialized subcontractor models."))
        if ratio is not None and ratio >= 0.80:
            features.append(feature_record("subaward_ratio_over_80_percent", 8, basis, caveat="High ratios require denominator and numerator validation before use."))
        if ratio is not None and ratio >= 0.95:
            features.append(feature_record("subaward_ratio_over_95_percent", 5, basis, caveat="High ratios require denominator and numerator validation before use."))
        if ratio is not None and ratio >= 1.00:
            features.append(feature_record("subaward_ratio_over_100_percent", 5, basis, caveat="Ratios over 100% often reflect source-data or award-lifecycle issues and require validation."))
    if not zero_dollar_subaward and truthy(row.get("cumulative_subawards_exceed_prime_value")):
        features.append(feature_record("cumulative_subawards_exceed_loaded_prime_value", 8, "Deduped cumulative subaward amount exceeds the loaded prime value.", confidence="medium", caveat="Loaded prime value may be incomplete or reflect timing differences."))
    if not zero_dollar_subaward and truthy(row.get("pass_through_review_flag")):
        features.append(feature_record("pass_through_review", 0, "Subaward ratio raises a workshare review question.", caveat="This is a contract-file review question only."))
    repeated_partner = parse_money(row.get("repeated_partner_count"))
    if repeated_partner is not None and repeated_partner >= 2:
        features.append(feature_record("repeated_subawards_to_same_partner", 10, f"Repeated partner count is {int(repeated_partner)}.", caveat="Repeat partners may be normal for incumbent, specialist, or IDV task-order work."))
    if truthy(row.get("prime_thin_history_subcontracts_core_work")):
        features.append(feature_record("capability_or_past_performance_gap", 12, "Loaded data suggests thin prime history plus apparent core-work subcontracting.", caveat="New JVs, SPVs, mentor-protege vehicles, and affiliate structures can be legitimate."))
    if truthy(row.get("flag_many_modifications")):
        features.append(feature_record("pricing_review_signal", 8, "Loaded award has multiple modifications or value growth signal.", caveat="This is a pricing review signal, not an inflated-invoice signal. Modifications can reflect normal scope changes."))
    if public_conflict_signal_present(row):
        features.append(feature_record("political_or_conflict_of_interest_public_signal", 15, "A public-source field explicitly references lobbying, revolving-door, favoritism, ethics, or COI context.", source_type="public_source", confidence="medium", caveat="Conflict signal requires source validation tied to this vendor, award, person, or procurement."))
    contexts = high_risk_dhs_contexts(row)
    if contexts:
        features.append(feature_record("high_risk_dhs_context", 8, "DHS operating context terms: " + ", ".join(contexts), confidence="medium", caveat="DHS context increases review priority only and does not imply wrongdoing."))
    if truthy(row.get("data_quality_warning")) or truthy(row.get("flag_missing_recipient")) or truthy(row.get("flag_missing_agency")):
        features.append(feature_record("transparency_or_data_quality", 5, "Loaded data has missing, unmatched, or inconsistent fields.", confidence="low", caveat="Data-quality issues can create false positives and must be resolved first."))
    if truthy(row.get("legal_structure_innocent_explanation_flag")) or has_legal_structure_explanation(row):
        features.append(feature_record("innocent_explanation_present", -10, "Set-aside, 8(a), tribal, ANC, NHO, WOSB, SDVOSB, HUBZone, JV, or mentor-protege context appears in loaded fields.", confidence="medium", caveat="Legal preference-program or workshare structures should reduce suspicion language and guide review questions."))
    return features


def add_typology_scoring(df: pd.DataFrame, min_award_amount: float = 1_000_000) -> pd.DataFrame:
    result = add_amount_features(df, min_award_amount=min_award_amount)
    result = add_dhs_features(result)
    result = add_competition_features(result)
    result = add_threshold_features(result)
    if result.empty:
        result["scoring_features_json"] = []
        result["scoring_feature_names"] = []
        result["typology_score"] = []
        result["innocent_explanation_discount"] = []
        result["priority_score"] = []
        return result

    features = result.apply(scoring_features_for_row, axis=1)
    result["scoring_features_json"] = features.map(lambda items: json.dumps(items, sort_keys=True))
    result["scoring_feature_names"] = features.map(lambda items: "; ".join(item["feature_name"] for item in items))
    result["typology_score"] = features.map(lambda items: sum(max(0, int(item["score_delta"])) for item in items))
    result["innocent_explanation_discount"] = features.map(lambda items: abs(sum(min(0, int(item["score_delta"])) for item in items)))
    base = pd.to_numeric(result.get("review_score", result.get("anomaly_score", pd.Series(0, index=result.index))), errors="coerce").fillna(0)
    public_score = pd.to_numeric(result.get("public_corroboration_score", pd.Series(0, index=result.index)), errors="coerce").fillna(0)
    operating_reality_score = pd.to_numeric(result.get("operating_reality_score", pd.Series(0, index=result.index)), errors="coerce").fillna(0).clip(lower=-25, upper=25)
    evidence_quality = pd.to_numeric(result.get("evidence_quality_score", pd.Series(0, index=result.index)), errors="coerce").fillna(0)
    high_value = pd.to_numeric(result.get("high_value_score", pd.Series(0, index=result.index)), errors="coerce").fillna(0)
    dhs_context = result["scoring_feature_names"].astype(str).str.contains("high_risk_dhs_context", regex=False).astype(int) * 8
    discount = pd.to_numeric(result["innocent_explanation_discount"], errors="coerce").fillna(0)
    hard_anomaly_text = result["scoring_feature_names"].astype(str) + "; " + result.get("flags_fired", pd.Series("", index=result.index)).astype(str)
    hard_anomaly = hard_anomaly_text.str.contains(
        "subaward_ratio_over_50_percent|cumulative_subawards_exceed_loaded_prime_value|same_prime_and_sub_normalized_address|sole_source_or_no_bid|limited_competition|pricing_review_signal|set_aside",
        case=False,
        regex=True,
    )
    operating_priority_effect = operating_reality_score.where((operating_reality_score <= 0) | hard_anomaly, 0)
    result["operating_reality_priority_effect"] = operating_priority_effect
    result["priority_score"] = (base + result["typology_score"] + public_score + evidence_quality + high_value + dhs_context + operating_priority_effect - discount).clip(lower=0)
    return result


def tier_rank(value: Any) -> int:
    text = normalize_text(value)
    if "TIER 1" in text:
        return 0
    if "TIER 2" in text:
        return 1
    return 2


def top_review_candidates(df: pd.DataFrame, top_n: int = 10) -> pd.DataFrame:
    if df.empty:
        return df.copy()
    result = df.copy()
    if "priority_score" not in result.columns:
        result = add_typology_scoring(result)
    result["_tier_rank"] = result.get("tier_after_suggested", result.get("current_tier", "")).map(tier_rank)
    result["_sort_amount"] = pd.to_numeric(result.get("best_award_amount", pd.Series(0, index=result.index)), errors="coerce").fillna(-1)
    result["_evidence_quality"] = pd.to_numeric(result.get("evidence_quality_score", result.get("tier2_eligible_evidence_count", pd.Series(0, index=result.index))), errors="coerce").fillna(0)
    result["_recency"] = pd.to_datetime(
        result.apply(lambda row: first_nonempty(row, ["award_date", "action_date", "first_action_date", "subaward_action_date", "prime_first_action_date"]), axis=1),
        errors="coerce",
    )
    result = result.sort_values(
        ["_tier_rank", "priority_score", "_sort_amount", "_evidence_quality", "_recency"],
        ascending=[True, False, False, False, False],
        kind="mergesort",
    )
    return result.head(max(top_n, 0)).drop(columns=["_tier_rank", "_sort_amount", "_evidence_quality", "_recency"], errors="ignore")
