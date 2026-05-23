"""Score analyst-entered public findings and safely promote supported cases.

This third-stage workflow only uses manually entered public findings where
``search_performed`` is true. It does not loosen the automatic reviewer gate and
does not fabricate negative searches or public-record contradictions.
"""

from __future__ import annotations

import argparse
import csv
import re
from collections import Counter
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import pandas as pd


ALLOWED_SOURCE_TYPES = {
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
}

ALLOWED_FINDING_TYPES = {
    "confirmed_public_record_fact",
    "hypothesis_only",
    "not_found_despite_searching",
    "public_record_contradiction",
    "unsupported_load_bearing_claim",
    "capability_scope_mismatch",
    "required_registration_absent",
    "procurement_process_defect",
    "benign_explanation_supported",
    "insufficient_context",
}

ALLOWED_RELIABILITY = {"high", "medium", "low"}

SAFE_CONCLUSION = (
    "Based on public records only, this candidate presents a procurement-integrity concern and should be treated as "
    "an agency-file review candidate. This is not a fraud finding. Confirmation would require non-public contract-file materials."
)

DOCUMENTS_TO_REQUEST = [
    "proposal",
    "reps and certifications",
    "contracting officer notes",
    "J&A and acquisition planning file",
    "source-selection notes",
    "invoices",
    "deliverables",
    "payment records",
    "subcontracting plan",
    "subcontractor list",
    "communications about urgency/sole-source",
    "responsibility determination",
    "past-performance records",
]

SCORED_COLUMNS = [
    "candidate_id",
    "entity_name",
    "award_id",
    "amount_at_issue",
    "amount_at_issue_source",
    "amount_at_issue_basis",
    "amount_at_issue_award_key",
    "amount_at_issue_piid",
    "subaward_amount",
    "prime_award_total_for_matched_key",
    "amount_reconciliation_status",
    "amount_reconciliation_warning",
    "is_dhs_linked",
    "dhs_component",
    "manual_evidence_stack_score",
    "manual_review_label",
    "manual_evidence_rows_counted",
    "independent_public_source_count",
    "high_reliability_source_found",
    "supports_suspicious_theory_found",
    "strong_benign_explanation_found",
    "moderate_benign_explanation_found",
    "public_record_contradiction_found",
    "unsupported_load_bearing_claim_found",
    "capability_scope_mismatch_found",
    "required_registration_absent_found",
    "procurement_process_defect_found",
    "negative_search_documented",
    "false_positive_risk",
    "hard_blockers",
    "promotion_reasons",
    "remaining_gaps",
]


def _clean(value: Any) -> str:
    text = str(value or "").strip()
    return "" if text.lower() in {"nan", "none", "null"} else text


def _truthy(value: Any) -> bool:
    return _clean(value).lower() in {"true", "1", "yes", "y", "t"}


def _amount(value: Any) -> float:
    text = re.sub(r"[$,\s]", "", _clean(value))
    if not text:
        return 0.0
    try:
        return float(text)
    except ValueError:
        return 0.0


def _first(row: dict[str, Any], *keys: str) -> str:
    lower = {str(k).lower(): k for k in row}
    for key in keys:
        actual = lower.get(key.lower())
        if actual is None:
            continue
        value = _clean(row.get(actual))
        if value:
            return value
    return ""


def _split(value: Any) -> list[str]:
    text = _clean(value)
    if not text:
        return []
    return [part.strip() for part in re.split(r"[;|]\s*", text) if part.strip()]


def _read_csv(path: Path) -> pd.DataFrame:
    if not path.exists():
        raise SystemExit(f"Missing required CSV: {path}")
    return pd.read_csv(path, low_memory=False)


def _row_maps(df: pd.DataFrame) -> dict[str, dict[str, Any]]:
    if "candidate_id" not in df.columns:
        return {}
    return {
        _clean(row.get("candidate_id")): dict(row)
        for row in df.to_dict(orient="records")
        if _clean(row.get("candidate_id"))
    }


def _entity_name(candidate: dict[str, Any], reviewer: dict[str, Any]) -> str:
    return _first(candidate, "recipient_name", "subawardee_name", "prime_name", "entity_name") or _first(reviewer, "entity_name")


def _award_id(candidate: dict[str, Any], reviewer: dict[str, Any]) -> str:
    return _first(candidate, "award_id", "piid") or _first(reviewer, "award_id", "piid")


def _is_dhs_linked(candidate: dict[str, Any], reviewer: dict[str, Any]) -> bool:
    if _truthy(reviewer.get("is_dhs_linked")):
        return True
    text = " ".join(
        _clean(value)
        for value in [
            reviewer.get("agency_name"),
            reviewer.get("subagency_name"),
            reviewer.get("awarding_office"),
            reviewer.get("funding_agency"),
            reviewer.get("funding_subagency"),
            reviewer.get("parent_award_agency"),
            reviewer.get("dhs_component"),
            candidate.get("agency_name"),
            candidate.get("subagency_name"),
            candidate.get("awarding_office"),
            candidate.get("dhs_component"),
        ]
        if _clean(value)
    ).lower()
    return "homeland security" in text or "department of homeland" in text or "dhs" in text or bool(_clean(candidate.get("dhs_component")))


def _source_key(row: dict[str, Any]) -> str:
    source_type = _clean(row.get("source_type")).lower()
    source_name = _clean(row.get("source_name")).lower()
    source_url = _clean(row.get("source_url")).lower()
    if source_url:
        parsed = urlparse(source_url if "://" in source_url else f"https://{source_url}")
        domain = parsed.netloc or parsed.path.split("/")[0]
        if domain:
            return f"{source_type}:{domain}"
    if source_name:
        return f"{source_type}:{source_name}"
    return source_type


def _has_public_source(row: dict[str, Any]) -> bool:
    return bool(_clean(row.get("source_name")) or _clean(row.get("source_url")))


def _is_valid_manual_finding(row: dict[str, Any]) -> bool:
    return (
        _truthy(row.get("search_performed"))
        and _has_public_source(row)
        and _clean(row.get("source_type")) in ALLOWED_SOURCE_TYPES
        and _clean(row.get("finding_type")) in ALLOWED_FINDING_TYPES
        and _clean(row.get("reliability")).lower() in ALLOWED_RELIABILITY
    )


def _row_text(row: dict[str, Any]) -> str:
    return " ".join(
        _clean(row.get(key))
        for key in [
            "research_question",
            "source_type",
            "source_name",
            "finding_type",
            "finding_summary",
            "exact_quote_or_record_excerpt",
            "reviewer_notes",
        ]
        if _clean(row.get(key))
    ).lower()


def _negative_search_is_relevant(row: dict[str, Any]) -> bool:
    if not _truthy(row.get("negative_search_documented")):
        return False
    text = _row_text(row)
    terms = [
        "load-bearing",
        "claim",
        "capability",
        "scope",
        "registration",
        "license",
        "facility",
        "employees",
        "jobs",
        "past performance",
        "subcontract",
        "solicitation",
        "justification",
        "source",
        "office",
    ]
    return any(term in text for term in terms) or _clean(row.get("finding_type")) == "not_found_despite_searching"


def _false_positive_blockers(
    valid_rows: list[dict[str, Any]],
    performed_rows: list[dict[str, Any]],
    reviewer: dict[str, Any],
    source_count: int,
    all_benign: bool,
) -> list[str]:
    blockers: list[str] = []
    fpr = _clean(reviewer.get("false_positive_risk")).lower()
    combined_text = " ".join(_row_text(row) for row in performed_rows or valid_rows)

    if "same_uei" in fpr or "same uei" in fpr or "self-reference" in fpr or "name-normalization" in fpr:
        blockers.append("same UEI/self-reference/name-normalization artifact")
    if any(term in combined_text for term in ["same uei", "self-reference", "self reference", "name-normalization", "name normalization"]):
        blockers.append("same UEI/self-reference/name-normalization artifact")
    if not performed_rows:
        blockers.append("no search_performed rows")
    if performed_rows and not any(_has_public_source(row) for row in performed_rows):
        blockers.append("no public source URL or source name")
    source_types = {_clean(row.get("source_type")) for row in valid_rows}
    finding_types = {_clean(row.get("finding_type")) for row in valid_rows}
    if source_types and source_types <= {"company_website", "linkedin", "job_posting", "other_public_source"} and not (
        finding_types
        & {
            "public_record_contradiction",
            "unsupported_load_bearing_claim",
            "capability_scope_mismatch",
            "required_registration_absent",
            "procurement_process_defect",
        }
    ):
        blockers.append("only generic web presence")
    if source_types and source_types <= {"usaspending"}:
        blockers.append("only USAspending duplicate evidence")
    if all_benign and valid_rows:
        blockers.append("all evidence supports benign explanation")
    if fpr == "high":
        blockers.append("false_positive_risk is high")
    return sorted(set(blockers))


def _score_candidate(
    candidate: dict[str, Any],
    reviewer: dict[str, Any],
    rows: list[dict[str, Any]],
    min_high_priority_amount: float,
) -> dict[str, Any]:
    performed_rows = [row for row in rows if _truthy(row.get("search_performed"))]
    evidence_rows = [row for row in performed_rows if _is_valid_manual_finding(row)]
    source_keys = {_source_key(row) for row in evidence_rows if _source_key(row)}
    source_count = len(source_keys)
    amount = _amount(candidate.get("amount_at_issue")) or _amount(reviewer.get("amount_at_issue"))
    is_dhs = _is_dhs_linked(candidate, reviewer)

    finding_types = {_clean(row.get("finding_type")) for row in evidence_rows}
    contradiction = any(_truthy(row.get("contradiction_found")) for row in evidence_rows) or "public_record_contradiction" in finding_types
    unsupported_claim = "unsupported_load_bearing_claim" in finding_types
    capability_mismatch = any(_truthy(row.get("capability_mismatch_found")) for row in evidence_rows) or "capability_scope_mismatch" in finding_types
    registration_absent = "required_registration_absent" in finding_types
    process_defect = any(_truthy(row.get("procurement_process_issue_found")) for row in evidence_rows) or "procurement_process_defect" in finding_types
    negative_search = any(_negative_search_is_relevant(row) for row in evidence_rows)
    suspicious = any(_truthy(row.get("supports_suspicious_theory")) for row in evidence_rows)
    high_reliability = any(_clean(row.get("reliability")).lower() == "high" for row in evidence_rows)
    strong_benign = any(
        _truthy(row.get("supports_benign_explanation"))
        and (_clean(row.get("reliability")).lower() == "high" or _clean(row.get("finding_type")) == "benign_explanation_supported")
        for row in evidence_rows
    )
    moderate_benign = any(_truthy(row.get("supports_benign_explanation")) for row in evidence_rows) and not strong_benign
    all_benign = bool(evidence_rows) and all(_truthy(row.get("supports_benign_explanation")) for row in evidence_rows)
    false_positive_risk = _clean(reviewer.get("false_positive_risk")).lower()

    score = 0
    if is_dhs:
        score += 10
    if amount >= min_high_priority_amount:
        score += 5
    if amount >= 5_000_000:
        score += 5
    if amount >= 10_000_000:
        score += 5
    if contradiction:
        score += 20
    if unsupported_claim:
        score += 15
    if capability_mismatch:
        score += 15
    if registration_absent:
        score += 10
    if process_defect:
        score += 10
    if negative_search:
        score += 10
    if source_count >= 2:
        score += 10
    if high_reliability:
        score += 5
    if strong_benign:
        score -= 25
    elif moderate_benign:
        score -= 10

    blockers = _false_positive_blockers(evidence_rows, performed_rows, reviewer, source_count, all_benign)
    if blockers:
        score = min(score, 30)
    score = max(0, min(100, score))

    public_case_conditions = [
        is_dhs,
        amount >= min_high_priority_amount,
        bool(evidence_rows),
        contradiction or capability_mismatch or process_defect or negative_search,
        suspicious,
        not strong_benign,
        not all_benign,
        not blockers,
    ]
    high_priority_conditions = [
        is_dhs,
        amount >= min_high_priority_amount,
        source_count >= 2,
        high_reliability,
        contradiction or unsupported_claim,
        capability_mismatch or registration_absent or process_defect,
        negative_search,
        suspicious,
        not strong_benign,
        false_positive_risk != "high",
        not blockers,
    ]

    if all(high_priority_conditions):
        label = "high_priority_agency_file_review_candidate"
    elif all(public_case_conditions):
        label = "public_record_contradiction_case"
    else:
        label = "deeper_research_needed"

    reasons: list[str] = []
    gaps: list[str] = []
    if is_dhs:
        reasons.append("DHS-linked")
    else:
        gaps.append("DHS linkage not established")
    if amount >= min_high_priority_amount:
        reasons.append("$1M+ amount at issue")
    else:
        gaps.append("$1M materiality not met")
    if source_count >= 2:
        reasons.append("2+ independent public sources")
    else:
        gaps.append("needs 2 independent public sources")
    if high_reliability:
        reasons.append("high-reliability source present")
    else:
        gaps.append("needs at least one high-reliability source")
    if contradiction:
        reasons.append("public-record contradiction documented")
    if unsupported_claim:
        reasons.append("unsupported load-bearing claim documented")
    if capability_mismatch:
        reasons.append("capability mismatch tied to scope documented")
    if registration_absent:
        reasons.append("required registration/license absent")
    if process_defect:
        reasons.append("procurement-process issue documented")
    if negative_search:
        reasons.append("relevant negative search documented")
    else:
        gaps.append("needs relevant negative search documented")
    if suspicious:
        reasons.append("manual finding supports suspicious theory")
    else:
        gaps.append("needs suspicious-theory support")
    if strong_benign:
        gaps.append("strong benign explanation supported")
    if blockers:
        gaps.extend(blockers)
    if performed_rows and not evidence_rows:
        gaps.append("no valid manual findings with source, finding_type, and reliability")

    return {
        "candidate_id": _clean(candidate.get("candidate_id")) or _clean(reviewer.get("candidate_id")),
        "entity_name": _entity_name(candidate, reviewer),
        "award_id": _award_id(candidate, reviewer),
        "amount_at_issue": amount,
        "amount_at_issue_source": _first(candidate, "amount_at_issue_source") or _first(reviewer, "amount_at_issue_source"),
        "amount_at_issue_basis": _first(candidate, "amount_at_issue_basis") or _first(reviewer, "amount_at_issue_basis"),
        "amount_at_issue_award_key": _first(candidate, "amount_at_issue_award_key") or _first(reviewer, "amount_at_issue_award_key"),
        "amount_at_issue_piid": _first(candidate, "amount_at_issue_piid") or _first(reviewer, "amount_at_issue_piid"),
        "subaward_amount": _amount(candidate.get("subaward_amount")) or _amount(reviewer.get("subaward_amount")),
        "prime_award_total_for_matched_key": _amount(candidate.get("prime_award_total_for_matched_key")) or _amount(reviewer.get("prime_award_total_for_matched_key")),
        "amount_reconciliation_status": _first(candidate, "amount_reconciliation_status") or _first(reviewer, "amount_reconciliation_status"),
        "amount_reconciliation_warning": _first(candidate, "amount_reconciliation_warning") or _first(reviewer, "amount_reconciliation_warning"),
        "is_dhs_linked": is_dhs,
        "dhs_component": _first(candidate, "dhs_component") or _first(reviewer, "dhs_component"),
        "manual_evidence_stack_score": score,
        "manual_review_label": label,
        "manual_evidence_rows_counted": len(evidence_rows),
        "independent_public_source_count": source_count,
        "high_reliability_source_found": high_reliability,
        "supports_suspicious_theory_found": suspicious,
        "strong_benign_explanation_found": strong_benign,
        "moderate_benign_explanation_found": moderate_benign,
        "public_record_contradiction_found": contradiction,
        "unsupported_load_bearing_claim_found": unsupported_claim,
        "capability_scope_mismatch_found": capability_mismatch,
        "required_registration_absent_found": registration_absent,
        "procurement_process_defect_found": process_defect,
        "negative_search_documented": negative_search,
        "false_positive_risk": false_positive_risk,
        "hard_blockers": "; ".join(blockers),
        "promotion_reasons": "; ".join(sorted(set(reasons))),
        "remaining_gaps": "; ".join(sorted(set(gaps))),
        "_evidence_rows": evidence_rows,
        "_performed_rows": performed_rows,
        "_reviewer": reviewer,
        "_candidate": candidate,
    }


def _validate_manual_rows(rows: list[dict[str, Any]]) -> list[str]:
    warnings: list[str] = []
    for idx, row in enumerate(rows, start=2):
        if not _truthy(row.get("search_performed")):
            continue
        source_type = _clean(row.get("source_type"))
        finding_type = _clean(row.get("finding_type"))
        reliability = _clean(row.get("reliability"))
        if not _has_public_source(row):
            warnings.append(f"row {idx}: search_performed=True but source_name/source_url is blank")
        if not finding_type:
            warnings.append(f"row {idx}: search_performed=True but finding_type is blank")
        if not reliability:
            warnings.append(f"row {idx}: search_performed=True but reliability is blank")
        if source_type and source_type not in ALLOWED_SOURCE_TYPES:
            warnings.append(f"row {idx}: unsupported source_type={source_type}")
        if finding_type and finding_type not in ALLOWED_FINDING_TYPES:
            warnings.append(f"row {idx}: unsupported finding_type={finding_type}")
        if reliability and reliability not in ALLOWED_RELIABILITY:
            warnings.append(f"row {idx}: unsupported reliability={reliability}")
    return warnings


def _format_evidence_rows(rows: list[dict[str, Any]], heading_type: str | None = None) -> list[str]:
    lines: list[str] = []
    for row in rows:
        finding_type = _clean(row.get("finding_type"))
        if heading_type and finding_type != heading_type:
            continue
        source = _clean(row.get("source_name")) or _clean(row.get("source_url")) or _clean(row.get("source_type")) or "public source"
        summary = _clean(row.get("finding_summary")) or _clean(row.get("research_question")) or "manual finding entered"
        quote = _clean(row.get("exact_quote_or_record_excerpt"))
        reliability = _clean(row.get("reliability")) or "unrated"
        lines.append(f"- {summary} ({source}; reliability: {reliability})")
        if quote:
            lines.append(f"  - Excerpt: {quote}")
    return lines or ["- None documented in the manual intake."]


def _packet_section(title: str, lines: list[str]) -> list[str]:
    return [f"## {title}", *lines, ""]


def _write_packets(scored_rows: list[dict[str, Any]], output: Path) -> None:
    promoted = [
        row
        for row in scored_rows
        if row["manual_review_label"] in {"public_record_contradiction_case", "high_priority_agency_file_review_candidate"}
    ]
    lines = [
        "# Manual Evidence Referral Packets",
        "",
        "These packets summarize analyst-entered public evidence only. They are procurement-integrity review aids, not findings of fraud or misconduct.",
        "",
    ]
    for row in promoted:
        evidence_rows = row["_evidence_rows"]
        candidate = row["_candidate"]
        reviewer = row["_reviewer"]
        original = _first(candidate, "anomaly_explanation", "original_gate_failure_reasons", "load_bearing_claim_to_test") or _first(
            reviewer, "key_reasons", "high_priority_gate_failure_reasons", "load_bearing_claim_text"
        )
        agency_questions = _split(_first(candidate, "agency_file_questions") or _first(reviewer, "agency_file_questions"))
        hypothesis_rows = [r for r in evidence_rows if _clean(r.get("finding_type")) in {"hypothesis_only", "insufficient_context"}]
        not_found_rows = [
            r
            for r in evidence_rows
            if _clean(r.get("finding_type")) == "not_found_despite_searching" or _truthy(r.get("negative_search_documented"))
        ]
        contradiction_rows = [
            r
            for r in evidence_rows
            if _clean(r.get("finding_type")) in {"public_record_contradiction", "unsupported_load_bearing_claim"}
            or _truthy(r.get("contradiction_found"))
        ]
        capability_rows = [
            r
            for r in evidence_rows
            if _clean(r.get("finding_type")) in {"capability_scope_mismatch", "required_registration_absent"}
            or _truthy(r.get("capability_mismatch_found"))
        ]
        procurement_rows = [
            r
            for r in evidence_rows
            if _clean(r.get("finding_type")) == "procurement_process_defect" or _truthy(r.get("procurement_process_issue_found"))
        ]
        benign_rows = [r for r in evidence_rows if _truthy(r.get("supports_benign_explanation"))]

        lines.extend([f"# Candidate: {row['candidate_id']}", ""])
        lines.extend(_packet_section("Safe conclusion", [SAFE_CONCLUSION]))
        lines.extend(
            _packet_section(
                "Candidate identity",
                [
                    f"- Entity: {row['entity_name'] or 'unresolved'}",
                    f"- Candidate ID: {row['candidate_id']}",
                    f"- DHS component: {row['dhs_component'] or 'unresolved'}",
                ],
            )
        )
        lines.extend(_packet_section("Award / relationship details", [f"- Award / PIID: {row['award_id'] or 'unresolved'}"]))
        lines.extend(
            _packet_section(
                "Amount at issue",
                [
                    f"- Amount at issue used for manual review: ${float(row['amount_at_issue'] or 0):,.2f}",
                    f"- Amount source/basis: {row.get('amount_at_issue_source') or 'unresolved'} / {row.get('amount_at_issue_basis') or 'unresolved'}",
                    f"- Subaward relationship amount: ${float(row.get('subaward_amount') or 0):,.2f}",
                    f"- Matched prime award total: ${float(row.get('prime_award_total_for_matched_key') or 0):,.2f}",
                    f"- Amount reconciliation: {row.get('amount_reconciliation_status') or 'unresolved'}{(' - ' + row.get('amount_reconciliation_warning')) if row.get('amount_reconciliation_warning') else ''}",
                ],
            )
        )
        lines.extend(_packet_section("Why originally flagged", [f"- {original or 'Original deep-review rationale not available in loaded rows.'}"]))
        lines.extend(_packet_section("Manual public findings", _format_evidence_rows(evidence_rows)))
        confirmed_rows = [r for r in evidence_rows if _clean(r.get("finding_type")) == "confirmed_public_record_fact"]
        lines.extend(_packet_section("Confirmed via public records", _format_evidence_rows(confirmed_rows)))
        lines.extend(_packet_section("Hypothesis only — requires verification", _format_evidence_rows(hypothesis_rows)))
        lines.extend(_packet_section("Not found despite searching", _format_evidence_rows(not_found_rows)))
        lines.extend(
            _packet_section(
                "Public-record contradiction or unsupported claim",
                _format_evidence_rows(contradiction_rows),
            )
        )
        lines.extend(_packet_section("Capability / operational footprint concern", _format_evidence_rows(capability_rows)))
        lines.extend(_packet_section("Procurement-process concern", _format_evidence_rows(procurement_rows)))
        lines.extend(_packet_section("Benign explanations tested", _format_evidence_rows(benign_rows)))
        lines.extend(
            _packet_section(
                "Why agency files are needed",
                agency_questions
                and [f"- {question}" for question in agency_questions]
                or [
                    "- Public records cannot confirm proposal representations, contracting-officer reasoning, source-selection judgment, invoices, deliverables, payment records, or subcontracting records.",
                ],
            )
        )
        lines.extend(_packet_section("Documents to request", [f"- {doc}" for doc in DOCUMENTS_TO_REQUEST]))

    output.write_text("\n".join(lines), encoding="utf-8")


def _write_diagnostics(
    scored_rows: list[dict[str, Any]],
    manual_rows: list[dict[str, Any]],
    warnings: list[str],
    output: Path,
) -> None:
    label_counts = Counter(row["manual_review_label"] for row in scored_rows)
    performed_rows = [row for row in manual_rows if _truthy(row.get("search_performed"))]
    counted_rows = [row for row in performed_rows if _is_valid_manual_finding(row)]
    lines = [
        "# Manual Evidence Review Diagnostics",
        "",
        "This workflow only counts manual rows where `search_performed = True`, source_name or source_url is present, source_type and finding_type are valid, and reliability is high/medium/low.",
        "",
        f"- Candidates scored: {len(scored_rows)}",
        f"- Manual rows loaded: {len(manual_rows)}",
        f"- Manual rows with search_performed=True: {len(performed_rows)}",
        f"- Valid manual evidence rows counted: {len(counted_rows)}",
        f"- Promoted public-record contradiction cases: {label_counts.get('public_record_contradiction_case', 0)}",
        f"- Promoted high-priority agency-file review candidates: {label_counts.get('high_priority_agency_file_review_candidate', 0)}",
        f"- Remaining deeper-research candidates: {label_counts.get('deeper_research_needed', 0)}",
        "",
        "## Label Counts",
        "",
    ]
    for label, count in label_counts.most_common():
        lines.append(f"- {label}: {count}")
    lines.extend(["", "## Validation Warnings", ""])
    if warnings:
        lines.extend(f"- {warning}" for warning in warnings[:200])
    else:
        lines.append("- None.")
    lines.extend(["", "## Safety Notes", ""])
    lines.extend(
        [
            "- No blank rows were treated as evidence.",
            "- Generated research queries were not treated as completed searches.",
            "- Promotion requires manually entered public evidence and remains separate from the automatic high-priority gate.",
            "- Outputs are agency-file review candidates, not fraud findings.",
        ]
    )
    output.write_text("\n".join(lines), encoding="utf-8")


def run(args: argparse.Namespace) -> None:
    manual = _read_csv(Path(args.manual_findings))
    deep = _read_csv(Path(args.deep_candidates))
    reviewer = _read_csv(Path(args.reviewer_queue))

    manual_rows = manual.to_dict(orient="records")
    deep_by_id = _row_maps(deep)
    reviewer_by_id = _row_maps(reviewer)
    manual_by_id: dict[str, list[dict[str, Any]]] = {}
    for row in manual_rows:
        cid = _clean(row.get("candidate_id"))
        if cid:
            manual_by_id.setdefault(cid, []).append(row)

    candidate_ids = list(deep_by_id)
    for cid in manual_by_id:
        if cid not in deep_by_id:
            candidate_ids.append(cid)

    scored_rows = [
        _score_candidate(
            deep_by_id.get(cid, {"candidate_id": cid}),
            reviewer_by_id.get(cid, {"candidate_id": cid}),
            manual_by_id.get(cid, []),
            args.min_high_priority_amount,
        )
        for cid in candidate_ids
    ]
    scored_rows.sort(
        key=lambda row: (
            float(row.get("manual_evidence_stack_score") or 0),
            int(row.get("manual_evidence_rows_counted") or 0),
        ),
        reverse=True,
    )

    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    export_rows = [{key: row.get(key) for key in SCORED_COLUMNS} for row in scored_rows]
    pd.DataFrame(export_rows, columns=SCORED_COLUMNS).to_csv(
        output_dir / "manual_evidence_scored.csv",
        index=False,
        quoting=csv.QUOTE_MINIMAL,
    )
    pd.DataFrame(
        [row for row in export_rows if row["manual_review_label"] == "public_record_contradiction_case"],
        columns=SCORED_COLUMNS,
    ).to_csv(output_dir / "promoted_public_record_contradiction_cases.csv", index=False, quoting=csv.QUOTE_MINIMAL)
    pd.DataFrame(
        [row for row in export_rows if row["manual_review_label"] == "high_priority_agency_file_review_candidate"],
        columns=SCORED_COLUMNS,
    ).to_csv(
        output_dir / "promoted_high_priority_agency_file_review_candidates.csv",
        index=False,
        quoting=csv.QUOTE_MINIMAL,
    )
    pd.DataFrame(
        [row for row in export_rows if row["manual_review_label"] == "deeper_research_needed"],
        columns=SCORED_COLUMNS,
    ).to_csv(output_dir / "unresolved_deeper_research_candidates.csv", index=False, quoting=csv.QUOTE_MINIMAL)

    _write_packets(scored_rows, output_dir / "manual_evidence_referral_packets.md")
    warnings = _validate_manual_rows(manual_rows)
    _write_diagnostics(scored_rows, manual_rows, warnings, output_dir / "manual_evidence_diagnostics.md")

    counts = Counter(row["manual_review_label"] for row in scored_rows)
    print(f"Candidates scored: {len(scored_rows)}")
    print(f"Valid manual evidence rows counted: {sum(row['manual_evidence_rows_counted'] for row in scored_rows)}")
    for label, count in counts.most_common():
        print(f"{label}: {count}")
    print(f"Output directory: {output_dir}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Score manual public findings and promote supported agency-file review candidates.")
    parser.add_argument("--manual-findings", required=True)
    parser.add_argument("--deep-candidates", required=True)
    parser.add_argument("--reviewer-queue", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--min-high-priority-amount", type=float, default=1_000_000.0)
    return parser.parse_args()


if __name__ == "__main__":
    run(parse_args())
