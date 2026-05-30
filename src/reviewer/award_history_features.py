"""Award-history feature engineering for vendor freshness overlays."""

from __future__ import annotations

import csv
import zipfile
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Iterable

from src.reviewer.latent_signal_extractors import clean_text, first, is_dhs_row, norm_name, parse_amount


AWARD_HISTORY_FIELDS = [
    "candidate_id",
    "entity",
    "PIID",
    "first_seen_award_date",
    "first_prime_contract_date",
    "first_subaward_date",
    "first_DHS_award_date",
    "first_award_in_NAICS_date",
    "first_award_in_PSC_date",
    "award_history_scope",
    "first_federal_claim_confidence",
    "first_seen_in_loaded_data",
    "no_prior_awards_in_loaded_data",
    "no_prior_DHS_awards_in_loaded_data",
    "possible_first_federal_award_unverified",
    "possible_first_DHS_award_unverified",
    "is_first_federal_award",
    "is_first_prime_award",
    "is_first_DHS_award",
    "is_first_award_in_naics",
    "is_first_award_in_psc",
    "no_prior_prime_contracts",
    "no_prior_subaward_records",
    "no_prior_federal_financial_assistance",
    "prior_award_count_total",
    "prior_DHS_award_count",
    "prior_same_naics_count",
    "prior_same_psc_count",
    "prior_total_obligations",
    "current_award_to_prior_total_ratio",
    "current_award_to_prior_max_ratio",
    "current_award_amount",
    "prior_max_award_amount",
    "prior_total_obligated_amount",
    "award_leap_ratio",
    "current_award_is_10x_prior_max",
    "current_award_is_100x_prior_max",
    "first_award_over_1m",
    "first_award_over_10m",
    "first_award_over_50m",
    "awards_last_90_days",
    "obligations_last_90_days",
    "obligations_growth_spike",
]


def parse_date(value: Any) -> datetime | None:
    text = clean_text(value)
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y", "%Y/%m/%d"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def date_str(value: datetime | None) -> str:
    return value.strftime("%Y-%m-%d") if value else ""


def iter_csv_rows(path: Path) -> Iterable[dict[str, Any]]:
    if not path.exists():
        return
    if path.suffix.lower() == ".zip":
        with zipfile.ZipFile(path) as zf:
            for name in zf.namelist():
                if not name.lower().endswith(".csv"):
                    continue
                with zf.open(name) as fh:
                    text = (line.decode("utf-8-sig", errors="ignore") for line in fh)
                    yield from csv.DictReader(text)
        return
    if path.suffix.lower() != ".csv":
        return
    with path.open(newline="", encoding="utf-8-sig") as fh:
        yield from csv.DictReader(fh)


def default_raw_files(raw_dir: Path) -> list[Path]:
    if not raw_dir.exists():
        return []
    return [path for path in raw_dir.rglob("*") if path.is_file() and path.suffix.lower() in {".csv", ".zip"}]


def entity_key(row: dict[str, Any]) -> str:
    return norm_name(
        first(
            row,
            "entity",
            "entity_name",
            "recipient_or_prime",
            "recipient_name",
            "recipient_name_first_non_empty",
            "prime_awardee_name",
            "subawardee",
            "subawardee_name",
            "prime_name",
        )
    )


def row_date(row: dict[str, Any]) -> datetime | None:
    return parse_date(first(row, "award_date", "first_action_date", "prime_first_action_date", "subaward_action_date", "action_date"))


def row_amount(row: dict[str, Any]) -> float:
    for key in (
        "amount_at_issue",
        "current_total_value_of_award",
        "potential_total_value_of_award",
        "total_dollars_obligated",
        "prime_current_total_value_of_award",
        "prime_total_dollars_obligated",
        "subaward_amount",
        "raw_subaward_amount",
        "best_available_value",
        "total_dollars",
    ):
        amount = parse_amount(first(row, key))
        if amount:
            return amount
    return 0.0


def row_piid(row: dict[str, Any]) -> str:
    return first(row, "piid", "prime_award_piid", "matched_prime_piid", "amount_at_issue_piid", "award_id")


def row_naics(row: dict[str, Any]) -> str:
    return first(row, "naics", "naics_code", "naics_code_first_non_empty")


def row_psc(row: dict[str, Any]) -> str:
    return first(row, "psc", "product_or_service_code", "product_or_service_code_first_non_empty")


def row_is_subaward(row: dict[str, Any]) -> bool:
    return bool(first(row, "subawardee", "subawardee_name", "subaward_unique_key", "subaward_number"))


def build_award_events(raw_rows: Iterable[dict[str, Any]], candidates: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    events: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in list(raw_rows) + candidates:
        key = entity_key(row)
        if not key:
            continue
        dt = row_date(row)
        if not dt:
            continue
        events[key].append(
            {
                "date": dt,
                "amount": row_amount(row),
                "piid": row_piid(row),
                "naics": row_naics(row),
                "psc": row_psc(row),
                "is_dhs": is_dhs_row(row) or bool(first(row, "dhs_component")),
                "is_subaward": row_is_subaward(row),
                "is_prime": not row_is_subaward(row),
            }
        )
    for key in events:
        events[key].sort(key=lambda item: (item["date"], item["piid"]))
    return events


def _min_date(events: list[dict[str, Any]], predicate) -> datetime | None:
    dates = [event["date"] for event in events if predicate(event)]
    return min(dates) if dates else None


def _ratio(num: float, den: float) -> str:
    if not num:
        return ""
    return f"{num / max(den, 1):.2f}"


def award_history_features(candidates: list[dict[str, Any]], raw_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    events_by_entity = build_award_events(raw_rows, candidates)
    out: list[dict[str, Any]] = []
    for candidate in candidates:
        key = entity_key(candidate)
        events = events_by_entity.get(key, [])
        award_dt = row_date(candidate)
        current_amount = row_amount(candidate)
        piid = row_piid(candidate)
        naics = row_naics(candidate)
        psc = row_psc(candidate)
        prior = [event for event in events if award_dt and event["date"] < award_dt and event.get("piid") != piid]
        prior_prime = [event for event in prior if event["is_prime"]]
        prior_sub = [event for event in prior if event["is_subaward"]]
        prior_dhs = [event for event in prior if event["is_dhs"]]
        prior_naics = [event for event in prior if naics and event["naics"] == naics]
        prior_psc = [event for event in prior if psc and event["psc"] == psc]
        prior_amounts = [event["amount"] for event in prior if event["amount"]]
        prior_total = sum(prior_amounts)
        prior_max = max(prior_amounts) if prior_amounts else 0.0
        window_start = award_dt - timedelta(days=90) if award_dt else None
        recent = [event for event in prior if window_start and event["date"] >= window_start]
        is_first_federal = not prior
        is_first_dhs_loaded = not prior_dhs
        award_history_scope = clean_text(candidate.get("award_history_scope")) or "loaded_dataset_only"
        full_history_checked = award_history_scope == "full_usaspending_entity_history"
        first_federal_claim_confidence = "high" if full_history_checked and is_first_federal else ("low" if is_first_federal else "")
        first_seen = _min_date(events, lambda event: True)
        first_prime = _min_date(events, lambda event: event["is_prime"])
        first_sub = _min_date(events, lambda event: event["is_subaward"])
        first_dhs = _min_date(events, lambda event: event["is_dhs"])
        first_naics = _min_date(events, lambda event: bool(naics and event["naics"] == naics))
        first_psc = _min_date(events, lambda event: bool(psc and event["psc"] == psc))
        leap = current_amount / max(prior_max, 1)
        out.append(
            {
                "candidate_id": candidate.get("candidate_id", ""),
                "entity": candidate.get("entity") or candidate.get("recipient_or_prime") or candidate.get("subawardee") or "",
                "PIID": piid,
                "first_seen_award_date": date_str(first_seen),
                "first_prime_contract_date": date_str(first_prime),
                "first_subaward_date": date_str(first_sub),
                "first_DHS_award_date": date_str(first_dhs),
                "first_award_in_NAICS_date": date_str(first_naics),
                "first_award_in_PSC_date": date_str(first_psc),
                "award_history_scope": award_history_scope,
                "first_federal_claim_confidence": first_federal_claim_confidence,
                "first_seen_in_loaded_data": "yes" if first_seen and first_seen == award_dt else "no",
                "no_prior_awards_in_loaded_data": "yes" if is_first_federal else "no",
                "no_prior_DHS_awards_in_loaded_data": "yes" if is_first_dhs_loaded else "no",
                "possible_first_federal_award_unverified": "yes" if is_first_federal and not full_history_checked else "no",
                "possible_first_DHS_award_unverified": "yes" if is_first_dhs_loaded and not full_history_checked else "no",
                "is_first_federal_award": "yes" if is_first_federal else "no",
                "is_first_prime_award": "yes" if not prior_prime else "no",
                "is_first_DHS_award": "yes" if is_first_dhs_loaded else "no",
                "is_first_award_in_naics": "yes" if not prior_naics else "no",
                "is_first_award_in_psc": "yes" if not prior_psc else "no",
                "no_prior_prime_contracts": "yes" if not prior_prime else "no",
                "no_prior_subaward_records": "yes" if not prior_sub else "no",
                "no_prior_federal_financial_assistance": "unknown",
                "prior_award_count_total": len(prior),
                "prior_DHS_award_count": len(prior_dhs),
                "prior_same_naics_count": len(prior_naics),
                "prior_same_psc_count": len(prior_psc),
                "prior_total_obligations": f"{prior_total:.2f}",
                "current_award_to_prior_total_ratio": _ratio(current_amount, prior_total),
                "current_award_to_prior_max_ratio": _ratio(current_amount, prior_max),
                "current_award_amount": f"{current_amount:.2f}",
                "prior_max_award_amount": f"{prior_max:.2f}",
                "prior_total_obligated_amount": f"{prior_total:.2f}",
                "award_leap_ratio": f"{leap:.2f}",
                "current_award_is_10x_prior_max": "yes" if prior_max and leap >= 10 else "no",
                "current_award_is_100x_prior_max": "yes" if prior_max and leap >= 100 else "no",
                "first_award_over_1m": "yes" if is_first_federal and current_amount >= 1_000_000 else "no",
                "first_award_over_10m": "yes" if is_first_federal and current_amount >= 10_000_000 else "no",
                "first_award_over_50m": "yes" if is_first_federal and current_amount >= 50_000_000 else "no",
                "awards_last_90_days": len(recent),
                "obligations_last_90_days": f"{sum(event['amount'] for event in recent):.2f}",
                "obligations_growth_spike": "yes" if current_amount >= 10_000_000 and current_amount > sum(event["amount"] for event in recent) * 5 and recent else "no",
            }
        )
    return out


def write_award_history_features(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=AWARD_HISTORY_FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
