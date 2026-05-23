"""Create a blank manual public-evidence intake template.

This workflow does not perform searches and does not create findings. It only
turns generated deep-review queries into analyst-fillable rows.
"""

from __future__ import annotations

import argparse
import csv
import re
from pathlib import Path
from typing import Any

import pandas as pd


OUTPUT_COLUMNS = [
    "candidate_id",
    "entity_name",
    "award_id",
    "amount_at_issue",
    "research_question",
    "source_type",
    "source_name",
    "source_url",
    "source_date",
    "search_performed",
    "finding_type",
    "finding_summary",
    "exact_quote_or_record_excerpt",
    "supports_suspicious_theory",
    "supports_benign_explanation",
    "contradiction_found",
    "capability_mismatch_found",
    "negative_search_documented",
    "procurement_process_issue_found",
    "reliability",
    "reviewer_notes",
]

ALLOWED_SOURCE_TYPES = [
    "usaspending",
    "sam_entity",
    "sam_contract_opportunity",
    "sam_justification_attachment",
    "ffata_subaward",
    "state_sos",
    "state_license_or_registry",
    "industry_registry",
    "company_website",
    "linkedin",
    "job_posting",
    "address_property_or_cmra",
    "court_record",
    "gao",
    "oig",
    "congressional_or_press",
    "other_public_source",
]


def _clean(value: Any) -> str:
    text = str(value or "").strip()
    return "" if text.lower() in {"nan", "none", "null"} else text


def _amount(value: Any) -> float:
    text = re.sub(r"[$,\s]", "", _clean(value))
    if not text:
        return 0.0
    try:
        return float(text)
    except ValueError:
        return 0.0


def _read_csv(path: Path) -> pd.DataFrame:
    if not path.exists():
        raise SystemExit(f"Missing required CSV: {path}")
    return pd.read_csv(path, low_memory=False)


def _entity_name(row: dict[str, Any]) -> str:
    for key in ["recipient_name", "subawardee_name", "prime_name", "entity_name"]:
        value = _clean(row.get(key))
        if value:
            return value
    return ""


def _award_id(row: dict[str, Any]) -> str:
    for key in ["award_id", "piid"]:
        value = _clean(row.get(key))
        if value:
            return value
    return ""


def _infer_source_type(query: str) -> str:
    q = query.lower()
    if "usaspending" in q:
        return "usaspending"
    if "sam.gov" in q or " sam " in q:
        return "sam_entity"
    if "justification" in q or "j&a" in q or "sole source" in q:
        return "sam_justification_attachment"
    if "contract opportunity" in q or "solicitation" in q:
        return "sam_contract_opportunity"
    if "subcontract" in q or "subaward" in q or "ffata" in q:
        return "ffata_subaward"
    if "state secretary of state" in q or "secretary of state" in q:
        return "state_sos"
    if "license" in q or "registry" in q or "registration" in q:
        return "state_license_or_registry"
    if "linkedin" in q or "employees" in q:
        return "linkedin"
    if "jobs" in q or "careers" in q or "job posting" in q:
        return "job_posting"
    if "office address" in q or "facility" in q or "address" in q:
        return "address_property_or_cmra"
    if "lawsuit" in q or "court" in q:
        return "court_record"
    if "gao" in q or "protest" in q:
        return "gao"
    if "oig" in q or "oversight" in q:
        return "oig"
    if "press" in q or "congress" in q:
        return "congressional_or_press"
    if "capability statement" in q or "company website" in q or "website" in q:
        return "company_website"
    if "dhs contract" in q:
        return "usaspending"
    if "past performance" in q:
        return "industry_registry"
    return "other_public_source"


def run(args: argparse.Namespace) -> None:
    deep = _read_csv(Path(args.deep_candidates))
    queries = _read_csv(Path(args.research_queries))

    if "candidate_id" not in deep.columns:
        raise SystemExit("--deep-candidates must include candidate_id")
    if "candidate_id" not in queries.columns or "query" not in queries.columns:
        raise SystemExit("--research-queries must include candidate_id and query")

    selected = deep.head(args.limit).to_dict(orient="records")
    candidate_ids = {_clean(row.get("candidate_id")) for row in selected if _clean(row.get("candidate_id"))}
    candidate_by_id = {_clean(row.get("candidate_id")): row for row in selected}

    scoped_queries = queries[queries["candidate_id"].astype(str).isin(candidate_ids)].copy()
    if "query_rank" in scoped_queries.columns:
        scoped_queries["query_rank_numeric"] = pd.to_numeric(scoped_queries["query_rank"], errors="coerce").fillna(999999)
        scoped_queries = scoped_queries.sort_values(["candidate_id", "query_rank_numeric"])
    else:
        scoped_queries = scoped_queries.sort_values(["candidate_id"])

    rows: list[dict[str, Any]] = []
    for query_row in scoped_queries.to_dict(orient="records"):
        cid = _clean(query_row.get("candidate_id"))
        candidate = candidate_by_id.get(cid, {})
        query = _clean(query_row.get("query"))
        rows.append(
            {
                "candidate_id": cid,
                "entity_name": _entity_name(candidate),
                "award_id": _award_id(candidate),
                "amount_at_issue": _amount(candidate.get("amount_at_issue")),
                "research_question": query,
                "source_type": _infer_source_type(query),
                "source_name": "",
                "source_url": "",
                "source_date": "",
                "search_performed": "",
                "finding_type": "",
                "finding_summary": "",
                "exact_quote_or_record_excerpt": "",
                "supports_suspicious_theory": "",
                "supports_benign_explanation": "",
                "contradiction_found": "",
                "capability_mismatch_found": "",
                "negative_search_documented": "",
                "procurement_process_issue_found": "",
                "reliability": "",
                "reviewer_notes": "",
            }
        )

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows, columns=OUTPUT_COLUMNS).to_csv(output, index=False, quoting=csv.QUOTE_MINIMAL)

    print(f"Manual evidence template rows: {len(rows)}")
    print(f"Candidates scaffolded: {len(candidate_ids)}")
    print(f"Output: {output}")
    print("Only rows later marked search_performed=True will count as manual evidence.")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Create a blank manual public-evidence intake template.")
    parser.add_argument("--deep-candidates", required=True)
    parser.add_argument("--research-queries", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--limit", type=int, default=50)
    return parser.parse_args()


if __name__ == "__main__":
    run(parse_args())
