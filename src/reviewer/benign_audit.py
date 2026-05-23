"""Adversarial audit helpers for benign fluid-review classifications."""

from __future__ import annotations

import csv
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

from src.reviewer.confirmation_classifier import (
    generic_benign_support_records,
    relationship_specific_benign_records,
    specific_benign_support_records,
)


QUALITY_STRONG = "strong_affirmative_public_support"
QUALITY_MODERATE = "moderate_affirmative_public_support"
QUALITY_WEAK = "weak_or_generic_support"
QUALITY_UNSUPPORTED = "unsupported_benign_default"
QUALITY_AGENCY = "needs_agency_file_review"


AUDIT_COLUMNS = [
    "candidate_id",
    "prime",
    "subawardee",
    "amount_at_issue",
    "amount_at_issue_source",
    "current_final_queue",
    "current_confirmation_status",
    "current_score",
    "benign_support_quality",
    "affirmative_benign_evidence_count",
    "generic_evidence_count",
    "negative_search_count",
    "contradiction_evidence_count",
    "recommended_reclassification",
    "reason",
    "top_3_supporting_sources",
    "top_3_remaining_questions",
]


def build_benign_audit_rows(
    final_rows: list[dict[str, Any]],
    evidence_rows: list[dict[str, Any]],
    negative_rows: list[dict[str, Any]],
    packet_rows: dict[str, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    packet_rows = packet_rows or {}
    evidence_by_id = _group(evidence_rows, "candidate_id")
    negative_by_id = _group(negative_rows, "candidate_id")
    audit_rows: list[dict[str, Any]] = []
    for row in final_rows:
        candidate_id = str(row.get("candidate_id", ""))
        evidence = evidence_by_id.get(candidate_id, [])
        negative = negative_by_id.get(candidate_id, [])
        packet = packet_rows.get(candidate_id, {})
        audit_rows.append(build_benign_audit_row(row, evidence, negative, packet))
    return audit_rows


def build_benign_audit_row(
    final_row: dict[str, Any],
    evidence_rows: list[dict[str, Any]],
    negative_rows: list[dict[str, Any]],
    packet: dict[str, Any] | None = None,
) -> dict[str, Any]:
    packet = packet or {}
    amount = _float(final_row.get("amount_at_issue"))
    current_queue = str(final_row.get("final_queue", ""))
    current_status = str(final_row.get("confirmation_status", ""))
    current_score = _float(final_row.get("final_fluid_score"))

    relationship_records = relationship_specific_benign_records(evidence_rows)
    specific_records = specific_benign_support_records(evidence_rows)
    corroborating_specific = [record for record in specific_records if record not in relationship_records]
    generic_records = generic_benign_support_records(evidence_rows)
    contradiction_records = [record for record in evidence_rows if _truthy(record.get("supports_contradiction"))]
    negative_count = len(negative_rows) + len([record for record in evidence_rows if str(record.get("evidence_type", "")) == "negative_search"])

    quality = benign_support_quality(amount, relationship_records, corroborating_specific, generic_records, current_queue)
    recommended = recommended_reclassification(current_queue, quality, amount, current_score)
    reason = audit_reason(quality, amount, current_score, relationship_records, corroborating_specific, generic_records, negative_count)

    return {
        "candidate_id": final_row.get("candidate_id", ""),
        "prime": final_row.get("prime_name", ""),
        "subawardee": final_row.get("subawardee_name", ""),
        "amount_at_issue": amount,
        "amount_at_issue_source": final_row.get("amount_at_issue_source", ""),
        "current_final_queue": current_queue,
        "current_confirmation_status": current_status,
        "current_score": current_score,
        "benign_support_quality": quality,
        "affirmative_benign_evidence_count": len(relationship_records) + len(corroborating_specific),
        "generic_evidence_count": len(generic_records),
        "negative_search_count": negative_count,
        "contradiction_evidence_count": len(contradiction_records),
        "recommended_reclassification": recommended,
        "reason": reason,
        "top_3_supporting_sources": " | ".join(_top_sources(relationship_records + corroborating_specific + generic_records)),
        "top_3_remaining_questions": " | ".join(_remaining_questions(packet, quality, amount, current_score, negative_count)),
    }


def benign_support_quality(
    amount: float,
    relationship_records: list[dict[str, Any]],
    corroborating_specific_records: list[dict[str, Any]],
    generic_records: list[dict[str, Any]],
    current_queue: str,
) -> str:
    if current_queue != "confirmed_benign_explanation":
        return QUALITY_AGENCY if amount >= 10_000_000 else QUALITY_UNSUPPORTED
    if amount >= 10_000_000 and not (relationship_records and corroborating_specific_records):
        return QUALITY_AGENCY
    if relationship_records and corroborating_specific_records:
        return QUALITY_STRONG
    if relationship_records:
        return QUALITY_MODERATE
    if corroborating_specific_records or generic_records:
        return QUALITY_WEAK
    return QUALITY_UNSUPPORTED


def recommended_reclassification(current_queue: str, quality: str, amount: float, current_score: float) -> str:
    if current_queue != "confirmed_benign_explanation":
        return current_queue
    if quality in {QUALITY_STRONG, QUALITY_MODERATE} and not (current_score > 0 and quality != QUALITY_STRONG):
        return "keep_confirmed_benign_explanation"
    if amount >= 10_000_000 or current_score > 0 or quality == QUALITY_AGENCY:
        return "agency_file_needed_not_publicly_confirmable"
    return "insufficient_public_evidence"


def false_negative_watchlist_rows(audit_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for row in audit_rows:
        if row.get("current_final_queue") != "confirmed_benign_explanation":
            continue
        quality = row.get("benign_support_quality")
        amount = _float(row.get("amount_at_issue"))
        score = _float(row.get("current_score"))
        affirmative_count = int(_float(row.get("affirmative_benign_evidence_count")))
        generic_count = int(_float(row.get("generic_evidence_count")))
        negative_count = int(_float(row.get("negative_search_count")))
        if quality in {QUALITY_WEAK, QUALITY_UNSUPPORTED}:
            rows.append(row)
        elif amount >= 10_000_000 and quality != QUALITY_STRONG:
            rows.append(row)
        elif score > 0 and quality != QUALITY_STRONG:
            rows.append(row)
        elif generic_count and not affirmative_count:
            rows.append(row)
        elif negative_count and not affirmative_count:
            rows.append(row)
    return rows


def audit_reason(
    quality: str,
    amount: float,
    score: float,
    relationship_records: list[dict[str, Any]],
    corroborating_specific_records: list[dict[str, Any]],
    generic_records: list[dict[str, Any]],
    negative_count: int,
) -> str:
    parts: list[str] = []
    if relationship_records:
        parts.append("relationship-specific spending record found")
    if corroborating_specific_records:
        parts.append("additional capability/relationship support found")
    if generic_records and not corroborating_specific_records:
        parts.append("generic entity or capability evidence only beyond relationship record")
    if not relationship_records and not corroborating_specific_records:
        parts.append("no affirmative relationship-specific benign evidence found")
    if amount >= 10_000_000 and quality != QUALITY_STRONG:
        parts.append("high-dollar candidate lacks stronger corroboration")
    if score > 0 and quality != QUALITY_STRONG:
        parts.append("positive score conflicts with benign closure")
    if negative_count == 0:
        parts.append("negative-search rows were not documented in output file")
    return "; ".join(parts)


def load_audit_inputs(fluid_dir: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], dict[str, dict[str, Any]]]:
    final_rows = _read_csv(fluid_dir / "final_candidates.csv")
    evidence_rows = _read_jsonl(fluid_dir / "evidence" / "live_public_evidence.jsonl")
    negative_rows = _read_csv(fluid_dir / "evidence" / "negative_searches.csv")
    packets = {}
    for path in (fluid_dir / "case_packets").glob("*.json"):
        data = json.loads(path.read_text(encoding="utf-8"))
        candidate_id = str(data.get("classification", {}).get("candidate_id", path.stem))
        packets[candidate_id] = data
    return final_rows, evidence_rows, negative_rows, packets


def write_audit_outputs(fluid_dir: Path) -> dict[str, Path]:
    final_rows, evidence_rows, negative_rows, packets = load_audit_inputs(fluid_dir)
    audit_rows = build_benign_audit_rows(final_rows, evidence_rows, negative_rows, packets)
    watchlist_rows = false_negative_watchlist_rows(audit_rows)
    audit_dir = fluid_dir / "audit"
    audit_dir.mkdir(parents=True, exist_ok=True)
    audit_csv = audit_dir / "benign_classification_audit.csv"
    audit_md = audit_dir / "benign_classification_audit.md"
    watch_csv = audit_dir / "false_negative_watchlist.csv"
    watch_md = audit_dir / "false_negative_watchlist.md"
    _write_csv(audit_csv, audit_rows)
    _write_csv(watch_csv, watchlist_rows)
    audit_md.write_text(_audit_markdown(audit_rows, watchlist_rows), encoding="utf-8")
    watch_md.write_text(_watchlist_markdown(watchlist_rows), encoding="utf-8")
    return {
        "audit_csv": audit_csv,
        "audit_md": audit_md,
        "watchlist_csv": watch_csv,
        "watchlist_md": watch_md,
    }


def _audit_markdown(audit_rows: list[dict[str, Any]], watchlist_rows: list[dict[str, Any]]) -> str:
    counts = Counter(str(row["benign_support_quality"]) for row in audit_rows)
    lines = [
        "# Benign Classification Audit",
        "",
        "Public-source anomaly triage audit only; this is not a finding or conclusion of wrongdoing.",
        "",
        "## Counts by benign_support_quality",
        "",
    ]
    for quality in [QUALITY_STRONG, QUALITY_MODERATE, QUALITY_WEAK, QUALITY_UNSUPPORTED, QUALITY_AGENCY]:
        lines.append(f"- `{quality}`: {counts.get(quality, 0)}")
    lines.extend(["", f"False-negative watchlist count: {len(watchlist_rows)}", "", "## Candidate Audit"])
    for row in audit_rows:
        lines.extend([
            "",
            f"### {row['candidate_id']}",
            f"- Prime -> subawardee: {row['prime']} -> {row['subawardee']}",
            f"- Amount: ${_float(row['amount_at_issue']):,.2f} ({row['amount_at_issue_source']})",
            f"- Current queue/status: `{row['current_final_queue']}` / `{row['current_confirmation_status']}`",
            f"- Score: {row['current_score']}",
            f"- Benign support quality: `{row['benign_support_quality']}`",
            f"- Recommended reclassification: `{row['recommended_reclassification']}`",
            f"- Reason: {row['reason']}",
            f"- Supporting sources: {row['top_3_supporting_sources'] or 'none'}",
            f"- Remaining questions: {row['top_3_remaining_questions'] or 'none'}",
        ])
    return "\n".join(lines) + "\n"


def _watchlist_markdown(watchlist_rows: list[dict[str, Any]]) -> str:
    lines = [
        "# False Negative Watchlist",
        "",
        "Public-source anomaly triage audit only; this is not a finding or conclusion of wrongdoing.",
        "",
        f"Watchlist candidates: {len(watchlist_rows)}",
    ]
    for row in watchlist_rows:
        lines.extend([
            "",
            f"## {row['candidate_id']}",
            f"- Prime -> subawardee: {row['prime']} -> {row['subawardee']}",
            f"- Amount: ${_float(row['amount_at_issue']):,.2f}",
            f"- Score/current queue: {row['current_score']} / `{row['current_final_queue']}`",
            f"- Benign support quality: `{row['benign_support_quality']}`",
            f"- Recommended reclassification: `{row['recommended_reclassification']}`",
            f"- Reason: {row['reason']}",
            f"- Supporting sources: {row['top_3_supporting_sources'] or 'none'}",
            f"- Remaining questions: {row['top_3_remaining_questions'] or 'none'}",
        ])
    return "\n".join(lines) + "\n"


def _top_sources(records: list[dict[str, Any]]) -> list[str]:
    values: list[str] = []
    seen: set[str] = set()
    for record in records:
        title = str(record.get("title", "") or record.get("snippet", "")).strip()
        source = str(record.get("source_name", "")).strip()
        url = _redact_url(str(record.get("url", "")).strip())
        value = " - ".join(part for part in [source, title, url] if part)
        if value and value not in seen:
            seen.add(value)
            values.append(value)
        if len(values) == 3:
            break
    return values


def _remaining_questions(packet: dict[str, Any], quality: str, amount: float, score: float, negative_count: int) -> list[str]:
    questions = list(packet.get("agency_file_questions", []) or [])
    if amount >= 10_000_000 and quality != QUALITY_STRONG:
        questions.insert(0, "Can the agency file corroborate the high-dollar prime/subawardee relationship and scope?")
    if score > 0 and quality != QUALITY_STRONG:
        questions.insert(0, "Why did positive risk score remain after benign closure?")
    if negative_count == 0:
        questions.insert(0, "Were negative searches completed and documented for this specific relationship?")
    return [str(question) for question in questions[:3]]


def _read_csv(path: Path) -> list[dict[str, Any]]:
    if not path.exists() or path.stat().st_size == 0:
        return []
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def _write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=AUDIT_COLUMNS)
        writer.writeheader()
        for row in rows:
            writer.writerow({column: row.get(column, "") for column in AUDIT_COLUMNS})


def _group(rows: list[dict[str, Any]], key: str) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        grouped.setdefault(str(row.get(key, "")), []).append(row)
    return grouped


def _float(value: Any) -> float:
    try:
        return float(str(value).replace(",", "") or 0)
    except (TypeError, ValueError):
        return 0.0


def _truthy(value: Any) -> bool:
    return str(value).strip().lower() in {"true", "1", "yes", "y"}


def _redact_url(url: str) -> str:
    if not url:
        return ""
    return re.sub(r"([?&](?:api_key|key)=)[^&]+", r"\1[redacted]", url, flags=re.IGNORECASE)
