"""Amount-at-issue provenance and reconciliation helpers.

The core rule is simple: relationship/subaward candidates rank on the exact
subaward relationship amount by default. Same-award prime totals and entity
aggregates may be shown as context, but they must not be collapsed into the
relationship amount at issue.
"""

from __future__ import annotations

import re
from typing import Any

import pandas as pd

from .config import RELATIONSHIP_AMOUNT_FIELD


WARNING_COLUMNS = [
    "candidate_id",
    "candidate_type",
    "prime_name",
    "subawardee_name",
    "relationship_award_key",
    "relationship_piid",
    "original_amount_at_issue",
    "corrected_amount_at_issue",
    "original_amount_source",
    "corrected_amount_source",
    "conflicting_award_key",
    "conflicting_piid",
    "warning",
    "recommended_action",
]


def clean(value: Any) -> str:
    text = str(value or "").strip()
    return "" if text.lower() in {"nan", "none", "null", "<na>"} else text


def parse_amount(value: Any) -> float | None:
    text = clean(value)
    if not text:
        return None
    negative = text.startswith("(") and text.endswith(")")
    text = re.sub(r"[$,\s]", "", text.strip("()"))
    try:
        amount = float(text)
    except ValueError:
        return None
    if negative:
        amount = -amount
    return amount if amount > 0 else None


def first(row: dict[str, Any] | pd.Series, *keys: str) -> str:
    if isinstance(row, pd.Series):
        data = row.to_dict()
    else:
        data = row
    lower = {str(k).lower(): k for k in data}
    for key in keys:
        actual = lower.get(key.lower())
        if actual is not None:
            value = clean(data.get(actual))
            if value:
                return value
    return ""


def first_amount(row: dict[str, Any] | pd.Series, *keys: str) -> tuple[float | None, str]:
    for key in keys:
        value = first(row, key)
        amount = parse_amount(value)
        if amount is not None:
            return amount, key
    return None, ""


def infer_piid_from_award_key(value: Any) -> str:
    text = clean(value)
    if text.startswith("CONT_AWD_"):
        parts = text.split("_")
        if len(parts) >= 3:
            return parts[2]
    match = re.search(r"\b(70[A-Z0-9][A-Z0-9-]{5,}|HSCG[A-Z0-9-]{5,}|HS[A-Z0-9-]{5,})\b", text)
    return match.group(1) if match else ""


def normalize_key(value: Any) -> str:
    return clean(value).upper()


def normalize_piid(value: Any) -> str:
    text = clean(value).upper()
    return text or infer_piid_from_award_key(value).upper()


def is_relationship_candidate(row: dict[str, Any] | pd.Series) -> bool:
    ctype = first(row, "candidate_type").lower()
    if ctype in {"relationship", "subaward_relationship"}:
        return True
    return bool(
        (first(row, "prime_award_unique_key") and first(row, "subawardee_name", "subawardee_uei"))
        or (first(row, "subawardee_name", "subawardee_uei") and first(row, "prime_name", "prime_awardee_name") and first(row, "award_id", "piid"))
    )


def is_entity_candidate(row: dict[str, Any] | pd.Series) -> bool:
    ctype = first(row, "candidate_type").lower()
    if ctype in {"entity", "entity_aggregate"}:
        return True
    return bool(first(row, "award_count") and first(row, "total_dollars") and not first(row, "contract_award_unique_key"))


def relationship_award_key(row: dict[str, Any] | pd.Series) -> str:
    return first(row, "matched_prime_award_unique_key", "prime_award_unique_key", "contract_award_unique_key", "award_id")


def relationship_piid(row: dict[str, Any] | pd.Series) -> str:
    return (
        first(row, "matched_prime_piid", "prime_award_piid", "piid")
        or infer_piid_from_award_key(relationship_award_key(row))
    )


def prime_total(row: dict[str, Any] | pd.Series) -> tuple[float | None, str]:
    return first_amount(
        row,
        "prime_award_total_for_matched_key",
        "best_available_prime_value",
        "prime_current_total_value_of_award",
        "current_total_value_of_award",
        "potential_total_value_of_award",
        "prime_award_amount",
        "best_available_value",
    )


def relationship_amount(row: dict[str, Any] | pd.Series) -> tuple[float | None, str]:
    preferred = RELATIONSHIP_AMOUNT_FIELD
    return first_amount(
        row,
        preferred,
        "_subaward_amount",
        "raw_subaward_amount",
        "subaward_amount_counted_for_cumulative",
    )


def original_amount(row: dict[str, Any] | pd.Series) -> tuple[float | None, str]:
    return first_amount(row, "amount_at_issue", "best_award_amount", "best_available_value", "total_dollars")


def prime_candidate_amount(row: dict[str, Any] | pd.Series) -> tuple[float | None, str]:
    return first_amount(
        row,
        "best_available_value",
        "current_total_value_of_award",
        "potential_total_value_of_award",
        "total_dollars_obligated",
        "base_and_all_options_value",
    )


def entity_aggregate_amount(row: dict[str, Any] | pd.Series) -> tuple[float | None, str]:
    return first_amount(row, "total_dollars", "entity_aggregate_exposure", "best_award_amount")


def _piids_conflict(left: str, right: str) -> bool:
    return bool(left and right and normalize_piid(left) != normalize_piid(right))


def reconcile_row(row: dict[str, Any] | pd.Series) -> tuple[dict[str, Any], dict[str, Any] | None]:
    data = row.to_dict() if isinstance(row, pd.Series) else dict(row)
    ctype = first(data, "candidate_type")
    original, original_source = original_amount(data)
    warning: str = ""
    recommended_action = ""
    conflicting_award_key = ""
    conflicting_piid = ""

    if is_relationship_candidate(data):
        ctype = ctype or "relationship"
        rel_key = relationship_award_key(data)
        rel_piid = relationship_piid(data)
        sub_amount, sub_source = relationship_amount(data)
        prime_amount, _prime_source = prime_total(data)
        amount_source_key = first(data, "amount_at_issue_award_key")
        amount_source_piid = first(data, "amount_at_issue_piid")
        corrected = sub_amount
        corrected_source = sub_source or RELATIONSHIP_AMOUNT_FIELD
        status = "ok" if rel_key and corrected is not None else "unresolved"

        if amount_source_key and rel_key and normalize_key(amount_source_key) != normalize_key(rel_key):
            status = "mismatch"
            conflicting_award_key = amount_source_key
            conflicting_piid = amount_source_piid or infer_piid_from_award_key(amount_source_key)
            warning = "candidate amount came from different award key/piid than relationship award"
        elif _piids_conflict(amount_source_piid, rel_piid):
            status = "mismatch"
            conflicting_piid = amount_source_piid
            conflicting_award_key = amount_source_key
            warning = "candidate amount came from different award key/piid than relationship award"
        elif not rel_key:
            warning = "relationship candidate missing award-key provenance"
            recommended_action = "Resolve prime_award_unique_key before using amount for ranking or escalation."
        elif corrected is None:
            warning = "relationship candidate missing subaward amount"
            recommended_action = "Resolve subaward amount before using amount threshold for ranking or escalation."
        elif original is not None and abs(original - corrected) > 0.01:
            status = "corrected"
            if prime_amount is not None and abs(original - prime_amount) <= 0.01:
                warning = "relationship amount overridden from same-award prime total to subaward amount"
            else:
                warning = "relationship amount overridden to subaward amount"
            recommended_action = "Use subaward amount for relationship ranking; show prime/entity amount only as separate context."

        if status == "mismatch":
            recommended_action = "Use subaward amount for relationship ranking and review mismatched prime/entity amount as data quality."
        if corrected is None:
            corrected = 0.0

        data.update(
            {
                "candidate_type": ctype,
                "amount_at_issue": round(corrected, 2) if corrected else 0.0,
                "amount_at_issue_source": corrected_source if corrected else "",
                "amount_at_issue_basis": "subaward relationship amount for exact matched prime award key" if corrected else "unresolved relationship amount",
                "amount_at_issue_award_key": rel_key,
                "amount_at_issue_piid": rel_piid,
                "matched_prime_award_unique_key": rel_key,
                "matched_prime_piid": rel_piid,
                "subaward_amount": round(corrected, 2) if corrected else "",
                "prime_award_total_for_matched_key": round(prime_amount, 2) if prime_amount is not None else first(data, "prime_award_total_for_matched_key"),
                "amount_reconciliation_status": status,
                "amount_reconciliation_warning": warning,
                "conflicting_prime_or_entity_amount": round(original, 2) if warning and original is not None else "",
            }
        )
    elif is_entity_candidate(data):
        ctype = "entity"
        amount, source = entity_aggregate_amount(data)
        award_count = first(data, "award_count")
        data.update(
            {
                "candidate_type": ctype,
                "amount_at_issue": round(amount, 2) if amount else 0.0,
                "amount_at_issue_source": "entity_aggregate" if amount else "",
                "amount_at_issue_basis": f"aggregate across {award_count or 'multiple'} awards",
                "amount_at_issue_award_key": "",
                "amount_at_issue_piid": "",
                "amount_reconciliation_status": "ok" if amount else "unresolved",
                "amount_reconciliation_warning": "" if amount else "entity aggregate missing amount provenance",
            }
        )
    else:
        ctype = ctype or "prime"
        amount, source = prime_candidate_amount(data)
        award_key = first(data, "contract_award_unique_key", "award_id")
        piid = first(data, "prime_award_piid", "piid") or infer_piid_from_award_key(award_key)
        data.update(
            {
                "candidate_type": ctype,
                "amount_at_issue": round(amount, 2) if amount else 0.0,
                "amount_at_issue_source": "prime_award_total/current/potential" if amount else "",
                "amount_at_issue_basis": source if amount else "unresolved prime award amount",
                "amount_at_issue_award_key": award_key,
                "amount_at_issue_piid": piid,
                "amount_reconciliation_status": "ok" if amount and award_key else "unresolved",
                "amount_reconciliation_warning": "" if amount and award_key else "prime candidate missing award-key or amount provenance",
            }
        )

    warning_text = clean(data.get("amount_reconciliation_warning"))
    warning_row = None
    if warning_text:
        warning_row = {
            "candidate_id": first(data, "candidate_id"),
            "candidate_type": first(data, "candidate_type"),
            "prime_name": first(data, "prime_name", "prime_awardee_name", "recipient_name"),
            "subawardee_name": first(data, "subawardee_name"),
            "relationship_award_key": relationship_award_key(data) if is_relationship_candidate(data) else "",
            "relationship_piid": relationship_piid(data) if is_relationship_candidate(data) else "",
            "original_amount_at_issue": round(original, 2) if original is not None else "",
            "corrected_amount_at_issue": data.get("amount_at_issue", ""),
            "original_amount_source": original_source or first(data, "amount_at_issue_source"),
            "corrected_amount_source": first(data, "amount_at_issue_source"),
            "conflicting_award_key": conflicting_award_key,
            "conflicting_piid": conflicting_piid,
            "warning": warning_text,
            "recommended_action": recommended_action or "Resolve amount provenance before ranking or escalation.",
        }
    return data, warning_row


def reconcile_dataframe(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    if df.empty:
        return df.copy(), pd.DataFrame(columns=WARNING_COLUMNS)
    rows: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    for row in df.to_dict(orient="records"):
        reconciled, warning = reconcile_row(row)
        rows.append(reconciled)
        if warning:
            warnings.append(warning)
    return pd.DataFrame(rows), pd.DataFrame(warnings, columns=WARNING_COLUMNS)
