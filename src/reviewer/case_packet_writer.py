"""Final output and case-packet writer for the fluid review pipeline."""

from __future__ import annotations

import csv
import json
from collections import Counter
from pathlib import Path
from typing import Any

from src.reviewer.confirmation_classifier import (
    AGENCY_FILE_QUESTIONS,
    DISCLAIMER,
    FINAL_STATUSES,
    ClassificationResult,
    markdown_contains_forbidden_conclusion_language,
)
from src.reviewer.source_registry import GOOGLE_CSE_VENDOR_RESTRICTION_SUMMARY


FINAL_COLUMNS = [
    "rank",
    "candidate_id",
    "candidate_type",
    "source_pipeline",
    "prime_name",
    "subawardee_name",
    "matched_prime_piid",
    "awarding_sub_agency",
    "amount_at_issue",
    "amount_at_issue_source",
    "amount_reconciliation_status",
    "automated_review_label",
    "confirmation_status",
    "final_queue",
    "final_fluid_score",
    "source_coverage_complete",
    "amount_provenance_clean",
    "materiality_threshold_met",
    "confirmed_public_records_count",
    "source_families_count",
    "benign_explanations_tested_count",
    "final_promotion_gate_result",
    "recommended_conservative_next_step",
    "gate_failures",
]


def write_final_outputs(
    *,
    output_dir: Path,
    candidates: list[dict[str, Any]],
    auto_rows: list[dict[str, Any]],
    evidence_rows: list[dict[str, Any]],
    negative_rows: list[dict[str, Any]],
    coverage_rows: list[dict[str, Any]],
    classifications: list[ClassificationResult],
    run_id: str,
) -> dict[str, Path]:
    fluid_dir = output_dir / "fluid_review"
    queue_dir = fluid_dir / "queues"
    packet_dir = fluid_dir / "case_packets"
    evidence_dir = fluid_dir / "evidence"
    for path in [fluid_dir, queue_dir, packet_dir, evidence_dir]:
        path.mkdir(parents=True, exist_ok=True)

    candidates_by_id = {_first(row, "candidate_id"): row for row in candidates}
    auto_by_id = {_first(row, "candidate_id"): row for row in auto_rows}
    evidence_by_id = _group_by_candidate(evidence_rows)
    negative_by_id = _group_by_candidate(negative_rows)

    final_rows = []
    for classification in sorted(classifications, key=lambda c: (-c.final_fluid_score, c.candidate_id)):
        row = classification.to_row(candidates_by_id.get(classification.candidate_id, {}), auto_by_id.get(classification.candidate_id, {}))
        final_rows.append(row)
    for idx, row in enumerate(final_rows, 1):
        row["rank"] = idx

    paths: dict[str, Path] = {}
    paths["final_summary_csv"] = fluid_dir / "final_summary.csv"
    summary_rows = _summary_rows(classifications, queue_dir)
    write_csv(paths["final_summary_csv"], summary_rows)

    paths["final_candidates_csv"] = fluid_dir / "final_candidates.csv"
    write_csv(paths["final_candidates_csv"], final_rows, FINAL_COLUMNS)

    paths["final_candidates_md"] = fluid_dir / "final_candidates.md"
    write_final_candidates_markdown(paths["final_candidates_md"], final_rows)

    paths["final_summary_md"] = fluid_dir / "final_summary.md"
    write_summary_markdown(paths["final_summary_md"], summary_rows, final_rows, run_id, coverage_rows)

    paths["agency_file_questions"] = fluid_dir / "agency_file_questions.csv"
    write_csv(paths["agency_file_questions"], _agency_question_rows(classifications))

    for status in FINAL_STATUSES:
        queue_rows = [row for row in final_rows if row.get("final_queue") == status]
        queue_path = queue_dir / f"{status}.csv"
        paths[f"queue_{status}"] = queue_path
        write_csv(queue_path, queue_rows, FINAL_COLUMNS)

    for classification in classifications:
        candidate = candidates_by_id.get(classification.candidate_id, {})
        auto = auto_by_id.get(classification.candidate_id, {})
        evidence = evidence_by_id.get(classification.candidate_id, [])
        negative = negative_by_id.get(classification.candidate_id, [])
        packet_base = _safe_filename(classification.candidate_id or "candidate")
        md_path = packet_dir / f"{packet_base}.md"
        json_path = packet_dir / f"{packet_base}.json"
        write_case_packet(md_path, classification, candidate, auto, evidence, negative)
        write_case_packet_json(json_path, classification, candidate, auto, evidence, negative)
        paths[f"packet_md_{classification.candidate_id}"] = md_path
        paths[f"packet_json_{classification.candidate_id}"] = json_path

    return paths


def write_case_packet(
    path: Path,
    classification: ClassificationResult,
    candidate: dict[str, Any],
    auto_row: dict[str, Any],
    evidence_rows: list[dict[str, Any]],
    negative_rows: list[dict[str, Any]],
) -> None:
    confirmed = [
        row for row in evidence_rows
        if str(row.get("evidence_type", "")).startswith("confirmed_")
    ]
    candidate_type = _first(candidate, "candidate_type").lower()
    is_prime_only = candidate_type == "prime_award_profile"
    source_pipeline = _first(candidate, "source_pipeline") or "fluid_relationship"

    lines = [
        "# Procurement-Integrity Review Candidate Packet",
        "",
        "Disclaimer:",
        DISCLAIMER,
        "",
        "## 1. Candidate Identity",
        f"- candidate_id: {_first(candidate, 'candidate_id') or classification.candidate_id}",
        f"- candidate_type: {_first(candidate, 'candidate_type') or 'relationship'}",
        f"- source_pipeline: {source_pipeline}",
        f"- prime: {_first(candidate, 'prime_name', 'prime_awardee_name', 'recipient_name')}",
    ]
    if is_prime_only:
        piid_disp = _first(candidate, 'matched_prime_piid', 'piid', 'amount_at_issue_piid')
        amount_disp = _first(candidate, 'amount_at_issue')
        sub_agency_disp = _first(candidate, 'awarding_sub_agency', 'dhs_component', 'subagency_name', 'awarding_subagency_name')
        lines.append(f"- Prime award: PIID {piid_disp}, amount ${amount_disp}, awarding sub-agency {sub_agency_disp}")
        lines.append(f"- UEIs: prime={_first(candidate, 'prime_uei', 'prime_awardee_uei', 'recipient_uei')}")
    else:
        lines.append(f"- subawardee: {_first(candidate, 'subawardee_name', 'subawardee_entity_name')}")
        lines.append(f"- UEIs: prime={_first(candidate, 'prime_uei', 'prime_awardee_uei', 'recipient_uei')}; subawardee={_first(candidate, 'subawardee_uei', 'subawardee_entity_uei', 'uei')}")
    lines.extend([
        f"- PIID / award keys: {_first(candidate, 'matched_prime_piid', 'prime_award_piid', 'piid')} / {_first(candidate, 'matched_prime_award_unique_key', 'prime_award_unique_key', 'contract_award_unique_key')}",
        f"- DHS component: {_first(candidate, 'dhs_component', 'subagency_name', 'awarding_subagency_name', 'awarding_sub_agency')}",
        f"- corrected amount_at_issue: {_first(candidate, 'amount_at_issue')}",
        f"- amount_at_issue_source: {_first(candidate, 'amount_at_issue_source')}",
        f"- amount reconciliation status: {_first(candidate, 'amount_reconciliation_status')}",
        "",
    ])
    if is_prime_only:
        lit_signals = _first(candidate, 'ardent_profile_lit_signals')
        ardent_score = _first(candidate, 'ardent_profile_score')
        if ardent_score or lit_signals:
            lines.extend([
                "## 1a. Ardent-profile signal context",
                f"- ardent_profile_score: {ardent_score}",
                f"- lit signals: {lit_signals}",
                "",
            ])
    lines.extend([
        "## 2. Pipeline Path",
        f"- Suspicion label: {_first(candidate, 'recommended_label', 'current_tier', 'flag_groups_hit')}",
        f"- Automated reviewer label: {classification.automated_review_label}",
        f"- Confirmation status: {classification.confirmation_status}",
        f"- Final queue: {classification.final_queue}",
        f"- Final score: {classification.final_fluid_score}",
        "",
        "## 3. Confirmation Checklist",
        f"- Source coverage complete: {'yes' if classification.source_coverage_complete else 'no'}",
        f"- Amount provenance clean: {'yes' if classification.amount_provenance_clean else 'no'}",
        f"- Materiality threshold met: {'yes' if classification.materiality_threshold_met else 'no'}",
        f"- Confirmed public records count: {classification.confirmed_public_records_count}",
        f"- Source families count: {classification.source_families_count}",
        f"- Benign explanations tested: {classification.benign_explanations_tested_count}",
        f"- Final promotion gate result: {classification.final_promotion_gate_result}",
        "",
        "## 4. Confirmed via Public Records",
    ])
    lines.extend(_evidence_lines(confirmed, empty="- No confirmed public-record items were available in this packet."))
    lines.extend(["", "## 5. Hypotheses Requiring Verification"])
    lines.extend(_plain_lines(classification.hypotheses_requiring_verification, "- No hypotheses are listed."))
    lines.extend(["", "## 6. Not Found Despite Searching"])
    lines.extend(_negative_table(negative_rows))
    lines.extend(["", "## 7. Benign Explanations Tested"])
    lines.extend(_benign_table(classification.benign_explanations))
    lines.extend(["", "## 8. Public-Record Contradictions or Gaps"])
    lines.extend(_plain_lines(classification.public_record_contradictions + classification.public_record_gaps, "- No documented contradiction or gap items were listed."))
    lines.extend(["", "## 9. Agency-File Questions"])
    lines.extend(_plain_lines(classification.agency_file_questions or AGENCY_FILE_QUESTIONS, "- No agency-file questions listed."))
    lines.extend([
        "",
        "## 10. Recommended Conservative Next Step",
        f"- {classification.recommended_conservative_next_step}",
        "",
        "## 11. Evidence Appendix",
    ])
    lines.extend(_evidence_lines(evidence_rows, empty="- No evidence records available."))
    _write_safe_markdown(path, "\n".join(lines) + "\n")


def write_case_packet_json(
    path: Path,
    classification: ClassificationResult,
    candidate: dict[str, Any],
    auto_row: dict[str, Any],
    evidence_rows: list[dict[str, Any]],
    negative_rows: list[dict[str, Any]],
) -> None:
    payload = {
        "disclaimer": DISCLAIMER,
        "classification": classification.to_row(candidate, auto_row),
        "candidate": candidate,
        "automated_reviewer": auto_row,
        "benign_explanations_tested": classification.benign_explanations,
        "hypotheses_requiring_verification": classification.hypotheses_requiring_verification,
        "not_found_despite_searching": negative_rows,
        "agency_file_questions": classification.agency_file_questions,
        "evidence": evidence_rows,
    }
    path.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")


def write_final_candidates_markdown(path: Path, rows: list[dict[str, Any]]) -> None:
    lines = [
        "# Final Fluid Review Candidates",
        "",
        DISCLAIMER,
        "",
    ]
    if not rows:
        lines.append("- No final candidates were produced.")
    for row in rows:
        ctype = str(row.get("candidate_type", "")).lower()
        if ctype == "prime_award_profile":
            identity = (
                f"- Prime award: {row.get('prime_name', '')} — PIID {row.get('matched_prime_piid', '')}, "
                f"${row.get('amount_at_issue', '')}, awarding sub-agency {row.get('awarding_sub_agency', '')}"
            )
        else:
            identity = f"- Prime -> subawardee: {row.get('prime_name', '')} -> {row.get('subawardee_name', '')}"
        lines.extend([
            f"## {row.get('rank')}. {row.get('candidate_id')}",
            identity,
            f"- source_pipeline: `{row.get('source_pipeline', 'fluid_relationship')}`",
            f"- Confirmation status: `{row.get('confirmation_status', '')}`",
            f"- Final queue: `{row.get('final_queue', '')}`",
            f"- Final fluid score: {row.get('final_fluid_score', '')}",
            f"- Recommended next step: {row.get('recommended_conservative_next_step', '')}",
            "",
        ])
    _write_safe_markdown(path, "\n".join(lines))


def write_summary_markdown(
    path: Path,
    summary_rows: list[dict[str, Any]],
    final_rows: list[dict[str, Any]],
    run_id: str,
    coverage_rows: list[dict[str, Any]] | None = None,
) -> None:
    lines = [
        "# Fluid Procurement-Integrity Review Summary",
        "",
        DISCLAIMER,
        "",
        f"- Run id: {run_id}",
        f"- Candidates finalized: {len(final_rows):,}",
        "",
        "## Source Provider Notes",
        "",
    ]
    provider_note = _provider_note(coverage_rows or [])
    lines.append(f"- {provider_note}" if provider_note else "- No provider warnings recorded.")
    lines.extend([
        "",
        "## Counts by Final Queue",
        "",
        "| Final queue | Count |",
        "|---|---:|",
    ])
    for row in summary_rows:
        lines.append(f"| `{row.get('final_queue')}` | {row.get('count')} |")
    lines.extend(["", "## Top Candidates", ""])
    if not final_rows:
        lines.append("- No candidates available.")
    for row in final_rows[:10]:
        lines.append(
            f"- `{row.get('candidate_id')}`: `{row.get('confirmation_status')}`, "
            f"score {row.get('final_fluid_score')}, next step {row.get('recommended_conservative_next_step')}."
        )
    _write_safe_markdown(path, "\n".join(lines))


def _provider_note(coverage_rows: list[dict[str, Any]]) -> str:
    for row in coverage_rows:
        if (
            row.get("google_cse_provider_status") == "unavailable_vendor_restriction"
            and row.get("google_cse_error_category") == "api_not_available_to_project"
            and row.get("serpapi_success") in {True, "True", "true", "1", 1}
        ):
            return GOOGLE_CSE_VENDOR_RESTRICTION_SUMMARY
    return ""


def write_csv(path: Path, rows: list[dict[str, Any]], preferred_columns: list[str] | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    columns = list(preferred_columns or [])
    for row in rows:
        for key in row.keys():
            if key not in columns:
                columns.append(key)
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def _summary_rows(classifications: list[ClassificationResult], queue_dir: Path) -> list[dict[str, Any]]:
    counts = Counter(c.final_queue for c in classifications)
    return [
        {
            "final_queue": status,
            "count": counts.get(status, 0),
            "queue_path": str(queue_dir / f"{status}.csv"),
        }
        for status in FINAL_STATUSES
    ]


def _agency_question_rows(classifications: list[ClassificationResult]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for classification in classifications:
        for question in classification.agency_file_questions:
            rows.append({
                "candidate_id": classification.candidate_id,
                "final_queue": classification.final_queue,
                "question": question,
            })
    return rows


def _evidence_lines(rows: list[dict[str, Any]], *, empty: str) -> list[str]:
    if not rows:
        return [empty]
    lines = []
    for row in rows:
        source = _first(row, "source_name")
        title = _first(row, "title") or _first(row, "snippet")
        url = _first(row, "url")
        evidence_type = _first(row, "evidence_type")
        if url:
            lines.append(f"- `{evidence_type}` {source}: [{title}]({url})")
        else:
            lines.append(f"- `{evidence_type}` {source}: {title}")
    return lines


def _plain_lines(items: list[str], empty: str) -> list[str]:
    if not items:
        return [empty]
    return [f"- {item}" for item in items]


def _negative_table(rows: list[dict[str, Any]]) -> list[str]:
    lines = ["| Query | Provider | What was not found | Limitation |", "|---|---|---|---|"]
    if not rows:
        lines.append("|  |  | No negative-search rows were documented. |  |")
        return lines
    for row in rows:
        lines.append(
            f"| {_escape(_first(row, 'query'))} | {_escape(_first(row, 'provider'))} | "
            f"{_escape(_first(row, 'what_was_not_found'))} | {_escape(_first(row, 'limitation'))} |"
        )
    return lines


def _benign_table(rows: list[dict[str, str]]) -> list[str]:
    lines = ["| Explanation | Evidence for | Evidence against | Result |", "|---|---|---|---|"]
    for row in rows:
        lines.append(
            f"| {_escape(row.get('explanation', ''))} | {_escape(row.get('evidence_for', ''))} | "
            f"{_escape(row.get('evidence_against', ''))} | {_escape(row.get('result', ''))} |"
        )
    return lines


def _write_safe_markdown(path: Path, text: str) -> None:
    violations = markdown_contains_forbidden_conclusion_language(text)
    if violations:
        raise ValueError(f"Forbidden conclusion language in markdown output: {violations}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _group_by_candidate(rows: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        grouped.setdefault(_first(row, "candidate_id"), []).append(row)
    return grouped


def _safe_filename(value: str) -> str:
    safe = "".join(ch if ch.isalnum() or ch in {"-", "_"} else "_" for ch in value.strip())
    return safe[:120] or "candidate"


def _escape(value: str) -> str:
    return (value or "").replace("|", "\\|").replace("\n", " ")


def _first(row: dict[str, Any], *keys: str) -> str:
    lower = {str(k).lower(): k for k in row.keys()}
    for key in keys:
        actual = lower.get(key.lower())
        if actual is not None:
            value = str(row.get(actual, "") or "").strip()
            if value and value.lower() not in {"nan", "none", "null", "<na>"}:
                return value
    return ""
