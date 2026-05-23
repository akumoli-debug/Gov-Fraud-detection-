#!/usr/bin/env python3
"""Integrated DHS public-source evidence review pipeline.

This orchestrates the normal contract triage, amount reconciliation, automated
public evidence review, and final routed review queues. It is public-source
anomaly triage only; it does not produce fraud findings or conclusions of
wrongdoing.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.amount_reconciliation import is_entity_candidate, is_relationship_candidate, parse_amount, reconcile_dataframe
from src.triage_features import top_review_candidates
from workflows import build_public_corroboration_worklist
from workflows import check_amount_reconciliation
from workflows import run_prime_award_triage
from workflows import run_subaward_network_triage
from src.reviewer.auto_public_review import review_candidates


SAFETY_DISCLAIMER = (
    "These are public-source anomaly triage and procurement-integrity review candidates only. "
    "They are not fraud findings or conclusions of wrongdoing."
)

QUEUE_LABELS = [
    "public_record_contradiction_review_needed",
    "public_record_gap_agency_file_needed",
    "downgrade_public_records_support_benign_explanation",
    "amount_or_award_linkage_data_quality_issue",
    "public_records_support_basic_relationship",
    "unresolved_public_evidence_deeper_review_needed",
]

QUEUE_FILENAMES = {
    "public_record_contradiction_review_needed": "public_record_contradiction_review_needed.csv",
    "public_record_gap_agency_file_needed": "public_record_gap_agency_file_needed.csv",
    "downgrade_public_records_support_benign_explanation": "downgraded_public_records_support_benign_explanation.csv",
    "amount_or_award_linkage_data_quality_issue": "amount_or_award_linkage_data_quality_issue.csv",
    "public_records_support_basic_relationship": "public_records_support_basic_relationship.csv",
    "unresolved_public_evidence_deeper_review_needed": "unresolved_public_evidence_deeper_review_needed.csv",
}

LABEL_WEIGHTS = {
    "public_record_contradiction_review_needed": 30,
    "public_record_gap_agency_file_needed": 15,
    "unresolved_public_evidence_deeper_review_needed": 5,
    "downgrade_public_records_support_benign_explanation": -50,
    "amount_or_award_linkage_data_quality_issue": -60,
    "public_records_support_basic_relationship": 0,
}

SUBSTANTIVE_LABELS = {
    "public_record_contradiction_review_needed",
    "public_record_gap_agency_file_needed",
    "unresolved_public_evidence_deeper_review_needed",
}

ROUTE_RANK = {
    "public_record_contradiction_review_needed": 0,
    "public_record_gap_agency_file_needed": 1,
    "unresolved_public_evidence_deeper_review_needed": 2,
    "public_records_support_basic_relationship": 3,
    "downgrade_public_records_support_benign_explanation": 4,
    "amount_or_award_linkage_data_quality_issue": 5,
}

FINAL_COLUMNS = [
    "rank",
    "candidate_id",
    "candidate_type",
    "prime_name",
    "subawardee_name",
    "matched_prime_piid",
    "amount_at_issue",
    "amount_at_issue_source",
    "amount_reconciliation_status",
    "automated_review_label",
    "auto_review_priority_score",
    "final_priority_score",
    "strongest_public_support",
    "strongest_public_gap",
    "strongest_public_contradiction",
    "negative_searches_completed",
    "recommended_next_step",
    "sources_skipped",
    "evidence_count",
]


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _clean(value: Any) -> str:
    text = str(value or "").strip()
    return "" if text.lower() in {"nan", "none", "null", "<na>"} else text


def _first(row: dict[str, Any] | pd.Series, *keys: str) -> str:
    data = row.to_dict() if isinstance(row, pd.Series) else row
    lower = {str(k).lower(): k for k in data.keys()}
    for key in keys:
        actual = lower.get(key.lower())
        if actual is not None:
            value = _clean(data.get(actual))
            if value:
                return value
    return ""


def _as_float(value: Any, default: float = 0.0) -> float:
    amount = parse_amount(value)
    if amount is not None:
        return amount
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _fmt_amount(value: Any) -> str:
    amount = _as_float(value, default=0.0)
    return f"${amount:,.0f}" if amount else ""


def normalize_review_label(label: Any) -> str:
    text = _clean(label)
    if text == "downgraded_public_records_support_benign_explanation":
        return "downgrade_public_records_support_benign_explanation"
    if text in QUEUE_LABELS:
        return text
    return "unresolved_public_evidence_deeper_review_needed"


def normalize_candidate_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Add canonical columns consumed by the automated reviewer."""
    result = df.copy()
    if result.empty:
        return result

    def set_if_missing(target: str, sources: list[str]) -> None:
        if target not in result.columns:
            result[target] = ""
        for source in sources:
            if source in result.columns:
                missing = result[target].astype(str).str.strip().isin({"", "nan", "None", "<NA>"})
                result.loc[missing, target] = result.loc[missing, source].fillna("").astype(str)

    set_if_missing("prime_name", ["prime_awardee_name", "recipient_name", "entity_name"])
    set_if_missing("prime_uei", ["prime_awardee_uei", "recipient_uei"])
    set_if_missing("subawardee_name", ["subawardee_entity_name"])
    set_if_missing("subawardee_uei", ["subawardee_entity_uei", "entity_uei"])
    set_if_missing("matched_prime_piid", ["prime_award_piid", "piid", "amount_at_issue_piid"])
    set_if_missing("is_dhs_linked", ["dhs_contract"])
    return result


def export_corrected_review_candidates(
    candidates: pd.DataFrame,
    *,
    relationship_only: bool = True,
    min_amount: float | None = None,
    top_n: int | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Reconcile amount provenance and export the selected review set."""
    if candidates.empty:
        return candidates.copy(), pd.DataFrame()

    reconciled, warnings = reconcile_dataframe(candidates)
    if relationship_only:
        mask = reconciled.apply(lambda row: is_relationship_candidate(row) and not is_entity_candidate(row), axis=1)
        reconciled = reconciled[mask].copy()
    if min_amount is not None and "amount_at_issue" in reconciled.columns:
        amounts = pd.to_numeric(reconciled["amount_at_issue"], errors="coerce").fillna(0)
        reconciled = reconciled[amounts >= float(min_amount)].copy()

    reconciled = normalize_candidate_columns(reconciled)
    if not reconciled.empty:
        try:
            selected = top_review_candidates(reconciled, top_n=top_n or len(reconciled))
        except Exception:
            sort_cols = [c for c in ["priority_score", "anomaly_score", "amount_at_issue"] if c in reconciled.columns]
            selected = reconciled.sort_values(sort_cols, ascending=False) if sort_cols else reconciled
            if top_n is not None:
                selected = selected.head(max(top_n, 0))
    else:
        selected = reconciled
    return selected.reset_index(drop=True), warnings


def final_priority_score(row: dict[str, Any]) -> float:
    label = normalize_review_label(row.get("automated_review_label", ""))
    base = _as_float(row.get("auto_review_priority_score", row.get("overall_review_priority_score", 0)), default=0.0)
    score = base + LABEL_WEIGHTS.get(label, 0)
    status = _clean(row.get("amount_reconciliation_status")).lower()
    if any(term in status for term in ["mismatch", "unresolved"]):
        score -= 40
    amount = _as_float(row.get("amount_at_issue"), default=0.0)
    if amount > 1_000_000:
        score += 10
    if amount > 10_000_000:
        score += 10
    return round(score, 2)


def route_review_results(result_rows: list[dict[str, Any]], *, top_n: int = 10) -> tuple[list[dict[str, Any]], dict[str, list[dict[str, Any]]]]:
    queues: dict[str, list[dict[str, Any]]] = {label: [] for label in QUEUE_LABELS}
    routed: list[dict[str, Any]] = []
    for raw in result_rows:
        row = dict(raw)
        label = normalize_review_label(row.get("automated_review_label", ""))
        row["automated_review_label"] = label
        row["auto_review_priority_score"] = _as_float(
            row.get("auto_review_priority_score", row.get("overall_review_priority_score", 0)),
            default=0.0,
        )
        row["final_priority_score"] = final_priority_score(row)
        queues[label].append(row)
        routed.append(row)

    for label, rows in queues.items():
        rows.sort(key=lambda r: (-float(r.get("final_priority_score", 0) or 0), str(r.get("candidate_id", ""))))

    top_candidates = [r for r in routed if normalize_review_label(r.get("automated_review_label")) in SUBSTANTIVE_LABELS]
    top_candidates.sort(
        key=lambda r: (
            ROUTE_RANK.get(normalize_review_label(r.get("automated_review_label")), 99),
            -float(r.get("final_priority_score", 0) or 0),
            str(r.get("candidate_id", "")),
        )
    )
    for idx, row in enumerate(top_candidates[:top_n], 1):
        row["rank"] = idx
    return top_candidates[:top_n], queues


def source_coverage_summary(result_rows: list[dict[str, Any]], neg_rows: list[dict[str, Any]]) -> dict[str, Any]:
    skipped: set[str] = set()
    for row in result_rows:
        for source in str(row.get("sources_skipped", "")).split(";"):
            source = source.strip()
            if source:
                skipped.add(source)
    statuses = Counter(str(row.get("status", "")) for row in neg_rows)
    completed = sum(1 for row in neg_rows if str(row.get("status", "")) == "checked")
    offline = sum(1 for row in neg_rows if str(row.get("status", "")) == "offline_search_url_generated")
    return {
        "skipped_sources": sorted(skipped),
        "negative_search_rows": len(neg_rows),
        "negative_searches_checked": completed,
        "offline_search_urls_generated": offline,
        "negative_search_status_counts": dict(statuses),
        "all_sources_attempted": not skipped and offline == 0,
    }


def amount_reconciliation_summary(candidates: pd.DataFrame, warnings: pd.DataFrame) -> dict[str, int]:
    relevant_warnings = warnings
    if not candidates.empty and not warnings.empty and "candidate_id" in candidates.columns and "candidate_id" in warnings.columns:
        candidate_ids = set(candidates["candidate_id"].fillna("").astype(str))
        relevant_warnings = warnings[warnings["candidate_id"].fillna("").astype(str).isin(candidate_ids)].copy()
    status_counts: Counter[str] = Counter()
    if not candidates.empty and "amount_reconciliation_status" in candidates.columns:
        status_counts.update(candidates["amount_reconciliation_status"].fillna("").astype(str))
    warning_text = relevant_warnings.get("warning", pd.Series(dtype="object")).astype(str) if not relevant_warnings.empty else pd.Series(dtype="object")
    return {
        "candidates_checked": int(len(candidates)),
        "warnings": int(len(relevant_warnings)),
        "mismatches": int(warning_text.str.contains("different award key/piid|PIID|mismatch", case=False, regex=True).sum()) if not warning_text.empty else 0,
        "unresolved": int(warning_text.str.contains("missing|unresolved", case=False, regex=True).sum()) if not warning_text.empty else 0,
        "ok": int(status_counts.get("ok", 0) + status_counts.get("clean_reconciled", 0)),
        "corrected": int(status_counts.get("corrected", 0)),
    }


def _write_csv_rows(path: Path, rows: list[dict[str, Any]], preferred_columns: list[str] | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    columns: list[str] = []
    if preferred_columns:
        columns.extend(preferred_columns)
    for row in rows:
        for key in row.keys():
            if key not in columns:
                columns.append(key)
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, default=str) + "\n")


def write_final_outputs(
    *,
    output_dir: Path,
    candidates_considered: int,
    candidates_reviewed: int,
    selected_candidates: pd.DataFrame,
    result_rows: list[dict[str, Any]],
    top_candidates: list[dict[str, Any]],
    queues: dict[str, list[dict[str, Any]]],
    evidence_rows: list[dict[str, Any]],
    negative_rows: list[dict[str, Any]],
    amount_summary: dict[str, int],
    coverage_summary: dict[str, Any],
    run_at: str,
    offline: bool = False,
) -> dict[str, Path]:
    integrated_dir = output_dir / "integrated_review"
    queue_dir = integrated_dir / "queues"
    evidence_dir = integrated_dir / "evidence"
    integrated_dir.mkdir(parents=True, exist_ok=True)
    queue_dir.mkdir(parents=True, exist_ok=True)
    evidence_dir.mkdir(parents=True, exist_ok=True)

    paths: dict[str, Path] = {}
    paths["auto_results"] = integrated_dir / "auto_public_review_results.csv"
    _write_csv_rows(paths["auto_results"], result_rows)
    paths["evidence_jsonl"] = evidence_dir / "auto_public_review_evidence.jsonl"
    _write_jsonl(paths["evidence_jsonl"], evidence_rows)
    paths["negative_searches"] = evidence_dir / "auto_public_review_negative_searches.csv"
    _write_csv_rows(paths["negative_searches"], negative_rows)

    for label in QUEUE_LABELS:
        path = queue_dir / QUEUE_FILENAMES[label]
        paths[f"queue_{label}"] = path
        rows = queues.get(label, [])
        for idx, row in enumerate(rows, 1):
            row.setdefault("rank", idx)
        _write_csv_rows(path, rows, FINAL_COLUMNS)

    paths["final_top_csv"] = integrated_dir / "final_top_candidates.csv"
    _write_csv_rows(paths["final_top_csv"], top_candidates, FINAL_COLUMNS)

    paths["final_summary_csv"] = integrated_dir / "final_review_summary.csv"
    summary_rows = [
        {
            "automated_review_label": label,
            "count": len(queues.get(label, [])),
            "queue_path": str(queue_dir / QUEUE_FILENAMES[label]),
            "substantive_review_queue": label in SUBSTANTIVE_LABELS,
        }
        for label in QUEUE_LABELS
    ]
    _write_csv_rows(paths["final_summary_csv"], summary_rows)

    paths["final_top_md"] = integrated_dir / "final_top_candidates.md"
    write_final_top_markdown(paths["final_top_md"], top_candidates)

    paths["final_summary_md"] = integrated_dir / "final_review_summary.md"
    write_final_summary_markdown(
        paths["final_summary_md"],
        candidates_considered=candidates_considered,
        candidates_reviewed=candidates_reviewed,
        selected_candidates=selected_candidates,
        queues=queues,
        top_candidates=top_candidates,
        amount_summary=amount_summary,
        coverage_summary=coverage_summary,
        run_at=run_at,
        offline=offline,
    )
    return paths


def write_final_top_markdown(path: Path, top_candidates: list[dict[str, Any]]) -> None:
    lines = [
        "# Final Top Routed Candidates",
        "",
        SAFETY_DISCLAIMER,
        "",
    ]
    if not top_candidates:
        lines.append("- No substantive final candidates available.")
    for idx, row in enumerate(top_candidates, 1):
        rank = row.get("rank", idx)
        lines.extend(
            [
                f"## {rank}. {row.get('candidate_id', '')}",
                f"- Prime -> subawardee: {_clean(row.get('prime_name'))} -> {_clean(row.get('subawardee_name'))}",
                f"- Matched PIID: {_clean(row.get('matched_prime_piid'))}",
                f"- Corrected amount at issue: {_fmt_amount(row.get('amount_at_issue'))}",
                f"- Amount source: {_clean(row.get('amount_at_issue_source'))}",
                f"- Amount reconciliation status: {_clean(row.get('amount_reconciliation_status'))}",
                f"- Automated review label: `{normalize_review_label(row.get('automated_review_label'))}`",
                f"- Final priority score: {row.get('final_priority_score', '')}",
                f"- Strongest public support: {_clean(row.get('strongest_public_support'))}",
                f"- Strongest public gap: {_clean(row.get('strongest_public_gap'))}",
                f"- Strongest public contradiction: {_clean(row.get('strongest_public_contradiction'))}",
                f"- Negative searches completed: {_clean(row.get('negative_searches_completed'))}",
                f"- Recommended next step: {_clean(row.get('recommended_next_step'))}",
                "",
            ]
        )
    path.write_text("\n".join(lines), encoding="utf-8")


def write_final_summary_markdown(
    path: Path,
    *,
    candidates_considered: int,
    candidates_reviewed: int,
    selected_candidates: pd.DataFrame,
    queues: dict[str, list[dict[str, Any]]],
    top_candidates: list[dict[str, Any]],
    amount_summary: dict[str, int],
    coverage_summary: dict[str, Any],
    run_at: str,
    offline: bool,
) -> None:
    lines = [
        "# Integrated Review Pipeline Summary",
        "",
        f"- Run at: {run_at}",
        f"- Mode: {'offline' if offline else 'live/available clients'}",
        f"- Total candidates considered: {candidates_considered:,}",
        f"- Total candidates reviewed: {candidates_reviewed:,}",
        "",
        "## Counts by automated_review_label",
        "",
        "| Label | Count |",
        "|---|---:|",
    ]
    for label in QUEUE_LABELS:
        lines.append(f"| `{label}` | {len(queues.get(label, [])):,} |")

    lines.extend(["", "## Top 10 Final Routed Candidates", ""])
    if not top_candidates:
        lines.append("- No substantive final candidates available.")
    for idx, row in enumerate(top_candidates[:10], 1):
        lines.append(
            f"- {idx}. `{row.get('candidate_id', '')}`: {_clean(row.get('prime_name'))} -> "
            f"{_clean(row.get('subawardee_name'))}; `{normalize_review_label(row.get('automated_review_label'))}`; "
            f"final priority {row.get('final_priority_score', '')}; amount {_fmt_amount(row.get('amount_at_issue'))}."
        )

    lines.extend(["", "## Source Coverage Summary", ""])
    lines.append(f"- Negative-search rows: {coverage_summary.get('negative_search_rows', 0):,}")
    lines.append(f"- Negative searches checked live: {coverage_summary.get('negative_searches_checked', 0):,}")
    lines.append(f"- Offline search URLs generated: {coverage_summary.get('offline_search_urls_generated', 0):,}")
    lines.append(f"- All sources attempted: {'yes' if coverage_summary.get('all_sources_attempted') else 'no'}")

    lines.extend(["", "## Skipped Sources", ""])
    skipped = coverage_summary.get("skipped_sources", [])
    if skipped:
        lines.extend(f"- {source}" for source in skipped)
    else:
        lines.append("- None recorded.")

    lines.extend(
        [
            "",
            "## Amount Reconciliation Summary",
            "",
            f"- Candidates checked: {amount_summary.get('candidates_checked', 0):,}",
            f"- Warnings: {amount_summary.get('warnings', 0):,}",
            f"- Mismatches: {amount_summary.get('mismatches', 0):,}",
            f"- Unresolved: {amount_summary.get('unresolved', 0):,}",
            f"- Corrected: {amount_summary.get('corrected', 0):,}",
            "",
            "## Safety Disclaimer",
            "",
            SAFETY_DISCLAIMER,
            "",
        ]
    )
    path.write_text("\n".join(lines), encoding="utf-8")


def load_candidate_input(output_dir: Path, input_candidates: Path | None) -> pd.DataFrame:
    path = input_candidates or (output_dir / "public_corroboration_worklist.csv")
    if not path.exists():
        raise FileNotFoundError(f"Candidate input not found: {path}")
    if path.stat().st_size == 0:
        return pd.DataFrame()
    return pd.read_csv(path, dtype="string", keep_default_na=False, low_memory=False)


def run_pipeline(
    args: argparse.Namespace,
    *,
    review_func: Callable[[list[dict[str, Any]], bool, bool], tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]] = review_candidates,
) -> dict[str, Any]:
    output_dir = Path(args.output_dir)
    raw_dir = Path(args.raw_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    run_at = _utc_now()

    if not args.skip_raw_rebuild:
        sub_rc = run_subaward_network_triage.run(
            raw_dir,
            output_dir,
            dhs_only=args.dhs_only,
            min_award_amount=args.min_amount or 1_000_000,
            limit=args.limit,
            top_n=None,
        )
        prime_rc = run_prime_award_triage.run(
            raw_dir,
            output_dir,
            dhs_only=args.dhs_only,
            min_award_amount=args.min_amount or 1_000_000,
            limit=args.limit,
            top_n=None,
        )
        if sub_rc not in {0} or prime_rc not in {0}:
            raise RuntimeError(f"Raw rebuild failed: subaward rc={sub_rc}, prime rc={prime_rc}")

    build_public_corroboration_worklist.run(
        output_dir,
        max_candidates=None,
        dhs_only=args.dhs_only,
        min_award_amount=args.min_amount or 1_000_000,
        top_n=args.top_n or 10,
    )
    check_amount_reconciliation.run(argparse.Namespace(output_dir=output_dir))

    input_df = load_candidate_input(output_dir, args.input_candidates)
    selected_count = args.top_n if args.top_n is not None else args.limit
    selected, amount_warnings = export_corrected_review_candidates(
        input_df,
        relationship_only=args.relationship_only,
        min_amount=args.min_amount,
        top_n=selected_count,
    )
    candidates_path = output_dir / "integrated_review" / "corrected_review_candidates.csv"
    candidates_path.parent.mkdir(parents=True, exist_ok=True)
    selected.to_csv(candidates_path, index=False, quoting=csv.QUOTE_MINIMAL)

    candidate_rows = selected.to_dict(orient="records")
    auto_limit = args.limit if args.top_n is None else 0
    if auto_limit:
        candidate_rows = candidate_rows[: max(auto_limit, 0)]
    result_rows, evidence_rows, negative_rows = review_func(candidate_rows, offline=args.offline, refresh=args.refresh)
    top_candidates, queues = route_review_results(result_rows, top_n=10)
    coverage = source_coverage_summary(result_rows, negative_rows)
    amount_summary = amount_reconciliation_summary(selected, amount_warnings)
    paths = write_final_outputs(
        output_dir=output_dir,
        candidates_considered=len(selected),
        candidates_reviewed=len(result_rows),
        selected_candidates=selected,
        result_rows=result_rows,
        top_candidates=top_candidates,
        queues=queues,
        evidence_rows=evidence_rows,
        negative_rows=negative_rows,
        amount_summary=amount_summary,
        coverage_summary=coverage,
        run_at=run_at,
        offline=args.offline,
    )
    paths["corrected_candidates"] = candidates_path

    return {
        "paths": paths,
        "queues": queues,
        "top_candidates": top_candidates,
        "coverage_summary": coverage,
        "amount_summary": amount_summary,
        "candidates_considered": len(selected),
        "candidates_reviewed": len(result_rows),
    }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run integrated DHS public-source review pipeline.")
    parser.add_argument("--raw-dir", type=Path, default=Path("data/raw"))
    parser.add_argument("--output-dir", type=Path, default=Path("outputs"))
    parser.add_argument("--limit", type=int, default=None, help="Candidate review cap; also caps raw rebuild input when rebuilding.")
    parser.add_argument("--refresh", action="store_true", help="Refresh cached public-source evidence.")
    parser.add_argument("--offline", action="store_true", help="Generate offline search URLs only; do not query live sources.")
    parser.add_argument("--skip-raw-rebuild", action="store_true", help="Reuse existing scored CSV outputs.")
    parser.add_argument("--top-n", type=int, default=None, help="Number of corrected candidates selected for auto-review.")
    parser.add_argument("--input-candidates", type=Path, default=None, help="Optional candidate CSV override.")
    parser.add_argument("--relationship-only", dest="relationship_only", action="store_true", default=True)
    parser.add_argument("--no-relationship-only", dest="relationship_only", action="store_false")
    parser.add_argument("--min-amount", type=float, default=None, help="Optional corrected relationship amount floor.")
    parser.add_argument("--dhs-only", dest="dhs_only", action="store_true", default=True)
    parser.add_argument("--no-dhs-only", dest="dhs_only", action="store_false")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    result = run_pipeline(args)
    queues = result["queues"]
    top_candidates = result["top_candidates"]
    paths = result["paths"]
    coverage = result["coverage_summary"]

    print("\nINTEGRATED REVIEW PIPELINE COMPLETE")
    print(f"Candidates considered: {result['candidates_considered']:,}")
    print(f"Candidates reviewed: {result['candidates_reviewed']:,}")
    print("Final routed queue counts:")
    for label in QUEUE_LABELS:
        print(f"  {label}: {len(queues.get(label, [])):,}")
    print("Final top 10 candidates:")
    if not top_candidates:
        print("  None")
    for row in top_candidates[:10]:
        print(
            f"  {row.get('rank', '')}. [{row.get('automated_review_label', '')}] "
            f"{row.get('candidate_id', '')} {row.get('prime_name', '')} -> {row.get('subawardee_name', '')} "
            f"(final_priority={row.get('final_priority_score', '')})"
        )
    print("Output paths created:")
    for path in paths.values():
        print(f"  {path}")
    print(f"All sources attempted: {'yes' if coverage.get('all_sources_attempted') else 'no'}")
    downgraded = len(queues.get("downgrade_public_records_support_benign_explanation", []))
    data_quality = len(queues.get("amount_or_award_linkage_data_quality_issue", []))
    print(f"Candidates downgraded: {downgraded:,}")
    print(f"Candidates routed to data-quality: {data_quality:,}")
    print(SAFETY_DISCLAIMER)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
