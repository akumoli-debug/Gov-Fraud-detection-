"""Create procurement forecast acquisition targets."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from src.reviewer.award_history_features import parse_date
from src.reviewer.latent_signal_extractors import clean_text
from src.reviewer.sam_notice_fetcher import description_keywords


FORECAST_TARGET_FIELDS = [
    "candidate_id",
    "PIID",
    "entity",
    "dhs_component",
    "requirement_keywords",
    "NAICS",
    "PSC",
    "award_date_window",
    "search_query",
    "acquisition_status",
    "download_path",
]

FORECAST_TERMS = ["forecast", "new requirement", "no incumbent", "recompete", "follow-on", "RFI", "sources sought"]


def build_forecast_targets(candidates: list[dict[str, Any]]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for candidate in candidates:
        entity = clean_text(candidate.get("entity") or candidate.get("recipient_or_prime"))
        component = clean_text(candidate.get("dhs_component") or candidate.get("awarding_sub_agency_name") or candidate.get("awarding_agency_name"))
        keywords = " ".join(description_keywords(candidate))
        window = award_window(candidate.get("award_date") or candidate.get("action_date") or candidate.get("period_of_performance_start_date"))
        rows.append(
            {
                "candidate_id": clean_text(candidate.get("candidate_id")),
                "PIID": clean_text(candidate.get("PIID") or candidate.get("piid")),
                "entity": entity,
                "dhs_component": component,
                "requirement_keywords": keywords,
                "NAICS": clean_text(candidate.get("naics") or candidate.get("naics_code")),
                "PSC": clean_text(candidate.get("psc") or candidate.get("product_or_service_code")),
                "award_date_window": window,
                "search_query": " ".join(piece for piece in [component, entity, keywords, " ".join(f'"{term}"' for term in FORECAST_TERMS)] if piece),
                "acquisition_status": "manual_search_required",
                "download_path": "data/public_documents/forecasts/",
            }
        )
    return rows


def award_window(value: Any) -> str:
    dt = parse_date(value)
    if not dt:
        return "award_date_unknown_plus_minus_180_days"
    return f"{(dt - timedelta(days=180)).date()} to {(dt + timedelta(days=180)).date()}"
