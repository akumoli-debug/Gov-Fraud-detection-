"""Live public-source search collection for the fluid review pipeline."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from src.clients.common import build_url, get_json, utc_now
from src.reviewer.source_registry import (
    GOOGLE_CSE_VENDOR_RESTRICTION_ERROR_CATEGORY,
    GOOGLE_CSE_VENDOR_RESTRICTION_STATUS,
    source_family_for_url,
    source_name_for_url,
)


REQUIRED_PROVIDER_FIELDS = [
    "serpapi",
    "sam_api",
    "usaspending",
]

GOOGLE_CSE_VENDOR_RESTRICTION_TEXT = "does not have the access to Custom Search JSON API"

NEGATIVE_SEARCH_DESCRIPTIONS = [
    "no prior contracts found",
    "no SAM opportunity found",
    "no company website found",
    "no LinkedIn/company footprint found",
    "no jobs found",
    "no relevant license/registration found",
    "no OIG/GAO/DOJ/CourtListener record found",
]


@dataclass(frozen=True)
class SearchQuery:
    category: str
    query: str
    entity_searched: str
    uei_searched: str
    piid_searched: str
    negative_description: str = ""


def load_dotenv(path: Path | str = ".env") -> None:
    """Load simple KEY=VALUE lines without echoing values."""
    env_path = Path(path)
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def provider_configuration() -> dict[str, bool]:
    return {
        "SAM_API_KEY": bool(os.getenv("SAM_API_KEY", "").strip()),
        "HIGHERGOV_API_KEY": bool(os.getenv("HIGHERGOV_API_KEY", "").strip()),
        "SERPAPI_API_KEY": bool(os.getenv("SERPAPI_API_KEY", "").strip()),
        "GOOGLE_CSE_API_KEY": bool(os.getenv("GOOGLE_CSE_API_KEY", "").strip()),
        "GOOGLE_CSE_ID": bool(os.getenv("GOOGLE_CSE_ID", "").strip()),
    }


def build_search_battery(candidate: dict[str, Any]) -> list[SearchQuery]:
    prime_name = _first(candidate, "prime_name", "prime_awardee_name", "recipient_name", "entity_name")
    sub_name = _first(candidate, "subawardee_name", "subawardee_entity_name")
    sub_uei = _first(candidate, "subawardee_uei", "subawardee_entity_uei", "entity_uei", "uei")
    piid = _first(candidate, "matched_prime_piid", "prime_award_piid", "piid", "amount_at_issue_piid")

    def q(category: str, text: str, entity: str = "", uei: str = "", piid_value: str = "", negative: str = "") -> SearchQuery:
        return SearchQuery(category, text, entity or sub_name or prime_name, uei or sub_uei, piid_value or piid, negative)

    queries: list[SearchQuery] = []
    if piid:
        queries.extend([
            q("award_identity", f'"{piid}"', piid_value=piid),
            q("award_identity", f'"{piid}" "{prime_name}"', entity=prime_name, piid_value=piid),
            q("award_identity", f'"{piid}" "{sub_name}"', entity=sub_name, piid_value=piid),
            q("procurement_contradiction", f'"{piid}" justification approval', piid_value=piid),
            q("procurement_contradiction", f'"{piid}" J&A', piid_value=piid),
            q("procurement_contradiction", f'"{piid}" sole source', piid_value=piid),
            q("procurement_contradiction", f'"{piid}" notice', piid_value=piid),
            q("procurement_contradiction", f'"{piid}" solicitation', piid_value=piid),
            q("procurement_contradiction", f'"{piid}" protest', piid_value=piid),
            q("procurement_contradiction", f'"{piid}" GAO', piid_value=piid),
        ])
    if prime_name and sub_name:
        queries.extend([
            q("award_identity", f'"{prime_name}" "{sub_name}" "{piid}"', entity=sub_name, piid_value=piid),
            q("relationship_corroboration", f'"{prime_name}" "{sub_name}" subcontract', entity=sub_name),
            q("relationship_corroboration", f'"{prime_name}" "{sub_name}" teaming', entity=sub_name),
            q("relationship_corroboration", f'"{prime_name}" "{sub_name}" award', entity=sub_name),
            q("relationship_corroboration", f'"{prime_name}" "{sub_name}" DHS', entity=sub_name),
        ])
    if sub_name:
        queries.extend([
            q("capability_footprint", f'"{sub_name}" employees'),
            q("capability_footprint", f'"{sub_name}" LinkedIn'),
            q("capability_footprint", f'"{sub_name}" careers'),
            q("capability_footprint", f'"{sub_name}" jobs'),
            q("capability_footprint", f'"{sub_name}" office'),
            q("capability_footprint", f'"{sub_name}" contract vehicle'),
            q("capability_footprint", f'"{sub_name}" NAICS'),
            q("capability_footprint", f'"{sub_name}" past performance'),
            q("government_oversight", f'"{sub_name}" site:gao.gov'),
            q("government_oversight", f'"{sub_name}" site:oversight.gov'),
            q("government_oversight", f'"{sub_name}" site:oig.dhs.gov'),
            q("government_oversight", f'"{sub_name}" site:justice.gov'),
            q("government_oversight", f'"{sub_name}" site:courtlistener.com'),
            q("government_oversight", f'"{sub_name}" site:law.justia.com'),
            q("entity_discrepancy", f'"{sub_name}" UEI'),
            q("entity_discrepancy", f'"{sub_name}" OpenCorporates'),
            q("entity_discrepancy", f'"{sub_name}" SAM.gov'),
            q("entity_discrepancy", f'"{sub_name}" exclusion'),
            q("entity_discrepancy", f'"{sub_name}" suspension debarment'),
        ])
    if sub_uei:
        queries.append(q("entity_discrepancy", f'"{sub_uei}"', uei=sub_uei))

    for description in NEGATIVE_SEARCH_DESCRIPTIONS:
        queries.append(q("negative_search", f'"{sub_name or prime_name}" {description}', negative=description))
    return [item for item in queries if item.query.strip().replace('""', "").strip()]


def collect_candidate_evidence(
    candidate: dict[str, Any],
    *,
    live: bool,
    refresh: bool = False,
    run_id: str = "",
    google_search: Callable[[str], list[dict[str, Any]]] | None = None,
    serpapi_search: Callable[[str], list[dict[str, Any]]] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    candidate_id = _first(candidate, "candidate_id") or "candidate"
    queries = build_search_battery(candidate)
    evidence: list[dict[str, Any]] = []
    negative_rows: list[dict[str, Any]] = []
    coverage = _initial_coverage(candidate_id)

    direct_records = _collect_direct_source_records(candidate, live=live, refresh=refresh)
    evidence.extend(direct_records)
    _mark_direct_coverage(coverage, direct_records, live=live)

    executable_queries = _queries_to_execute(queries)

    if live and os.getenv("GOOGLE_CSE_API_KEY", "").strip() and os.getenv("GOOGLE_CSE_ID", "").strip():
        coverage["google_cse_attempted"] = True
        coverage["google_cse_required_for_strict_mode"] = False
        for query in executable_queries:
            records = (google_search or _google_cse_search)(query.query)
            evidence.extend(_normalize_search_records(candidate_id, "google_cse", query, records))
        coverage["google_cse_success"] = any(_successful_provider_record(r, "google_cse") for r in evidence)
        _set_google_cse_status(coverage, evidence)
    else:
        # Google CSE is optional. Missing keys yield a Comet-mode skip record,
        # not negative evidence.
        coverage["google_cse_provider_status"] = "disabled_manual_comet_mode" if live else "not_checked"
        coverage["google_cse_error_category"] = "skipped_no_key" if live else "live_mode_disabled"
        coverage["google_cse_required_for_strict_mode"] = False
        evidence.append(_source_unavailable(candidate_id, "Google CSE", "web_search", "google_cse", "Google CSE not configured; Comet-assisted manual evidence supersedes this source."))

    if live and os.getenv("SERPAPI_API_KEY", "").strip():
        coverage["serpapi_attempted"] = True
        # SerpAPI is optional now; Comet-assisted manual evidence supersedes.
        coverage["serpapi_required_for_strict_mode"] = False
        for query in executable_queries:
            records = (serpapi_search or _serpapi_search)(query.query)
            evidence.extend(_normalize_search_records(candidate_id, "serpapi", query, records))
        coverage["serpapi_success"] = any(_successful_provider_record(r, "serpapi") for r in evidence)
        _set_standard_provider_status(coverage, evidence, "serpapi")
    else:
        # SerpAPI is optional. Missing keys yield a Comet-mode skip record,
        # not negative evidence.
        coverage["serpapi_provider_status"] = "disabled_manual_comet_mode" if live else "not_checked"
        coverage["serpapi_error_category"] = "skipped_no_key" if live else "live_mode_disabled"
        coverage["serpapi_required_for_strict_mode"] = False
        evidence.append(_source_unavailable(candidate_id, "SerpAPI", "web_search", "serpapi", "SerpAPI not configured; Comet-assisted manual evidence supersedes this source."))

    negative_rows.extend(_negative_rows_from_checked_no_results(evidence, queries, run_id))

    coverage["negative_searches_attempted"] = bool(negative_rows)
    coverage["negative_searches_success"] = bool(negative_rows)
    _finalize_coverage(coverage)
    return evidence, negative_rows, coverage


def collect_evidence_for_candidates(
    candidates: list[dict[str, Any]],
    *,
    live: bool,
    refresh: bool = False,
    run_id: str = "",
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    all_evidence: list[dict[str, Any]] = []
    all_negative: list[dict[str, Any]] = []
    coverage_rows: list[dict[str, Any]] = []
    provider_health: dict[str, bool] | None = None
    for idx, candidate in enumerate(candidates):
        evidence, negative, coverage = collect_candidate_evidence(candidate, live=live and idx == 0, refresh=refresh, run_id=run_id)
        if idx == 0:
            provider_health = {
                "google_cse": bool(coverage.get("google_cse_success")),
                "google_cse_provider_status": str(coverage.get("google_cse_provider_status", "")),
                "google_cse_error_category": str(coverage.get("google_cse_error_category", "")),
                "serpapi": bool(coverage.get("serpapi_success")),
                "serpapi_provider_status": str(coverage.get("serpapi_provider_status", "")),
                "serpapi_error_category": str(coverage.get("serpapi_error_category", "")),
                "sam_api": bool(coverage.get("sam_api_success")),
                "sam_api_provider_status": str(coverage.get("sam_api_provider_status", "")),
                "sam_api_error_category": str(coverage.get("sam_api_error_category", "")),
                "usaspending": bool(coverage.get("usaspending_success")),
                "amount_reconciliation": bool(coverage.get("amount_reconciliation_success")),
            }
        elif provider_health is not None:
            _reuse_provider_health(coverage, provider_health)
        all_evidence.extend(evidence)
        all_negative.extend(negative)
        coverage_rows.append(coverage)
    return all_evidence, all_negative, coverage_rows


def _reuse_provider_health(coverage: dict[str, Any], provider_health: dict[str, bool]) -> None:
    coverage["google_cse_attempted"] = True
    coverage["google_cse_success"] = bool(provider_health.get("google_cse"))
    coverage["google_cse_required_for_strict_mode"] = False
    coverage["google_cse_provider_status"] = str(provider_health.get("google_cse_provider_status") or ("available" if coverage["google_cse_success"] else "unavailable"))
    coverage["google_cse_error_category"] = str(provider_health.get("google_cse_error_category") or "")
    coverage["serpapi_attempted"] = True
    coverage["serpapi_success"] = bool(provider_health.get("serpapi"))
    coverage["serpapi_required_for_strict_mode"] = False
    coverage["serpapi_provider_status"] = str(provider_health.get("serpapi_provider_status") or ("available" if coverage["serpapi_success"] else "unavailable"))
    coverage["serpapi_error_category"] = str(provider_health.get("serpapi_error_category") or "")
    coverage["sam_api_attempted"] = True
    coverage["sam_api_success"] = bool(provider_health.get("sam_api"))
    coverage["sam_api_provider_status"] = str(provider_health.get("sam_api_provider_status") or ("available" if coverage["sam_api_success"] else "unavailable"))
    coverage["sam_api_error_category"] = str(provider_health.get("sam_api_error_category") or "")
    coverage["usaspending_attempted"] = True
    coverage["usaspending_success"] = bool(provider_health.get("usaspending"))
    coverage["amount_reconciliation_attempted"] = True
    coverage["amount_reconciliation_success"] = bool(provider_health.get("amount_reconciliation"))
    coverage["negative_searches_success"] = bool(coverage.get("negative_searches_attempted"))
    _finalize_coverage(coverage)


def _google_cse_search(query: str) -> list[dict[str, Any]]:
    url = build_url("https://www.googleapis.com/customsearch/v1", {
        "q": query,
        "key": os.getenv("GOOGLE_CSE_API_KEY", ""),
        "cx": os.getenv("GOOGLE_CSE_ID", ""),
        "num": 5,
    })
    status, payload, error = get_json(url, timeout=3)
    items = payload.get("items", []) if isinstance(payload, dict) else []
    return [_search_item(item, status, error) for item in items[:5]] or [_no_match(query, status, error)]


def _serpapi_search(query: str) -> list[dict[str, Any]]:
    url = build_url("https://serpapi.com/search.json", {
        "engine": "google",
        "q": query,
        "api_key": os.getenv("SERPAPI_API_KEY", ""),
        "num": 5,
    })
    status, payload, error = get_json(url, timeout=3)
    items = payload.get("organic_results", []) if isinstance(payload, dict) else []
    return [_search_item(item, status, error) for item in items[:5]] or [_no_match(query, status, error)]


def _collect_direct_source_records(candidate: dict[str, Any], *, live: bool, refresh: bool) -> list[dict[str, Any]]:
    prime_name = _first(candidate, "prime_name", "prime_awardee_name", "recipient_name")
    prime_uei = _first(candidate, "prime_uei", "prime_awardee_uei", "recipient_uei")
    sub_name = _first(candidate, "subawardee_name", "subawardee_entity_name")
    sub_uei = _first(candidate, "subawardee_uei", "subawardee_entity_uei", "entity_uei", "uei")
    piid = _first(candidate, "matched_prime_piid", "prime_award_piid", "piid", "amount_at_issue_piid")
    award_key = _first(candidate, "matched_prime_award_unique_key", "prime_award_unique_key", "contract_award_unique_key")
    records: list[dict[str, Any]] = []
    records.append(_local_usaspending_record(candidate, prime_name, sub_name, piid, award_key))
    records.extend(_short_sam_lookup(sub_name or prime_name, sub_uei or prime_uei, live=live))
    candidate_id = _first(candidate, "candidate_id") or "candidate"
    normalized: list[dict[str, Any]] = []
    for record in records:
        normalized.append(_normalize_direct_record(candidate_id, record))
    return normalized


def _queries_to_execute(queries: list[SearchQuery], max_per_candidate: int = 2) -> list[SearchQuery]:
    """Pick a bounded representative set while preserving every query in logs."""
    selected: list[SearchQuery] = []
    seen_categories: set[str] = set()
    for query in queries:
        if query.category != "negative_search" and query.category not in seen_categories:
            selected.append(query)
            seen_categories.add(query.category)
            break
    for query in queries:
        if query.category == "negative_search":
            selected.append(query)
            break
    for query in queries:
        if len(selected) >= max_per_candidate:
            break
        if query not in selected and query.category != "negative_search":
            selected.append(query)
    return selected[:max_per_candidate]


def _local_usaspending_record(candidate: dict[str, Any], prime_name: str, sub_name: str, piid: str, award_key: str) -> dict[str, Any]:
    amount = _first(candidate, "subaward_amount", "amount_at_issue")
    title = piid or award_key or "local USAspending export row"
    snippet = f"Local USAspending-derived candidate row links {prime_name} to {sub_name}; amount {amount}."
    return {
        "source_name": "USASpending",
        "query": piid or award_key or sub_name or prime_name,
        "url": "local_csv",
        "status": "checked",
        "matched": bool(piid or award_key or sub_name or prime_name),
        "confidence": "medium",
        "evidence_type": "local_csv_candidate_record",
        "title": title,
        "snippet": snippet,
        "retrieved_at": utc_now(),
        "raw_reference": award_key,
        "notes": "Local USAspending CSV/export record used for coverage and amount context.",
        "provider_override": "local_csv",
    }


def _short_sam_lookup(entity_name: str, uei: str, *, live: bool) -> list[dict[str, Any]]:
    query = uei or entity_name
    if not live:
        return [{
            "source_name": "SAM.gov",
            "query": query,
            "url": "",
            "status": "offline_search_url_generated",
            "matched": False,
            "confidence": "none",
            "evidence_type": "source_unavailable",
            "title": "",
            "snippet": "",
            "retrieved_at": utc_now(),
            "raw_reference": "",
            "notes": "Live mode disabled.",
        }]
    if not os.getenv("SAM_API_KEY", "").strip():
        return [{
            "source_name": "SAM.gov",
            "query": query,
            "url": "",
            "status": "not_checked_missing_api_key",
            "matched": False,
            "confidence": "none",
            "evidence_type": "missing_api_key",
            "title": "",
            "snippet": "",
            "retrieved_at": utc_now(),
            "raw_reference": "SAM_API_KEY",
            "notes": "SAM_API_KEY is not configured.",
        }]
    url = build_url(
        "https://api.sam.gov/entity-information/v3/entities",
        {"api_key": os.getenv("SAM_API_KEY", ""), "ueiSAM": uei, "legalBusinessName": entity_name, "includeSections": "entityRegistration"},
    )
    status, payload, error = get_json(url, timeout=3)
    records = payload.get("entityData", []) if isinstance(payload, dict) else []
    if status == "checked":
        if records:
            item = records[0]
            registration = item.get("entityRegistration", {}) if isinstance(item, dict) else {}
            legal_name = registration.get("legalBusinessName") or item.get("legalBusinessName", "")
            item_uei = registration.get("ueiSAM") or item.get("ueiSAM", "")
            return [{
                "source_name": "SAM.gov",
                "query": query,
                "url": _sanitize_url(url),
                "status": status,
                "matched": True,
                "confidence": "high" if uei and item_uei and item_uei.upper() == uei.upper() else "medium",
                "evidence_type": "entity_registration",
                "title": legal_name,
                "snippet": f"Registration status: {registration.get('registrationStatus', '')}; UEI: {item_uei}",
                "retrieved_at": utc_now(),
                "raw_reference": item_uei,
                "notes": "SAM.gov entity registration context; requires analyst review.",
            }]
        return [{
            "source_name": "SAM.gov",
            "query": query,
            "url": _sanitize_url(url),
            "status": status,
            "matched": False,
            "confidence": "none",
            "evidence_type": "no_match",
            "title": "",
            "snippet": "",
            "retrieved_at": utc_now(),
            "raw_reference": "",
            "notes": "No matching SAM.gov entity record returned.",
        }]
    if status == "http_error_404":
        return [{
            "source_name": "SAM.gov",
            "query": query,
            "url": _sanitize_url(url),
            "status": "no_data",
            "matched": False,
            "confidence": "none",
            "evidence_type": "no_match",
            "title": "",
            "snippet": "",
            "retrieved_at": utc_now(),
            "raw_reference": "",
            "notes": "SAM.gov returned no data for this entity query; provider was reachable.",
        }]
    return [{
        "source_name": "SAM.gov",
        "query": query,
        "url": _sanitize_url(url),
        "status": status,
        "matched": False,
        "confidence": "none",
        "evidence_type": "request_error",
        "title": "",
        "snippet": "",
        "retrieved_at": utc_now(),
        "raw_reference": "",
        "notes": error or "SAM.gov request failed.",
    }]


def _normalize_direct_record(candidate_id: str, record: dict[str, Any]) -> dict[str, Any]:
    source_name = str(record.get("source_name") or record.get("source") or "Public source")
    provider = str(record.get("provider_override") or ("sam_api" if source_name == "SAM.gov" else "usaspending_api" if source_name == "USASpending" else "manual"))
    evidence_type = _map_evidence_type(record)
    return {
        "candidate_id": candidate_id,
        "source_name": source_name,
        "source_family": "core_federal_spending_procurement",
        "provider": provider,
        "query": str(record.get("query", "")),
        "url": _sanitize_url(str(record.get("url", ""))),
        "title": str(record.get("title", "")),
        "snippet": str(record.get("snippet") or record.get("notes") or ""),
        "retrieved_at": str(record.get("retrieved_at") or utc_now()),
        "entity_searched": str(record.get("subject_name", "")),
        "uei_searched": str(record.get("raw_reference", "")),
        "piid_searched": "",
        "evidence_type": evidence_type,
        "supports_benign_explanation": evidence_type in {"confirmed_sam_entity", "confirmed_award_record", "confirmed_subaward_record"} and bool(record.get("matched")),
        "supports_contradiction": evidence_type == "public_record_contradiction",
        "supports_gap": evidence_type in {"public_record_gap", "source_unavailable"},
        "confidence": str(record.get("confidence", "none")),
        "limitation": str(record.get("notes", "")) or "Public source record requires analyst review.",
        "status": str(record.get("status", "")),
        "matched": bool(record.get("matched", False)),
        "provider_status": str(record.get("provider_status", "")),
        "error_category": str(record.get("error_category", "")),
    }


def _normalize_search_records(candidate_id: str, provider: str, query: SearchQuery, records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for record in records:
        url = str(record.get("url") or record.get("link") or "")
        source_name = source_name_for_url(url, "Web search")
        source_family = source_family_for_url(url, "general_web")
        evidence_type = _infer_search_evidence_type(query, record, source_family)
        normalized.append({
            "candidate_id": candidate_id,
            "source_name": source_name,
            "source_family": source_family,
            "provider": provider,
            "query": query.query,
            "url": _sanitize_url(url),
            "title": str(record.get("title", "")),
            "snippet": str(record.get("snippet") or record.get("notes") or ""),
            "retrieved_at": utc_now(),
            "entity_searched": query.entity_searched,
            "uei_searched": query.uei_searched,
            "piid_searched": query.piid_searched,
            "evidence_type": evidence_type,
            "supports_benign_explanation": evidence_type in {"confirmed_operational_footprint", "confirmed_prior_work", "benign_explanation"},
            "supports_contradiction": evidence_type == "public_record_contradiction",
            "supports_gap": evidence_type == "public_record_gap",
            "confidence": "medium" if source_family != "general_web" and record.get("matched", True) else "low",
            "limitation": "Search-result lead; source document should be reviewed before analyst reliance.",
            "status": str(record.get("status", "")),
            "matched": bool(record.get("matched", False)),
            "provider_status": _record_provider_status(record),
            "error_category": _record_error_category(provider, record),
        })
    return normalized


def _search_item(item: dict[str, Any], status: str, error: str) -> dict[str, Any]:
    return {
        "url": item.get("link", ""),
        "title": item.get("title", ""),
        "snippet": item.get("snippet", ""),
        "status": status,
        "matched": status == "checked",
        "notes": error,
    }


def _no_match(query: str, status: str, error: str) -> dict[str, Any]:
    return {"query": query, "url": "", "title": "", "snippet": "", "status": status, "matched": False, "notes": error or "No result returned."}


def _map_evidence_type(record: dict[str, Any]) -> str:
    status = str(record.get("status", ""))
    if status.startswith(("offline_", "not_checked_", "skipped_")):
        return "source_unavailable"
    source_name = str(record.get("source_name", ""))
    raw_type = str(record.get("evidence_type", ""))
    matched = bool(record.get("matched", False))
    if status == "no_data" and source_name == "SAM.gov":
        return "public_record_gap"
    if not matched and raw_type == "no_match":
        return "public_record_gap"
    if source_name == "USASpending" and matched and str(record.get("evidence_type", "")) == "local_csv_candidate_record":
        return "confirmed_subaward_record"
    if source_name == "USASpending" and matched and "subaward" in str(record.get("evidence_role", "")):
        return "confirmed_subaward_record"
    if source_name == "USASpending" and matched:
        return "confirmed_award_record"
    if source_name == "SAM.gov" and matched:
        return "confirmed_sam_entity"
    if raw_type in {"request_error", "missing_api_key"}:
        return "source_unavailable"
    return "confirmed_prior_work" if matched else "public_record_gap"


def _infer_search_evidence_type(query: SearchQuery, record: dict[str, Any], source_family: str) -> str:
    if str(record.get("status", "")) != "checked":
        return "source_unavailable"
    if query.category == "negative_search" and not record.get("matched", False):
        return "negative_search"
    if not record.get("matched", False):
        return "public_record_gap"
    text = f"{query.query} {record.get('title', '')} {record.get('snippet', '')}".lower()
    if query.category == "government_oversight":
        if source_family == "legal_public_proceedings":
            return "confirmed_legal_record"
        return "confirmed_oversight_record"
    if any(term in text for term in ["j&a", "justification", "sole source", "limited competition", "protest", "solicitation", "notice"]):
        return "confirmed_j_and_a_or_notice"
    if any(term in text for term in ["uei", "sam.gov", "opencorporates", "registration"]):
        return "confirmed_entity_registration"
    if query.category == "capability_footprint":
        return "confirmed_operational_footprint"
    if query.category == "relationship_corroboration":
        return "confirmed_prior_work"
    if query.category == "negative_search":
        return "confirmed_prior_work"
    return "confirmed_prior_work"


def _source_unavailable(candidate_id: str, source_name: str, family: str, provider: str, limitation: str) -> dict[str, Any]:
    return {
        "candidate_id": candidate_id,
        "source_name": source_name,
        "source_family": family,
        "provider": provider,
        "query": "",
        "url": "",
        "title": "",
        "snippet": "",
        "retrieved_at": utc_now(),
        "entity_searched": "",
        "uei_searched": "",
        "piid_searched": "",
        "evidence_type": "source_unavailable",
        "supports_benign_explanation": False,
        "supports_contradiction": False,
        "supports_gap": True,
        "confidence": "none",
        "limitation": limitation,
        "status": "not_checked_unavailable",
        "matched": False,
        "provider_status": "not_configured",
        "error_category": "missing_credentials_or_live_mode_disabled",
    }


def _negative_evidence(candidate_id: str, query: SearchQuery, row: dict[str, Any]) -> dict[str, Any]:
    return {
        "candidate_id": candidate_id,
        "source_name": "Negative search log",
        "source_family": "negative_search_coverage",
        "provider": row["provider"],
        "query": query.query,
        "url": "",
        "title": query.negative_description,
        "snippet": row["what_was_not_found"],
        "retrieved_at": row["timestamp"],
        "entity_searched": query.entity_searched,
        "uei_searched": query.uei_searched,
        "piid_searched": query.piid_searched,
        "evidence_type": "negative_search",
        "supports_benign_explanation": False,
        "supports_contradiction": False,
        "supports_gap": True,
        "confidence": "none",
        "limitation": row["limitation"],
        "status": "logged",
        "matched": False,
    }


def _initial_coverage(candidate_id: str) -> dict[str, Any]:
    return {
        "candidate_id": candidate_id,
        "google_cse_attempted": False,
        "google_cse_success": False,
        "serpapi_attempted": False,
        "serpapi_success": False,
        "sam_api_attempted": False,
        "sam_api_success": False,
        "usaspending_attempted": False,
        "usaspending_success": False,
        "negative_searches_attempted": False,
        "negative_searches_success": False,
        "amount_reconciliation_attempted": False,
        "amount_reconciliation_success": False,
        "live_web_provider_success": False,
        "primary_live_web_provider": "",
        "google_cse_provider_status": "",
        "google_cse_error_category": "",
        "google_cse_required_for_strict_mode": False,
        "serpapi_provider_status": "",
        "serpapi_error_category": "",
        "serpapi_required_for_strict_mode": False,
        "sam_api_provider_status": "",
        "sam_api_error_category": "",
        "sam_api_required_for_strict_mode": True,
        "usaspending_provider_status": "",
        "usaspending_error_category": "",
        "usaspending_required_for_strict_mode": True,
        "web_source_coverage_complete": False,
        "required_source_coverage_complete": False,
        "coverage_limitations": "",
    }


def _mark_direct_coverage(coverage: dict[str, Any], records: list[dict[str, Any]], *, live: bool) -> None:
    coverage["sam_api_attempted"] = live and bool(os.getenv("SAM_API_KEY", "").strip())
    coverage["usaspending_attempted"] = live
    coverage["sam_api_success"] = any(_successful_provider_record(r, "sam_api") for r in records)
    coverage["usaspending_success"] = any(_successful_provider_record(r, "usaspending_api") or _successful_provider_record(r, "local_csv") for r in records)
    coverage["sam_api_provider_status"] = "available" if coverage["sam_api_success"] else "unavailable"
    coverage["usaspending_provider_status"] = "available" if coverage["usaspending_success"] else "unavailable"
    coverage["amount_reconciliation_attempted"] = True
    coverage["amount_reconciliation_success"] = _amount_reconciliation_success(records)


def _successful_provider_record(record: dict[str, Any], provider: str) -> bool:
    if record.get("provider") != provider:
        return False
    status = str(record.get("status", ""))
    return status in {"checked", "no_data"} or (record.get("matched") and not status.startswith(("offline_", "not_checked_", "skipped_")))


def _finalize_coverage(coverage: dict[str, Any]) -> None:
    missing = []
    web_success = bool(coverage.get("serpapi_success"))
    coverage["live_web_provider_success"] = web_success
    coverage["primary_live_web_provider"] = "serpapi" if coverage.get("serpapi_success") else ""
    for key in ["serpapi", "sam_api", "usaspending", "amount_reconciliation"]:
        if not coverage.get(f"{key}_attempted") or not coverage.get(f"{key}_success"):
            missing.append(key)
    coverage["web_source_coverage_complete"] = web_success
    coverage["required_source_coverage_complete"] = not missing and web_success
    coverage["coverage_limitations"] = "; ".join(missing)


def _set_google_cse_status(coverage: dict[str, Any], evidence: list[dict[str, Any]]) -> None:
    google_records = [r for r in evidence if r.get("provider") == "google_cse"]
    if coverage.get("google_cse_success"):
        coverage["google_cse_provider_status"] = "available"
        coverage["google_cse_error_category"] = ""
    elif any(_is_google_cse_vendor_restriction(r) for r in google_records):
        coverage["google_cse_provider_status"] = GOOGLE_CSE_VENDOR_RESTRICTION_STATUS
        coverage["google_cse_error_category"] = GOOGLE_CSE_VENDOR_RESTRICTION_ERROR_CATEGORY
        for record in google_records:
            if _is_google_cse_vendor_restriction(record):
                record["provider_status"] = GOOGLE_CSE_VENDOR_RESTRICTION_STATUS
                record["error_category"] = GOOGLE_CSE_VENDOR_RESTRICTION_ERROR_CATEGORY
                record["evidence_type"] = "source_unavailable"
                record["supports_gap"] = False
    else:
        coverage["google_cse_provider_status"] = "unavailable"
        coverage["google_cse_error_category"] = "request_failed"


def _set_standard_provider_status(coverage: dict[str, Any], evidence: list[dict[str, Any]], provider: str) -> None:
    coverage[f"{provider}_provider_status"] = "available" if coverage.get(f"{provider}_success") else "unavailable"
    coverage[f"{provider}_error_category"] = "" if coverage.get(f"{provider}_success") else "request_failed"


def _record_provider_status(record: dict[str, Any]) -> str:
    status = str(record.get("status", ""))
    if status in {"checked", "no_data"}:
        return "available"
    if status.startswith(("offline_", "not_checked_", "skipped_")):
        return "not_checked"
    return "unavailable"


def _record_error_category(provider: str, record: dict[str, Any]) -> str:
    if provider == "google_cse" and _is_google_cse_vendor_restriction(record):
        return GOOGLE_CSE_VENDOR_RESTRICTION_ERROR_CATEGORY
    status = str(record.get("status", ""))
    if status in {"checked", "no_data"}:
        return ""
    if status.startswith("http_error_"):
        return "http_error"
    if status.startswith(("offline_", "not_checked_", "skipped_")):
        return "not_checked"
    return "request_failed"


def _is_google_cse_vendor_restriction(record: dict[str, Any]) -> bool:
    blob = f"{record.get('status', '')} {record.get('snippet', '')} {record.get('limitation', '')} {record.get('notes', '')}".lower()
    return "http_error_403" in blob and GOOGLE_CSE_VENDOR_RESTRICTION_TEXT.lower() in blob


def _negative_rows_from_checked_no_results(
    evidence: list[dict[str, Any]],
    queries: list[SearchQuery],
    run_id: str,
) -> list[dict[str, Any]]:
    descriptions = {q.query: q for q in queries if q.category == "negative_search"}
    rows: list[dict[str, Any]] = []
    for record in evidence:
        if record.get("evidence_type") != "negative_search" or record.get("status") != "checked" or record.get("matched"):
            continue
        query = descriptions.get(str(record.get("query", "")))
        if not query:
            continue
        rows.append({
            "candidate_id": str(record.get("candidate_id", "")),
            "query": query.query,
            "provider": str(record.get("provider", "")),
            "source_domain": "live web search",
            "timestamp": str(record.get("retrieved_at") or utc_now()),
            "run_id": run_id,
            "entity_searched": query.entity_searched,
            "uei_searched": query.uei_searched,
            "piid_searched": query.piid_searched,
            "what_was_not_found": query.negative_description,
            "why_it_matters": "Documents a checked no-result for a public-record gap; it is not treated as proof of absence.",
            "limitation": "Search results depend on public indexing, provider availability, and query formulation.",
        })
    return rows


def _amount_reconciliation_success(records: list[dict[str, Any]]) -> bool:
    for record in records:
        if record.get("provider") == "local_csv" and record.get("status") == "checked":
            return True
    return False


def _sanitize_url(url: str) -> str:
    if not url:
        return ""
    parsed = urlparse(url)
    params = []
    for key, value in parse_qsl(parsed.query, keep_blank_values=True):
        if key.lower() in {"key", "api_key"}:
            params.append((key, "[redacted]"))
        else:
            params.append((key, value))
    sanitized = urlunparse(parsed._replace(query=urlencode(params)))
    for value in provider_configuration().keys():
        secret = os.getenv(value, "").strip()
        if secret:
            sanitized = sanitized.replace(secret, "[redacted]")
    return sanitized


def _first(row: dict[str, Any], *keys: str) -> str:
    lower = {str(k).lower(): k for k in row.keys()}
    for key in keys:
        actual = lower.get(key.lower())
        if actual is not None:
            value = str(row.get(actual, "") or "").strip()
            if value and value.lower() not in {"nan", "none", "null", "<na>"}:
                return value
    return ""


# ---------------------------------------------------------------------------
# Ardent-profile live-deferred signal resolution
# ---------------------------------------------------------------------------

# Common CMRA / mailbox chain names. Presence in a search-result snippet
# warrants flagging the address as a CMRA / mailbox candidate for manual review
# — NOT as a confirmed finding.
CMRA_CHAIN_TERMS = (
    "ups store",
    "the ups store",
    "pmb",
    "mailbox etc",
    "mailboxes etc",
    "postal annex",
    "regus",
    "wework",
    "spaces",
    "iposta",
    "mail boxes etc",
)


def _ardent_evidence_skeleton(
    candidate_id: str,
    signal_name: str,
    source_name: str,
    source_family: str,
    provider: str,
    status: str,
    matched: bool,
    confidence: str,
    evidence_type: str,
    title: str,
    snippet: str,
    url: str = "",
    *,
    supports_gap: bool = False,
    supports_contradiction: bool = False,
    supports_benign: bool = False,
    limitation: str = "Public-source live-check lead; analyst review required before reliance.",
) -> dict[str, Any]:
    return {
        "candidate_id": candidate_id,
        "source_name": source_name,
        "source_family": source_family,
        "provider": provider,
        "query": signal_name,
        "url": _sanitize_url(url),
        "title": title,
        "snippet": snippet,
        "retrieved_at": utc_now(),
        "entity_searched": "",
        "uei_searched": "",
        "piid_searched": "",
        "evidence_type": evidence_type,
        "supports_benign_explanation": supports_benign,
        "supports_contradiction": supports_contradiction,
        "supports_gap": supports_gap,
        "confidence": confidence,
        "limitation": limitation,
        "status": status,
        "matched": matched,
        "provider_status": "available" if status == "checked" else "not_checked",
        "error_category": "" if status == "checked" else "not_checked",
        "ardent_signal": signal_name,
    }


def _serpapi_collect_items(query: str) -> tuple[list[dict[str, Any]], str, str]:
    """Run a SerpAPI search and return (items, status, error)."""
    if not os.getenv("SERPAPI_API_KEY", "").strip():
        return [], "not_checked_missing_api_key", "SERPAPI_API_KEY not configured"
    url = build_url("https://serpapi.com/search.json", {
        "engine": "google",
        "q": query,
        "api_key": os.getenv("SERPAPI_API_KEY", ""),
        "num": 5,
    })
    status, payload, error = get_json(url, timeout=5)
    items = payload.get("organic_results", []) if isinstance(payload, dict) else []
    return items, status, error


def _sam_entity_lookup(uei: str) -> tuple[str, dict[str, Any], str, str]:
    """SAM.gov entity lookup by UEI. Returns (status, entity_dict, url, error)."""
    if not os.getenv("SAM_API_KEY", "").strip():
        return "not_checked_missing_api_key", {}, "", "SAM_API_KEY not configured"
    if not uei:
        return "not_checked_missing_query", {}, "", "UEI not present on candidate"
    url = build_url(
        "https://api.sam.gov/entity-information/v3/entities",
        {"api_key": os.getenv("SAM_API_KEY", ""), "ueiSAM": uei, "includeSections": "entityRegistration"},
    )
    status, payload, error = get_json(url, timeout=5)
    items = payload.get("entityData", []) if isinstance(payload, dict) else []
    entity = items[0] if items else {}
    return status, entity, url, error


def _usaspending_recipient_count(uei: str) -> tuple[str, int, str]:
    """Lightweight USASpending recipient award count probe; returns (status, count, error)."""
    if not uei:
        return "not_checked_missing_query", 0, "UEI not present on candidate"
    try:
        from src.clients import usaspending  # type: ignore
        records = usaspending.search_award_or_recipient(uei=uei, offline=False)
    except Exception as exc:  # pragma: no cover - network failure path
        return "request_error", 0, str(exc)
    matched = [r for r in records if r.get("matched")]
    if not matched and any(r.get("status") in {"checked", "no_data"} for r in records):
        return "checked", 0, ""
    if not matched:
        # Treat as request error so we don't infer "no prior subaward".
        return records[0].get("status", "request_error"), 0, records[0].get("notes", "")
    return "checked", len(matched), ""


def _resolve_signal_a2(candidate_id: str, signal: str, candidate: dict[str, Any]) -> dict[str, Any]:
    """A2: no prior subaward history (FFATA). Probe USASpending recipient lookup."""
    uei = _first(candidate, "prime_uei", "recipient_uei")
    status, count, error = _usaspending_recipient_count(uei)
    if status == "checked":
        if count == 0:
            return _ardent_evidence_skeleton(
                candidate_id, signal, "USASpending", "core_federal_spending_procurement", "usaspending_api",
                "checked", True, "medium", "public_record_gap",
                title=f"No USASpending recipient awards found for UEI {uei}",
                snippet="USASpending recipient search returned no matched records for the vendor UEI; FFATA subaward filings remain to be confirmed.",
                supports_gap=True,
            )
        return _ardent_evidence_skeleton(
            candidate_id, signal, "USASpending", "core_federal_spending_procurement", "usaspending_api",
            "checked", True, "medium", "confirmed_award_record",
            title=f"USASpending shows {count} matched record(s) for UEI {uei}",
            snippet=f"USASpending recipient search returned {count} matched record(s); analyst should review whether subaward history is present.",
        )
    return _ardent_evidence_skeleton(
        candidate_id, signal, "USASpending", "core_federal_spending_procurement", "usaspending_api",
        status, False, "none", "source_unavailable",
        title="USASpending FFATA probe unavailable",
        snippet=error or "USASpending FFATA probe could not be completed for this candidate.",
        supports_gap=False,
    )


def _resolve_signal_a3(candidate_id: str, signal: str, candidate: dict[str, Any]) -> dict[str, Any]:
    """A3: operational footprint. SerpAPI search for site:linkedin.com / official site."""
    name = _first(candidate, "prime_name", "recipient_name")
    if not name:
        return _ardent_evidence_skeleton(
            candidate_id, signal, "SerpAPI", "entity_operational_footprint", "serpapi",
            "not_checked_missing_query", False, "none", "source_unavailable",
            title="Vendor name missing", snippet="Cannot probe operational footprint without a vendor name.",
        )
    query = f'"{name}" site:linkedin.com OR official website'
    items, status, error = _serpapi_collect_items(query)
    if status != "checked":
        return _ardent_evidence_skeleton(
            candidate_id, signal, "SerpAPI", "entity_operational_footprint", "serpapi",
            status, False, "none", "source_unavailable",
            title="SerpAPI operational-footprint probe unavailable",
            snippet=error or "SerpAPI was unable to complete the operational-footprint probe.",
        )
    if items:
        top = items[0]
        return _ardent_evidence_skeleton(
            candidate_id, signal, "SerpAPI", "entity_operational_footprint", "serpapi",
            "checked", True, "low", "confirmed_operational_footprint",
            title=str(top.get("title") or "Operational-footprint search hit"),
            snippet=str(top.get("snippet") or "Search returned a vendor-related result."),
            url=str(top.get("link") or ""),
            supports_benign=True,
        )
    # No results — record as not_found_in_public_search, NOT negative evidence.
    return _ardent_evidence_skeleton(
        candidate_id, signal, "SerpAPI", "entity_operational_footprint", "serpapi",
        "checked", False, "none", "negative_search",
        title="not_found_in_public_search",
        snippet=f"SerpAPI returned no operational-footprint hits for {name}. Absence is not proof.",
        supports_gap=False,
    )


def _resolve_signal_a4(candidate_id: str, signal: str, candidate: dict[str, Any]) -> dict[str, Any]:
    """A4: address property / CMRA flag. SerpAPI search for the address string."""
    address_parts = [
        _first(candidate, "recipient_address_line_1"),
        _first(candidate, "recipient_address_line_2"),
        _first(candidate, "recipient_city_name"),
        _first(candidate, "recipient_state_code"),
    ]
    address = " ".join(part for part in address_parts if part)
    if not address.strip():
        return _ardent_evidence_skeleton(
            candidate_id, signal, "SerpAPI", "entity_operational_footprint", "serpapi",
            "not_checked_missing_query", False, "none", "source_unavailable",
            title="Address missing", snippet="Cannot probe address / CMRA without an address.",
        )
    query = f'"{address}"'
    items, status, error = _serpapi_collect_items(query)
    if status != "checked":
        return _ardent_evidence_skeleton(
            candidate_id, signal, "SerpAPI", "entity_operational_footprint", "serpapi",
            status, False, "none", "source_unavailable",
            title="SerpAPI address probe unavailable",
            snippet=error or "SerpAPI was unable to complete the address / CMRA probe.",
        )
    snippets = " ".join((item.get("snippet") or "") + " " + (item.get("title") or "") for item in items[:5]).lower()
    cmra_hits = [term for term in CMRA_CHAIN_TERMS if term in snippets]
    if cmra_hits:
        return _ardent_evidence_skeleton(
            candidate_id, signal, "SerpAPI", "entity_operational_footprint", "serpapi",
            "checked", True, "low", "public_record_gap",
            title=f"Address may match CMRA / mailbox chain: {', '.join(sorted(set(cmra_hits)))}",
            snippet=f"Search-result snippets for the registered address contain CMRA chain term(s) {sorted(set(cmra_hits))}. Manual address-property verification required; presence of a chain term is a triage flag, not a finding.",
            supports_gap=True,
        )
    return _ardent_evidence_skeleton(
        candidate_id, signal, "SerpAPI", "entity_operational_footprint", "serpapi",
        "checked", bool(items), "low", "negative_search" if not items else "confirmed_operational_footprint",
        title="Address search complete; no CMRA chain term detected",
        snippet="No CMRA / mailbox chain term detected in returned snippets. Absence is not proof.",
        supports_gap=False,
    )


def _resolve_signal_a5(candidate_id: str, signal: str, candidate: dict[str, Any]) -> dict[str, Any]:
    """A5: SAM vs SOS mismatch. SAM entity lookup; flag needs_manual_sos_comparison if no SOS provider."""
    uei = _first(candidate, "prime_uei", "recipient_uei")
    status, entity, url, error = _sam_entity_lookup(uei)
    if status != "checked":
        return _ardent_evidence_skeleton(
            candidate_id, signal, "SAM.gov", "core_federal_spending_procurement", "sam_api",
            status, False, "none", "source_unavailable",
            title="SAM.gov lookup unavailable for SAM-vs-SOS check",
            snippet=error or "SAM.gov entity lookup could not be completed.",
            url=url,
        )
    registration = entity.get("entityRegistration", {}) if isinstance(entity, dict) else {}
    legal_name = registration.get("legalBusinessName") or entity.get("legalBusinessName", "")
    entity_structure = registration.get("entityStructureDesc") or registration.get("entityStructure") or ""
    state = registration.get("stateOfIncorporationCode") or registration.get("stateOfIncorporation") or ""
    if not entity:
        return _ardent_evidence_skeleton(
            candidate_id, signal, "SAM.gov", "core_federal_spending_procurement", "sam_api",
            "checked", False, "none", "public_record_gap",
            title="No SAM.gov entity record for UEI",
            snippet=f"SAM.gov returned no entity record for UEI {uei}; cannot compare to state SOS.",
            url=url,
            supports_gap=True,
        )
    return _ardent_evidence_skeleton(
        candidate_id, signal, "SAM.gov", "core_federal_spending_procurement", "sam_api",
        "checked", True, "medium", "confirmed_entity_registration",
        title=f"SAM.gov: {legal_name} — entity_structure={entity_structure}, state={state}",
        snippet=(
            f"SAM.gov entity_structure={entity_structure!r}, state_of_incorporation={state!r}. "
            "No automated state-SOS provider is wired; flagged needs_manual_sos_comparison."
        ),
        url=url,
        limitation="needs_manual_sos_comparison: SOS provider not wired; compare to the state Secretary of State manually.",
    )


def _resolve_signal_b5(candidate_id: str, signal: str, candidate: dict[str, Any]) -> dict[str, Any]:
    """B5: ratification overlap. USASpending recipient probe for sister PIIDs."""
    uei = _first(candidate, "prime_uei", "recipient_uei")
    status, count, error = _usaspending_recipient_count(uei)
    if status != "checked":
        return _ardent_evidence_skeleton(
            candidate_id, signal, "USASpending", "core_federal_spending_procurement", "usaspending_api",
            status, False, "none", "source_unavailable",
            title="USASpending sister-PIID probe unavailable",
            snippet=error or "Sister-PIID lookup could not be completed.",
        )
    if count >= 2:
        return _ardent_evidence_skeleton(
            candidate_id, signal, "USASpending", "core_federal_spending_procurement", "usaspending_api",
            "checked", True, "low", "confirmed_award_record",
            title=f"USASpending shows {count} sibling award record(s)",
            snippet=f"USASpending recipient search returned {count} matched records for this vendor; analyst should inspect overlap and ratification-type modifications.",
            limitation="Ratification timing/overlap requires manual review of award-modification records.",
        )
    return _ardent_evidence_skeleton(
        candidate_id, signal, "USASpending", "core_federal_spending_procurement", "usaspending_api",
        "checked", False, "low", "negative_search",
        title="No USASpending sibling awards detected for vendor UEI",
        snippet="USASpending returned fewer than 2 matched records; ratification overlap not corroborated. Absence is not proof.",
    )


def _resolve_signal_c2(candidate_id: str, signal: str, candidate: dict[str, Any]) -> dict[str, Any]:
    """C2: parallel award to established contractor. SerpAPI proxy."""
    name = _first(candidate, "prime_name", "recipient_name")
    naics = _first(candidate, "naics_code")
    sub_agency = _first(candidate, "awarding_sub_agency", "dhs_component")
    if not (naics or sub_agency):
        return _ardent_evidence_skeleton(
            candidate_id, signal, "SerpAPI", "general_web", "serpapi",
            "not_checked_missing_query", False, "none", "source_unavailable",
            title="NAICS/sub-agency missing for parallel-award probe",
            snippet="Cannot probe parallel awards without NAICS or sub-agency context.",
        )
    query = f'"{sub_agency}" NAICS {naics} contractor award'
    items, status, error = _serpapi_collect_items(query)
    if status != "checked":
        return _ardent_evidence_skeleton(
            candidate_id, signal, "SerpAPI", "general_web", "serpapi",
            status, False, "none", "source_unavailable",
            title="SerpAPI parallel-award probe unavailable",
            snippet=error or "SerpAPI was unable to complete the parallel-award probe.",
        )
    if items:
        top = items[0]
        return _ardent_evidence_skeleton(
            candidate_id, signal, "SerpAPI", "govcon_market_intelligence", "serpapi",
            "checked", True, "low", "confirmed_prior_work",
            title=str(top.get("title") or "Parallel-award search hit"),
            snippet=str(top.get("snippet") or "Search returned an adjacent-NAICS / sub-agency contractor reference."),
            url=str(top.get("link") or ""),
            limitation="Parallel-award detection requires analyst confirmation that the hit identifies an established contractor for the same scope.",
        )
    return _ardent_evidence_skeleton(
        candidate_id, signal, "SerpAPI", "general_web", "serpapi",
        "checked", False, "none", "negative_search",
        title="No parallel-award hits",
        snippet="SerpAPI returned no parallel-award hits. Absence is not proof.",
    )


def _resolve_signal_d1(candidate_id: str, signal: str, candidate: dict[str, Any]) -> dict[str, Any]:
    """D1: J&A document existence. SerpAPI probe for J&A / Justification and Approval + PIID."""
    piid = _first(candidate, "matched_prime_piid", "piid", "amount_at_issue_piid")
    if not piid:
        return _ardent_evidence_skeleton(
            candidate_id, signal, "SerpAPI", "core_federal_spending_procurement", "serpapi",
            "not_checked_missing_query", False, "none", "source_unavailable",
            title="PIID missing for J&A probe",
            snippet="Cannot probe J&A document existence without a PIID.",
        )
    query = f'"J&A" OR "Justification and Approval" "{piid}"'
    items, status, error = _serpapi_collect_items(query)
    if status != "checked":
        return _ardent_evidence_skeleton(
            candidate_id, signal, "SerpAPI", "core_federal_spending_procurement", "serpapi",
            status, False, "none", "source_unavailable",
            title="SerpAPI J&A probe unavailable",
            snippet=error or "SerpAPI was unable to complete the J&A document probe.",
        )
    if items:
        top = items[0]
        return _ardent_evidence_skeleton(
            candidate_id, signal, "SerpAPI", "core_federal_spending_procurement", "serpapi",
            "checked", True, "medium", "confirmed_j_and_a_or_notice",
            title=str(top.get("title") or "Possible J&A / Justification reference"),
            snippet=str(top.get("snippet") or "Search returned a reference to J&A or Justification and Approval for this PIID."),
            url=str(top.get("link") or ""),
            limitation="J&A signature integrity itself remains a manual review item; this evidence only documents possible existence.",
        )
    return _ardent_evidence_skeleton(
        candidate_id, signal, "SerpAPI", "core_federal_spending_procurement", "serpapi",
        "checked", False, "low", "public_record_gap",
        title="No public J&A document located",
        snippet=f"SerpAPI returned no public J&A / Justification and Approval reference for PIID {piid}.",
        supports_gap=True,
    )


# Map of signal name -> resolver function.
ARDENT_SIGNAL_RESOLVERS: dict[str, Callable[[str, str, dict[str, Any]], dict[str, Any]]] = {
    "A2_no_prior_subaward_history_needs_live_check": _resolve_signal_a2,
    "A3_no_operational_footprint_needs_live_check": _resolve_signal_a3,
    "A4_address_property_or_cmra_needs_live_check": _resolve_signal_a4,
    "A5_sam_vs_sos_mismatch_needs_live_check": _resolve_signal_a5,
    "B5_ratification_overlap_needs_live_check": _resolve_signal_b5,
    "C2_parallel_award_to_established_contractor_needs_live_check": _resolve_signal_c2,
    "D1_ja_signature_integrity_needs_live_check": _resolve_signal_d1,
}


def resolve_ardent_live_signals(
    candidates: list[dict[str, Any]],
    *,
    run_id: str = "",
) -> list[dict[str, Any]]:
    """For each candidate whose Ardent live-deferred signals are lit, query the
    appropriate public provider and emit canonical evidence rows. Reuses the
    existing SerpAPI / SAM.gov / USASpending providers — no duplicate clients.

    Only candidates of candidate_type='prime_award_profile' are processed.
    """
    out: list[dict[str, Any]] = []
    for candidate in candidates:
        ctype = _first(candidate, "candidate_type").lower()
        if ctype != "prime_award_profile":
            continue
        candidate_id = _first(candidate, "candidate_id") or "candidate"
        for signal, resolver in ARDENT_SIGNAL_RESOLVERS.items():
            value = candidate.get(signal)
            if not str(value).strip().lower() in {"true", "1", "yes", "y", "t"}:
                continue
            try:
                record = resolver(candidate_id, signal, candidate)
            except Exception as exc:  # defensive — never crash the pipeline on a single signal
                record = _ardent_evidence_skeleton(
                    candidate_id, signal, "ardent-live", "core_federal_spending_procurement", "ardent_live",
                    "request_error", False, "none", "source_unavailable",
                    title=f"Ardent live signal resolver error for {signal}",
                    snippet=str(exc),
                )
            record.setdefault("ardent_signal", signal)
            out.append(record)
    return out


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, default=str) + "\n")
