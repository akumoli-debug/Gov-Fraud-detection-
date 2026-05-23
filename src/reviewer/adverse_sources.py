"""Official adverse-source query packs and local evidence ingestion."""

from __future__ import annotations

import csv
import re
import json
from html import unescape
from pathlib import Path
from typing import Any, Iterable

from src.clients.common import build_url, get_text, utc_now


ADVERSE_QUERY_TERMS = [
    '"Department of Homeland Security" "False Claims Act" contractor',
    '"DHS" "False Claims Act" contractor',
    '"DHS" "overbilling" contractor',
    '"DHS" "false invoices" contractor',
    '"DHS" "small business" "False Claims Act"',
    '"DHS" "8(a)" "False Claims Act"',
    '"DHS" "SDVOSB" "False Claims Act"',
    '"DHS" "WOSB" "False Claims Act"',
    '"DHS" "procurement integrity" contractor',
    '"DHS OIG" contractor "contract"',
    'site:justice.gov "Department of Homeland Security" "False Claims Act"',
    'site:oig.dhs.gov contractor contract',
    'site:gao.gov DHS contractor protest',
    'site:courtlistener.com "Department of Homeland Security" contractor',
]


OFFICIAL_QUERY_ENDPOINTS = {
    "DOJ": "https://www.justice.gov/search",
    "DHS OIG": "https://www.oig.dhs.gov/search",
    "Oversight.gov": "https://www.oversight.gov/search",
    "GAO": "https://www.gao.gov/search",
    "CourtListener": "https://www.courtlistener.com/",
    "Federal Register": "https://www.federalregister.gov/documents/search",
}


ADVERSE_KEYWORDS = (
    "false claims act",
    "settlement",
    "settled",
    "allegation",
    "alleged",
    "overbilling",
    "false invoices",
    "procurement integrity",
    "bid protest",
    "eligibility decision",
)

EXCLUSION_ACTION_PHRASES = (
    "has been suspended",
    "has been debarred",
    "has been excluded",
    "is suspended",
    "is debarred",
    "is excluded",
    "listed as excluded",
    "active exclusion",
)

NEGATED_HIT_PHRASES = (
    "did not identify",
    "does not show",
    "did not show",
    "did not reveal",
    "did not return",
    "not found",
    "not publicly confirmable",
    "no relevant",
    "no public",
    "no active or inactive",
    "no match",
)


def query_pack_records() -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for term in ADVERSE_QUERY_TERMS:
        for source_name, base_url in OFFICIAL_QUERY_ENDPOINTS.items():
            param = "q" if source_name in {"GAO", "Federal Register"} else "query"
            if source_name == "Oversight.gov":
                param = "search_api_fulltext"
            if source_name == "DHS OIG":
                param = "search"
            url = build_url(base_url, {param: term})
            records.append(
                {
                    "source_name": source_name,
                    "query": term,
                    "url": url,
                    "status": "query_url_generated",
                    "retrieved_at": utc_now(),
                    "notes": "Generated official-source query; source review or API connector can fill evidence.",
                }
            )
    return records


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                value = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(value, dict):
                rows.append(value)
    return rows


def _list_value(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    text = str(value or "").strip()
    if not text:
        return []
    return [part.strip() for part in re.split(r"[;|]", text) if part.strip()]


def normalize_adverse_record(raw: dict[str, Any], *, default_source: str = "manual") -> dict[str, Any]:
    source_url = str(raw.get("source_url") or raw.get("url") or "").strip()
    source_name = str(raw.get("source_name") or raw.get("source_type") or default_source).strip()
    linkage = raw.get("linkage_fields") if isinstance(raw.get("linkage_fields"), dict) else {}
    summary = str(
        raw.get("summary")
        or raw.get("public_record_summary")
        or raw.get("finding")
        or raw.get("snippet")
        or raw.get("adverse_summary")
        or raw.get("adverse_summary_hint")
        or ""
    ).strip()
    return {
        "entity_name": str(raw.get("entity_name") or raw.get("prime_name") or raw.get("recipient_name") or "").strip(),
        "case_slug": str(raw.get("case_slug") or "").strip(),
        "aliases": _list_value(raw.get("aliases")),
        "owners_or_executives": _list_value(raw.get("owners_or_executives") or raw.get("owners")),
        "uei": str(raw.get("uei") or raw.get("recipient_uei") or "").strip(),
        "cage": str(raw.get("cage") or raw.get("recipient_cage") or "").strip(),
        "address": str(raw.get("address") or "").strip(),
        "piid": str(raw.get("piid") or linkage.get("piid") or raw.get("award_id") or raw.get("contract_number") or "").strip(),
        "dhs_component": str(raw.get("dhs_component") or raw.get("dhs_component_hint") or linkage.get("DHS component") or linkage.get("dhs_component") or raw.get("component") or "").strip(),
        "contract_name": str(raw.get("contract_name") or linkage.get("contract_name") or "").strip(),
        "award_description_keywords": _list_value(raw.get("award_description_keywords") or linkage.get("award_description_keywords")),
        "amount_hint": str(raw.get("amount_hint") or "").strip(),
        "source_name": source_name,
        "source_type": str(raw.get("source_type") or source_name).strip(),
        "source_quality": str(raw.get("source_quality") or "official").strip(),
        "source_url": source_url,
        "source_date": str(raw.get("source_date") or raw.get("date") or "").strip(),
        "adverse_source_type": str(raw.get("adverse_source_type") or raw.get("adverse_type") or raw.get("claim_type") or "official_adverse_public_record").strip(),
        "summary": summary,
        "official_status": str(raw.get("official_status") or "").strip(),
        "fetch_status": str(raw.get("fetch_status") or "").strip(),
        "is_adverse": raw.get("is_adverse", True),
        "official_public_contradiction": raw.get("official_public_contradiction", False),
        "source_status": str(raw.get("source_status") or raw.get("status") or "provided").strip(),
        "retrieved_at": str(raw.get("retrieved_at") or utc_now()),
        "confidence_notes": str(raw.get("confidence_notes") or "").strip(),
    }


def load_manual_adverse_evidence(path: Path | None) -> list[dict[str, Any]]:
    if not path:
        return []
    return [normalize_adverse_record(row, default_source="manual_adverse_evidence") for row in load_jsonl(path)]


def _extract_title(text: str) -> str:
    match = re.search(r"<h1[^>]*>(.*?)</h1>", text, flags=re.IGNORECASE | re.DOTALL)
    if not match:
        match = re.search(r"<title[^>]*>(.*?)</title>", text, flags=re.IGNORECASE | re.DOTALL)
    if not match:
        return ""
    title = re.sub(r"<[^>]+>", " ", match.group(1))
    return re.sub(r"\s+", " ", unescape(title)).strip()


def _extract_source_date(text: str) -> str:
    plain = re.sub(r"<[^>]+>", " ", text)
    plain = re.sub(r"\s+", " ", unescape(plain))
    match = re.search(
        r"\b(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday),\s+"
        r"(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+"
        r"\d{1,2},\s+\d{4}\b",
        plain,
    )
    if match:
        return match.group(0)
    match = re.search(r"\b(?:Updated|Date Issued)\s+([A-Z][a-z]+\s+\d{1,2},\s+\d{4})\b", plain)
    return match.group(1) if match else ""


def _infer_adverse_type(text: str, fallback: str = "") -> str:
    lower = text.lower()
    if "convicted" in lower or "conviction" in lower:
        return "conviction"
    if "false claims act" in lower and "lawsuit" in lower:
        return "false_claims_act_lawsuit"
    if "false claims act" in lower and ("settlement" in lower or "settle" in lower or "resolve allegations" in lower):
        return "false_claims_act_settlement"
    if "settlement" in lower or "settle" in lower:
        return "settlement"
    if "excluded" in lower or "debar" in lower or "suspend" in lower:
        return "exclusion"
    if "protest" in lower:
        return "protest"
    if "oig" in lower and "report" in lower:
        return "oig_report"
    return fallback or "other_official_adverse_record"


def load_seed_url_file(path: Path | None, *, fetch: bool = False) -> list[dict[str, Any]]:
    if not path or not path.exists():
        return []
    records: list[dict[str, Any]] = []
    with path.open(newline="", encoding="utf-8-sig") as fh:
        for row in csv.DictReader(fh):
            text = ""
            fetch_status = "not_requested"
            title = ""
            source_date = ""
            if fetch:
                status, fetched, error = get_text(str(row.get("official_source_url") or ""))
                fetch_status = status if status else "fetch_failed"
                if fetched:
                    text = fetched
                    title = _extract_title(fetched)
                    source_date = _extract_source_date(fetched)
                elif error:
                    fetch_status = f"{fetch_status}: {error[:120]}"
            combined = " ".join([title, text, str(row.get("adverse_summary_hint") or ""), str(row.get("source_type") or "")])
            records.append(
                normalize_adverse_record(
                    {
                        "case_slug": row.get("case_slug", ""),
                        "entity_name": row.get("entity_name", ""),
                        "aliases": row.get("aliases", ""),
                        "source_url": row.get("official_source_url", ""),
                        "source_name": title or row.get("source_type", "") or "official adverse source",
                        "source_type": row.get("source_type", "") or "official adverse source",
                        "adverse_type": _infer_adverse_type(combined, row.get("source_type", "")),
                        "source_date": source_date,
                        "dhs_component_hint": row.get("dhs_component_hint", ""),
                        "amount_hint": row.get("amount_hint", ""),
                        "summary": row.get("adverse_summary_hint", ""),
                        "fetch_status": fetch_status,
                        "source_status": "fetched" if text else "seed_url_only",
                        "is_adverse": True,
                        "confidence_notes": f"Seed URL record; expected linkage mode: {row.get('expected_linkage_mode', '')}",
                    },
                    default_source="official_seed_url",
                )
            )
    return records


def load_comet_adverse_evidence(paths: Iterable[Path]) -> list[dict[str, Any]]:
    hits: list[dict[str, Any]] = []
    for path in paths:
        for record in load_jsonl(path):
            candidate = {
                "entity_name": record.get("prime_name", ""),
                "piid": record.get("piid", ""),
            }
            for item in record.get("evidence_items") or []:
                if not isinstance(item, dict):
                    continue
                finding = str(item.get("finding") or "")
                lower = finding.lower()
                claim_type = str(item.get("claim_type") or "")
                if claim_type in {"negative_search", "benign_explanation", "award_linkage"} and not item.get("is_public_contradiction"):
                    continue
                if any(phrase in lower for phrase in NEGATED_HIT_PHRASES):
                    continue
                exclusion_action = any(phrase in lower for phrase in EXCLUSION_ACTION_PHRASES)
                if claim_type == "sam_registration" and not exclusion_action and not item.get("is_public_contradiction"):
                    continue
                keyword_hit = any(k in lower for k in ADVERSE_KEYWORDS)
                is_adverse = bool(item.get("is_public_contradiction") or claim_type == "public_contradiction" or keyword_hit or exclusion_action)
                if is_adverse:
                    candidate_piid = str(record.get("piid") or "").strip()
                    item_piid = candidate_piid if candidate_piid and candidate_piid in f"{finding} {item.get('source_url', '')}" else ""
                    merged = {
                        **candidate,
                        "piid": item.get("piid") or item_piid,
                        "source_name": item.get("source_title") or "Comet evidence",
                        "source_quality": item.get("source_quality") or "uncited",
                        "source_url": item.get("source_url") or "",
                        "adverse_source_type": claim_type or "official_adverse_public_record",
                        "summary": finding,
                        "is_adverse": True,
                        "official_public_contradiction": bool(item.get("is_public_contradiction")),
                    }
                    hits.append(normalize_adverse_record(merged, default_source="Comet evidence"))
    return hits


def write_manual_template(path: Path) -> None:
    example = {
        "entity_name": "Example DHS Contractor LLC",
        "aliases": ["Example Contractor"],
        "owners_or_executives": [],
        "uei": "",
        "cage": "",
        "address": "",
        "piid": "70ABC25C00000001",
        "dhs_component": "Example DHS component",
        "source_name": "DOJ",
        "source_type": "official adverse public evidence",
        "source_quality": "official",
        "source_url": "https://www.justice.gov/example",
        "source_date": "2026-01-01",
        "adverse_source_type": "settlement_or_allegation_summary",
        "summary": "Summarize the official public allegation, finding, settlement, exclusion, protest, or decision language conservatively.",
        "is_adverse": True,
        "official_public_contradiction": False,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(example, sort_keys=True) + "\n", encoding="utf-8")
