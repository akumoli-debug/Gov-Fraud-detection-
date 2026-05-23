"""Build second-stage public-research packets for high-priority near misses.

This workflow does not perform public searches. It converts unresolved near-miss
candidates into Ardent-style research plans and labels generated searches as
queries to run, not negative-search results.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from pathlib import Path
from typing import Any

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.amount_reconciliation import reconcile_row


OUTPUT_COLUMNS = [
    "candidate_id",
    "candidate_type",
    "prime_name",
    "subawardee_name",
    "recipient_name",
    "recipient_uei",
    "prime_uei",
    "subawardee_uei",
    "award_id",
    "piid",
    "agency_name",
    "subagency_name",
    "awarding_office",
    "dhs_component",
    "amount_at_issue",
    "amount_at_issue_source",
    "amount_at_issue_basis",
    "amount_at_issue_award_key",
    "amount_at_issue_piid",
    "matched_prime_award_unique_key",
    "matched_prime_piid",
    "subaward_amount",
    "prime_award_total_for_matched_key",
    "amount_reconciliation_status",
    "amount_reconciliation_warning",
    "anomaly_score",
    "priority_score",
    "high_suspicion_score",
    "ardent_style_stack_score",
    "original_review_bucket",
    "original_gate_failure_reasons",
    "anomaly_categories",
    "anomaly_explanation",
    "deep_review_status",
    "load_bearing_claim_to_test",
    "load_bearing_claim_source",
    "public_records_needed",
    "negative_searches_to_run",
    "capability_questions",
    "procurement_process_questions",
    "benign_explanations_to_test",
    "agency_file_questions",
    "suggested_search_queries",
]

BASE_PUBLIC_RECORDS = [
    "USASpending award and recipient/subaward records",
    "SAM.gov registration and exclusion records",
    "FPDS award notice and modification history",
    "DHS component procurement notices where available",
    "company website and capability statement",
    "state secretary of state registration",
    "public litigation, OIG, oversight, and GAO protest records",
]

NEGATIVE_SEARCH_TASKS = [
    "No matching OIG/oversight record after targeted query",
    "No matching GAO bid protest after targeted query",
    "No matching public lawsuit/enforcement record after targeted query",
    "No matching capability-statement evidence for the loaded scope after targeted query",
    "No matching public staffing/jobs/office-footprint evidence after targeted query",
]


def _clean(value: Any) -> str:
    text = str(value or "").strip()
    return "" if text.lower() in {"nan", "none", "null"} else text


def _truthy(value: Any) -> bool:
    return _clean(value).lower() in {"true", "1", "yes", "y"}


def _amount(value: Any) -> float:
    text = _clean(value)
    if not text:
        return 0.0
    text = re.sub(r"[$,\s]", "", text)
    try:
        return float(text)
    except ValueError:
        return 0.0


def _first(row: dict[str, Any], *keys: str) -> str:
    lower = {str(k).lower(): k for k in row}
    for key in keys:
        actual = lower.get(key.lower())
        if actual is not None:
            value = _clean(row.get(actual))
            if value:
                return value
    return ""


def _split_values(value: Any) -> list[str]:
    text = _clean(value)
    if not text:
        return []
    return [part.strip() for part in re.split(r"[;|]\s*", text) if part.strip()]


def _unique(values: list[str], limit: int | None = None) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for value in values:
        clean = re.sub(r"\s+", " ", _clean(value))
        if not clean or clean in seen:
            continue
        seen.add(clean)
        out.append(clean)
        if limit and len(out) >= limit:
            break
    return out


def _quoted(value: str) -> str:
    return f'"{value}"'


def _read_csv(path: Path) -> pd.DataFrame:
    if not path.exists():
        raise SystemExit(f"Missing required CSV: {path}")
    return pd.read_csv(path, low_memory=False)


def _read_evidence(path: Path) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    if not path.exists():
        raise SystemExit(f"Missing required evidence JSONL: {path}")
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            record = json.loads(line)
            cid = _clean(record.get("candidate_id"))
            if cid:
                grouped.setdefault(cid, []).append(record)
    return grouped


def _row_maps(df: pd.DataFrame) -> dict[str, dict[str, Any]]:
    if "candidate_id" not in df.columns:
        return {}
    return {
        _clean(row.get("candidate_id")): dict(row)
        for row in df.to_dict(orient="records")
        if _clean(row.get("candidate_id"))
    }


def _combined_row(candidate: dict[str, Any], master: dict[str, Any], worklist: dict[str, Any]) -> dict[str, Any]:
    combined: dict[str, Any] = {}
    for row in (worklist, master, candidate):
        for key, value in row.items():
            if _clean(value):
                combined[key] = value
            elif key not in combined:
                combined[key] = value
    return combined


def _names(row: dict[str, Any]) -> tuple[str, str, str]:
    entity = _first(row, "entity_name")
    prime = _first(row, "prime_name", "prime_awardee_name", "prime_entity_name")
    sub = _first(row, "subawardee_name", "subawardee_entity_name")
    if (not prime or not sub) and "->" in entity:
        left, right = entity.split("->", 1)
        prime = prime or left.strip()
        sub = sub or right.strip()
    recipient = _first(row, "recipient_name", "awardee_name") or sub or prime or entity
    return prime, sub, recipient


def _award_ids(row: dict[str, Any]) -> tuple[str, str, list[str]]:
    values: list[str] = []
    for key in [
        "amount_at_issue_award_key",
        "matched_prime_award_unique_key",
        "prime_award_unique_key",
        "contract_award_unique_key",
        "award_id_piid",
        "candidate_award_identifiers_used",
        "award_id",
        "piid",
        "amount_at_issue_piid",
        "matched_prime_piid",
        "prime_award_piid",
        "subaward_unique_key",
        "subaward_number",
    ]:
        values.extend(_split_values(_first(row, key)))
    values = _unique(values, limit=10)
    award_id = next((v for v in values if v.startswith("CONT_AWD_")), values[0] if values else "")
    piid = _first(row, "amount_at_issue_piid", "matched_prime_piid", "piid", "prime_award_piid")
    if not piid:
        piid = next((v for v in values if re.search(r"\b(70[A-Z0-9]|HSCG|HS|FA|W91|N0)[A-Z0-9-]{5,}\b", v)), "")
    return award_id, piid, values


def _anomaly_categories(row: dict[str, Any]) -> list[str]:
    text = " ".join(
        _first(row, key)
        for key in [
            "flag_groups_hit",
            "flags_fired",
            "why_flagged_plain_english",
            "anomaly_explanation",
            "original_gate_failure_reasons",
            "high_priority_gate_failure_reasons",
        ]
    ).lower()
    categories: list[str] = []
    checks = [
        ("subcontracting / pass-through", ["subcontract", "subaward", "pass-through", "pass through", "workshare"]),
        ("competition / sole-source", ["sole source", "limited", "not competed", "one offer"]),
        ("set-aside / certification", ["set-aside", "set_aside", "certification", "small business"]),
        ("pricing / materiality", ["price", "pricing", "amount", "value", "materiality"]),
        ("capability / public footprint", ["capability", "footprint", "website", "employees", "jobs"]),
        ("data-quality / source validation", ["data quality", "data_quality", "normalization"]),
        ("identity / affiliation", ["same uei", "affiliate", "mentor", "joint venture"]),
    ]
    for label, terms in checks:
        if any(term in text for term in terms):
            categories.append(label)
    return _unique(categories) or ["high-materiality DHS public-source anomaly triage"]


def _claim_to_test(row: dict[str, Any], categories: list[str]) -> tuple[str, str]:
    desc = _first(
        row,
        "subaward_description",
        "prime_award_base_transaction_description",
        "award_description",
        "description",
        "naics_description",
        "product_or_service_code_description",
    )
    if any("competition" in cat for cat in categories):
        return "Whether the public record supports the limited-competition or sole-source rationale for the loaded award context.", "loaded competition flags / award context"
    if any("set-aside" in cat for cat in categories):
        return "Whether public records support the claimed set-aside, certification, or eligibility basis for the loaded award context.", "loaded set-aside/certification flags"
    if any("subcontracting" in cat for cat in categories):
        return "Whether public records support the subcontracting, pass-through, or workshare pattern visible in the loaded award/subaward data.", "loaded prime/subaward relationship data"
    if any("capability" in cat for cat in categories):
        return "Whether public records show capabilities, staffing, facilities, and past performance consistent with the loaded scope.", "loaded capability/public-footprint anomaly data"
    if desc:
        return f"Whether public records support the vendor capability and award context for: {desc[:240]}", "loaded award description / NAICS / PSC context"
    return "Whether public records support the anomaly theory strongly enough to justify agency-file review.", "near-miss reviewer gate failure reasons"


def _capability_keywords(row: dict[str, Any]) -> list[str]:
    text = " ".join(
        _first(row, key)
        for key in [
            "naics_description",
            "naics_description_first_non_empty",
            "product_or_service_code_description",
            "product_or_service_code_description_first_non_empty",
            "prime_award_base_transaction_description",
            "subaward_description",
        ]
    ).lower()
    keywords = [
        "cybersecurity",
        "information technology",
        "software",
        "cloud",
        "engineering",
        "construction",
        "facility",
        "security",
        "training",
        "logistics",
        "disaster",
        "medical",
        "aircraft",
        "maintenance",
        "manufacturing",
        "professional services",
    ]
    return [kw for kw in keywords if kw in text]


def _suggested_queries(row: dict[str, Any], names: tuple[str, str, str], award_values: list[str]) -> list[str]:
    prime, sub, recipient = names
    subjects = _unique([recipient, prime, sub], limit=3)
    piid_terms = award_values[:4]
    queries: list[str] = []
    suffixes = [
        "DHS contract",
        "USAspending",
        "SAM.gov",
        "subcontract",
        "LinkedIn",
        "jobs",
        "office address",
        "state secretary of state",
        "license registry",
        "lawsuit",
        "OIG",
        "GAO protest",
        "past performance",
        "capability statement",
        "facility",
        "employees",
    ]
    for name in subjects:
        queries.extend(f"{_quoted(name)} {suffix}" for suffix in suffixes)
        for award in piid_terms[:2]:
            queries.append(f"{_quoted(name)} {_quoted(award)}")
    for name in subjects:
        for key in [
            _first(row, "naics_description", "naics_description_first_non_empty"),
            _first(row, "product_or_service_code_description", "product_or_service_code_description_first_non_empty"),
            _first(row, "prime_award_base_transaction_description", "subaward_description"),
            _first(row, "dhs_component"),
        ]:
            if key:
                queries.append(f"{_quoted(name)} {_quoted(key[:120])}")
        for keyword in _capability_keywords(row):
            queries.append(f"{_quoted(name)} {_quoted(keyword)}")
    return _unique(queries, limit=80)


def _public_records_needed(row: dict[str, Any], categories: list[str]) -> list[str]:
    records = list(BASE_PUBLIC_RECORDS)
    if any("set-aside" in cat for cat in categories):
        records.append("SBA DSBS or other public certification profile where available")
    if any("competition" in cat for cat in categories):
        records.append("public solicitation, justification, award notice, or competition notice")
    if any("capability" in cat for cat in categories):
        records.append("capability statement, staffing/jobs, facilities, licenses, and past performance")
    return _unique(records)


def _capability_questions(row: dict[str, Any], names: tuple[str, str, str]) -> list[str]:
    _, sub, recipient = names
    company = sub or recipient
    keywords = _capability_keywords(row)
    scope = ", ".join(keywords) if keywords else _first(row, "naics_description", "product_or_service_code_description") or "the loaded award scope"
    return [
        f"What public evidence shows {company or 'the company'} had capability, staffing, facilities, licenses, or relevant past performance for {scope}?",
        "Do public records show active jobs, facilities, registrations, or capability statements matching the DHS component and award scope?",
        "If public evidence is thin, what agency-file proposal/staffing/subcontracting records would resolve the capability question?",
    ]


def _procurement_questions(row: dict[str, Any]) -> list[str]:
    return [
        "What public solicitation, award notice, justification, or modification history explains the loaded award context?",
        "Are there public indicators of limited competition, urgent procurement, set-aside eligibility, subcontracting-plan issues, or scope/value changes?",
        "What agency-file records would be needed to reconcile public-source context with the loaded anomaly?",
    ]


def _benign_tests(row: dict[str, Any]) -> list[str]:
    existing = _first(row, "false_positive_risk", "innocent_explanations_to_test")
    tests = [
        "Reporting lag or source-field normalization issue",
        "Ordinary systems-integrator, construction-manager, disaster-response, or large-prime subcontracting model",
        "Mentor-protege, joint venture, affiliate, or registered-agent explanation",
        "Set-aside or certification recorded under a different public profile",
    ]
    if existing:
        tests.insert(0, existing)
    return _unique(tests)


def _agency_questions(row: dict[str, Any], claim: str) -> list[str]:
    return [
        f"What agency-file record supports or contradicts this load-bearing claim: {claim}",
        "What proposal, source-selection, justification, contracting-officer, modification, invoice, deliverable, and acceptance records explain the loaded anomaly?",
        "Do subcontracting plans, FFATA/subaward records, payment records, and deliverables align with the public award/subaward context?",
        "Is there a documented benign explanation in the agency file for any public-source gap?",
    ]


def _deep_status(row: dict[str, Any], evidence: list[dict[str, Any]], categories: list[str]) -> str:
    evidence_text = " ".join(
        _clean(record.get(key))
        for record in evidence
        for key in ["evidence_type", "note", "notes", "snippet", "title"]
    ).lower()
    if any(term in evidence_text for term in ["contradiction", "contradict", "debar", "exclusion", "settlement", "oig", "gao protest"]):
        return "public_record_contradiction_candidate"
    if any("capability" in cat for cat in categories) or _truthy(row.get("vendor_capability_mismatch")):
        return "capability_mismatch_candidate"
    if _truthy(row.get("benign_explanation_supported")) and _amount(row.get("ardent_style_stack_score")) < 25:
        return "likely_false_positive"
    if not (_first(row, "prime_name", "subawardee_name", "recipient_name", "entity_name") and _first(row, "award_id_piid", "candidate_award_identifiers_used")):
        return "insufficient_public_record_context"
    return "needs_manual_public_research"


def _build_candidate(row: dict[str, Any], evidence: list[dict[str, Any]]) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    row, _warning = reconcile_row(row)
    names = _names(row)
    award_id, piid, award_values = _award_ids(row)
    categories = _anomaly_categories(row)
    claim, claim_source = _claim_to_test(row, categories)
    queries = _suggested_queries(row, names, award_values)
    records_needed = _public_records_needed(row, categories)
    capability_questions = _capability_questions(row, names)
    procurement_questions = _procurement_questions(row)
    benign_tests = _benign_tests(row)
    agency_questions = _agency_questions(row, claim)
    status = _deep_status(row, evidence, categories)

    candidate = {
        "candidate_id": _first(row, "candidate_id"),
        "candidate_type": _first(row, "candidate_type") or "relationship",
        "prime_name": names[0],
        "subawardee_name": names[1],
        "recipient_name": names[2],
        "recipient_uei": _first(row, "recipient_uei", "entity_uei", "uei"),
        "prime_uei": _first(row, "prime_uei", "prime_awardee_uei"),
        "subawardee_uei": _first(row, "subawardee_uei"),
        "award_id": award_id,
        "piid": piid,
        "agency_name": _first(row, "agency_name", "awarding_agency_name"),
        "subagency_name": _first(row, "subagency_name", "awarding_sub_agency_name"),
        "awarding_office": _first(row, "awarding_office", "prime_award_awarding_office_name"),
        "dhs_component": _first(row, "dhs_component"),
        "amount_at_issue": _amount(row.get("amount_at_issue")),
        "amount_at_issue_source": _first(row, "amount_at_issue_source"),
        "amount_at_issue_basis": _first(row, "amount_at_issue_basis"),
        "amount_at_issue_award_key": _first(row, "amount_at_issue_award_key", "prime_award_unique_key", "contract_award_unique_key"),
        "amount_at_issue_piid": _first(row, "amount_at_issue_piid", "prime_award_piid", "piid"),
        "matched_prime_award_unique_key": _first(row, "matched_prime_award_unique_key", "amount_at_issue_award_key", "prime_award_unique_key", "contract_award_unique_key"),
        "matched_prime_piid": _first(row, "matched_prime_piid", "amount_at_issue_piid", "prime_award_piid", "piid"),
        "subaward_amount": _amount(row.get("subaward_amount") or row.get("raw_subaward_amount") or row.get("_subaward_amount")),
        "prime_award_total_for_matched_key": _amount(row.get("prime_award_total_for_matched_key") or row.get("best_available_prime_value")),
        "amount_reconciliation_status": _first(row, "amount_reconciliation_status"),
        "amount_reconciliation_warning": _first(row, "amount_reconciliation_warning"),
        "anomaly_score": _amount(row.get("anomaly_score")),
        "priority_score": _amount(row.get("priority_score")),
        "high_suspicion_score": _amount(row.get("high_suspicion_score")),
        "ardent_style_stack_score": _amount(row.get("ardent_style_stack_score")),
        "original_review_bucket": _first(row, "review_bucket", "original_review_bucket"),
        "original_gate_failure_reasons": _first(row, "high_priority_gate_failure_reasons", "original_gate_failure_reasons"),
        "anomaly_categories": "; ".join(categories),
        "anomaly_explanation": _first(row, "why_flagged_plain_english", "anomaly_explanation", "key_reasons"),
        "deep_review_status": status,
        "load_bearing_claim_to_test": claim,
        "load_bearing_claim_source": claim_source,
        "public_records_needed": "; ".join(records_needed),
        "negative_searches_to_run": "; ".join(NEGATIVE_SEARCH_TASKS),
        "capability_questions": "; ".join(capability_questions),
        "procurement_process_questions": "; ".join(procurement_questions),
        "benign_explanations_to_test": "; ".join(benign_tests),
        "agency_file_questions": "; ".join(agency_questions),
        "suggested_search_queries": "; ".join(queries),
    }

    query_rows = [
        {
            "candidate_id": candidate["candidate_id"],
            "query_rank": idx,
            "query": query,
            "query_status": "research_query_generated_not_run",
        }
        for idx, query in enumerate(queries, start=1)
    ]
    source_rows = [
        {
            "candidate_id": candidate["candidate_id"],
            "source_type": source,
            "source_check_status": "not_performed_query_generated",
            "purpose": "manual public research to resolve near-miss gate failure",
        }
        for source in records_needed
    ]
    source_rows.extend(
        {
            "candidate_id": candidate["candidate_id"],
            "source_type": task,
            "source_check_status": "not_performed_negative_search_to_run",
            "purpose": "negative-search task; do not treat as completed until manually checked",
        }
        for task in NEGATIVE_SEARCH_TASKS
    )
    return candidate, query_rows, source_rows


def _write_packets(candidates: list[dict[str, Any]], output: Path) -> None:
    lines = [
        "# Deep Near-Miss Public Research Packets",
        "",
        "These packets are public-source anomaly triage research plans. They do not label any entity as having engaged in wrongdoing, and generated queries are not completed searches.",
        "",
    ]
    for idx, row in enumerate(candidates, start=1):
        queries = _split_values(row["suggested_search_queries"])
        lines.extend(
            [
                f"## {idx}. {row['candidate_id']} - {row['recipient_name'] or row['subawardee_name'] or row['prime_name']}",
                "",
                f"- Prime: {row['prime_name'] or 'unresolved'}",
                f"- Subawardee: {row['subawardee_name'] or 'unresolved'}",
                f"- Award / PIID: {row['award_id'] or row['piid'] or 'unresolved'}",
                f"- DHS component: {row['dhs_component'] or 'unresolved'}",
                f"- Amount at issue: ${float(row['amount_at_issue'] or 0):,.2f}",
                f"- Amount source/basis: {row.get('amount_at_issue_source') or 'unresolved'} / {row.get('amount_at_issue_basis') or 'unresolved'}",
                f"- Subaward relationship amount: ${float(row.get('subaward_amount') or 0):,.2f}",
                f"- Matched prime award total: ${float(row.get('prime_award_total_for_matched_key') or 0):,.2f}",
                f"- Amount reconciliation: {row.get('amount_reconciliation_status') or 'unresolved'}{(' - ' + row.get('amount_reconciliation_warning')) if row.get('amount_reconciliation_warning') else ''}",
                f"- Deep review status: {row['deep_review_status']}",
                f"- Original gate failures: {row['original_gate_failure_reasons'] or 'none listed'}",
                "",
                "### Load-Bearing Claim To Test",
                row["load_bearing_claim_to_test"],
                "",
                "### Public Records Needed",
                *[f"- {item}" for item in _split_values(row["public_records_needed"])],
                "",
                "### Research Queries To Run",
                *[f"- {query}" for query in queries[:25]],
                "",
                "### Negative Searches To Run",
                *[f"- {item}" for item in _split_values(row["negative_searches_to_run"])],
                "",
                "### Agency-File Questions",
                *[f"- {item}" for item in _split_values(row["agency_file_questions"])],
                "",
            ]
        )
    output.write_text("\n".join(lines), encoding="utf-8")


def _write_agency_questions(candidates: list[dict[str, Any]], output: Path) -> None:
    lines = [
        "# Deep Near-Miss Agency-File Questions",
        "",
        "Questions are framed for agency-file review candidates and unresolved public-source risk only.",
        "",
    ]
    for idx, row in enumerate(candidates, start=1):
        lines.append(f"## {idx}. {row['candidate_id']}")
        for question in _split_values(row["agency_file_questions"]):
            lines.append(f"- {question}")
        lines.append("")
    output.write_text("\n".join(lines), encoding="utf-8")


def run(args: argparse.Namespace) -> None:
    near = _read_csv(Path(args.near_misses))
    master = _row_maps(_read_csv(Path(args.master_candidates)))
    worklist = _row_maps(_read_csv(Path(args.worklist)))
    evidence = _read_evidence(Path(args.evidence))

    near["amount_at_issue_numeric"] = pd.to_numeric(near.get("amount_at_issue"), errors="coerce").fillna(0)
    selected = near[near["amount_at_issue_numeric"] >= args.min_amount].head(args.limit)

    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    candidates: list[dict[str, Any]] = []
    query_rows: list[dict[str, Any]] = []
    source_rows: list[dict[str, Any]] = []
    for near_row in selected.to_dict(orient="records"):
        cid = _clean(near_row.get("candidate_id"))
        combined = _combined_row(near_row, master.get(cid, {}), worklist.get(cid, {}))
        candidate, queries, sources = _build_candidate(combined, evidence.get(cid, []))
        candidates.append(candidate)
        query_rows.extend(queries)
        source_rows.extend(sources)

    pd.DataFrame(candidates, columns=OUTPUT_COLUMNS).to_csv(output_dir / "deep_review_candidates.csv", index=False, quoting=csv.QUOTE_MINIMAL)
    pd.DataFrame(query_rows).to_csv(output_dir / "deep_review_research_queries.csv", index=False, quoting=csv.QUOTE_MINIMAL)
    pd.DataFrame(source_rows).to_csv(output_dir / "deep_review_source_checklist.csv", index=False, quoting=csv.QUOTE_MINIMAL)
    _write_packets(candidates, output_dir / "deep_review_packets.md")
    _write_agency_questions(candidates, output_dir / "deep_review_agency_file_questions.md")

    print(f"Deep-review candidates: {len(candidates)}")
    print(f"Research queries generated: {len(query_rows)}")
    print(f"Source checklist rows: {len(source_rows)}")
    print(f"Output directory: {output_dir}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Create deep public-research plans for high-priority near misses.")
    parser.add_argument("--near-misses", required=True)
    parser.add_argument("--evidence", required=True)
    parser.add_argument("--master-candidates", required=True)
    parser.add_argument("--worklist", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--limit", type=int, default=50)
    parser.add_argument("--min-amount", type=float, default=1_000_000.0)
    return parser.parse_args()


if __name__ == "__main__":
    run(parse_args())
