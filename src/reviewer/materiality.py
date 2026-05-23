"""Conservative amount-at-issue extraction for reviewer prioritization."""

from __future__ import annotations

import re
from typing import Any

from src.amount_reconciliation import is_relationship_candidate, reconcile_row

from .models import ReviewCandidate

DEFAULT_MATERIALITY_THRESHOLD = 1_000_000.0

SUBAWARD_AMOUNT_COLUMNS = [
    "cumulative_subaward_amount",
    "cumulative_subawards",
    "cumulative_subawards_for_loaded_prime",
    "total_subaward_amount",
    "subaward_amount",
    "_subaward_amount",
    "subaward_amount_counted_for_cumulative",
]

PRIME_VALUE_COLUMNS = [
    "loaded_prime_value",
    "best_available_prime_value",
    "prime_award_amount",
    "prime_current_total_value_of_award",
    "current_total_value_of_award",
    "potential_total_value_of_award",
]

ANOMALY_AMOUNT_COLUMNS = [
    "anomaly_amount",
    "delta_amount",
    "amount_gap",
    "value_gap",
]

AWARD_AMOUNT_COLUMNS = [
    "best_award_amount",
    "best_available_value",
    "award_amount",
    "obligated_amount",
    "federal_action_obligation",
    "base_and_exercised_options_value",
    "base_and_all_options_value",
    "total_obligation",
    "total_obligated_amount",
    "total_dollars_obligated",
    "total_dollars",
    "current_total_value_of_award",
    "potential_total_value_of_award",
    "prime_award_amount",
    "prime_current_total_value_of_award",
    "prime_total_dollars_obligated",
    "prime_federal_action_obligation_sum",
]

ALL_AMOUNT_COLUMNS = (
    SUBAWARD_AMOUNT_COLUMNS
    + PRIME_VALUE_COLUMNS
    + ANOMALY_AMOUNT_COLUMNS
    + AWARD_AMOUNT_COLUMNS
)


def parse_amount(value: Any) -> float | None:
    """Parse a currency-like value into a positive float, if reliable."""
    if value is None:
        return None
    text = str(value).strip()
    if not text or text.lower() in {"nan", "none", "null", "n/a", "false", "true"}:
        return None
    negative = text.startswith("(") and text.endswith(")")
    text = text.strip("()")
    text = re.sub(r"[$,\s]", "", text)
    try:
        amount = float(text)
    except ValueError:
        return None
    if negative:
        amount = -amount
    if amount <= 0:
        return None
    return amount


def _source_rows(
    rc: ReviewCandidate,
    supplemental_rows: dict[str, dict[str, Any]] | None,
) -> list[tuple[str, dict[str, Any]]]:
    rows = [("enriched", rc.raw or {})]
    for label in ("master", "worklist"):
        row = (supplemental_rows or {}).get(label, {})
        if row:
            rows.append((label, row))
    return rows


def _candidate_values(rows: list[tuple[str, dict[str, Any]]], columns: list[str]) -> list[tuple[float, str]]:
    values: list[tuple[float, str]] = []
    for label, row in rows:
        lower_map = {str(k).lower(): k for k in row}
        for col in columns:
            actual = lower_map.get(col.lower())
            if actual is None:
                continue
            amount = parse_amount(row.get(actual))
            if amount is not None:
                values.append((amount, f"{label}.{actual}"))
    return values


def _positive_gap(rows: list[tuple[str, dict[str, Any]]]) -> tuple[float, str] | None:
    cumulative_cols = [
        "cumulative_subaward_amount",
        "cumulative_subawards",
        "cumulative_subawards_for_loaded_prime",
        "total_subaward_amount",
    ]
    prime_cols = [
        "loaded_prime_value",
        "best_available_prime_value",
        "prime_award_amount",
        "prime_current_total_value_of_award",
        "current_total_value_of_award",
    ]
    for label, row in rows:
        lower_map = {str(k).lower(): k for k in row}
        for sub_col in cumulative_cols:
            actual_sub = lower_map.get(sub_col.lower())
            sub_amount = parse_amount(row.get(actual_sub)) if actual_sub else None
            if sub_amount is None:
                continue
            for prime_col in prime_cols:
                actual_prime = lower_map.get(prime_col.lower())
                prime_amount = parse_amount(row.get(actual_prime)) if actual_prime else None
                if prime_amount is None:
                    continue
                gap = sub_amount - prime_amount
                if gap > 0:
                    return (gap, f"{label}.{actual_sub} - {label}.{actual_prime}")
    return None


def _evidence_values(records: list[dict[str, Any]]) -> list[tuple[float, str]]:
    values: list[tuple[float, str]] = []
    for idx, record in enumerate(records, start=1):
        lower_map = {str(k).lower(): k for k in record}
        for col in ALL_AMOUNT_COLUMNS:
            actual = lower_map.get(col.lower())
            if actual is None:
                continue
            amount = parse_amount(record.get(actual))
            if amount is not None:
                values.append((amount, f"evidence[{idx}].{actual}"))
        if values:
            continue
        text = " ".join(str(record.get(k) or "") for k in ("note", "notes", "snippet"))
        match = re.search(r"\b(?:award amount|amount|obligation)\s*:\s*\$?([0-9][0-9,]*(?:\.[0-9]+)?)", text, re.IGNORECASE)
        if match:
            amount = parse_amount(match.group(1))
            if amount is not None:
                values.append((amount, f"evidence[{idx}].snippet_award_amount"))
    return values


def apply_materiality(
    rc: ReviewCandidate,
    threshold: float = DEFAULT_MATERIALITY_THRESHOLD,
    supplemental_rows: dict[str, dict[str, Any]] | None = None,
) -> ReviewCandidate:
    """Populate materiality fields on a candidate without filtering it."""
    rows = _source_rows(rc, supplemental_rows)
    threshold = float(threshold or DEFAULT_MATERIALITY_THRESHOLD)
    rc.materiality_threshold = threshold

    combined: dict[str, Any] = {}
    for _label, row in rows:
        for key, value in row.items():
            text = str(value or "").strip()
            if text and text.lower() not in {"nan", "none", "null"}:
                combined[key] = value
            elif key not in combined:
                combined[key] = value
    combined["candidate_id"] = rc.candidate_id
    combined["candidate_type"] = rc.candidate_type or combined.get("candidate_type", "")
    reconciled, _warning = reconcile_row(combined)

    if reconciled.get("amount_at_issue") is not None and (
        is_relationship_candidate(reconciled) or reconciled.get("amount_at_issue_source")
    ):
        amount = parse_amount(reconciled.get("amount_at_issue")) or 0.0
        rc.amount_at_issue = round(amount, 2)
        rc.amount_at_issue_source = str(reconciled.get("amount_at_issue_source") or "")
        rc.amount_at_issue_basis = str(reconciled.get("amount_at_issue_basis") or "")
        rc.amount_at_issue_award_key = str(reconciled.get("amount_at_issue_award_key") or "")
        rc.amount_at_issue_piid = str(reconciled.get("amount_at_issue_piid") or "")
        rc.matched_prime_award_unique_key = str(reconciled.get("matched_prime_award_unique_key") or "")
        rc.matched_prime_piid = str(reconciled.get("matched_prime_piid") or "")
        rc.subaward_amount = parse_amount(reconciled.get("subaward_amount")) or 0.0
        rc.prime_award_total_for_matched_key = parse_amount(reconciled.get("prime_award_total_for_matched_key")) or 0.0
        rc.amount_reconciliation_status = str(reconciled.get("amount_reconciliation_status") or "")
        rc.amount_reconciliation_warning = str(reconciled.get("amount_reconciliation_warning") or "")
        rc.conflicting_prime_or_entity_amount = parse_amount(reconciled.get("conflicting_prime_or_entity_amount")) or 0.0
        rc.meets_materiality_threshold = rc.amount_at_issue >= threshold and rc.amount_reconciliation_status != "unresolved"
        status = "meets" if rc.meets_materiality_threshold else "does not meet"
        basis = rc.amount_at_issue_basis or "Scoped amount-at-issue provenance."
        rc.materiality_reason = f"{basis} Amount {status} the ${threshold:,.0f} high-priority materiality threshold."
        if rc.amount_reconciliation_warning:
            rc.materiality_reason += f" Amount provenance warning: {rc.amount_reconciliation_warning}"
        return rc

    candidates: list[tuple[float, str, str]] = []
    gap = _positive_gap(rows)
    if gap:
        candidates.append((gap[0], gap[1], "Positive difference between cumulative subawards and loaded prime value."))

    for amount, source in _candidate_values(rows, SUBAWARD_AMOUNT_COLUMNS):
        candidates.append((amount, source, "Largest available subaward or cumulative subaward amount."))
    for amount, source in _candidate_values(rows, ANOMALY_AMOUNT_COLUMNS):
        candidates.append((amount, source, "Available anomaly amount field."))
    for amount, source in _evidence_values(rc.evidence_records):
        candidates.append((amount, source, "Amount found in public-source evidence record."))
    for amount, source in _candidate_values(rows, AWARD_AMOUNT_COLUMNS):
        candidates.append((amount, source, "Available award value field."))

    if not candidates:
        rc.amount_at_issue = 0.0
        rc.amount_at_issue_source = ""
        rc.meets_materiality_threshold = False
        rc.materiality_reason = "No supported amount-at-issue field found."
        return rc

    amount, source, reason = max(candidates, key=lambda item: item[0])
    rc.amount_at_issue = round(amount, 2)
    rc.amount_at_issue_source = source
    rc.meets_materiality_threshold = rc.amount_at_issue >= threshold
    status = "meets" if rc.meets_materiality_threshold else "does not meet"
    rc.materiality_reason = f"{reason} Amount {status} the ${threshold:,.0f} high-priority materiality threshold."
    return rc
