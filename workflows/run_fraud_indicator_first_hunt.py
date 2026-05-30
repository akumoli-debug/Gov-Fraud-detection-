#!/usr/bin/env python3
"""Run the typology-first DHS public-source indicator hunt."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.reviewer.fraud_indicator_hunter import QUEUE_SUMMARY_FIELDS, SCORED_FIELDS, run_hunt
from src.reviewer.fraud_indicator_packets import write_case_packets, write_comet_prompts, write_csv, write_summary


def project_path(path: Path) -> Path:
    return path if path.is_absolute() else PROJECT_ROOT / path


def default_input_paths() -> list[Path]:
    return [
        PROJECT_ROOT / "outputs" / "amount_reconciliation_checked_candidates.csv",
        PROJECT_ROOT / "outputs" / "master_candidates.csv",
        PROJECT_ROOT / "outputs" / "deep_near_miss_review" / "deep_review_candidates.csv",
        PROJECT_ROOT / "outputs" / "latent_hunt" / "latent_candidates_scored.csv",
        PROJECT_ROOT / "outputs" / "latent_hunt" / "second_pass" / "diversified_elevated_leads.csv",
        PROJECT_ROOT / "outputs" / "adverse_hunt" / "dhs_awards_over_1m.csv",
    ]


def default_evidence_paths() -> list[Path]:
    return [
        PROJECT_ROOT / "outputs" / "public_corroboration_evidence.jsonl",
        PROJECT_ROOT / "outputs" / "auto_public_review" / "auto_public_review_evidence.jsonl",
        PROJECT_ROOT / "outputs" / "fluid_review" / "comet_ingested_evidence.jsonl",
        PROJECT_ROOT / "outputs" / "fluid_review" / "comet_evidence_filled.jsonl",
        PROJECT_ROOT / "outputs" / "latent_hunt" / "third_pass" / "comet_evidence_filled_8.jsonl",
        PROJECT_ROOT / "outputs" / "latent_hunt" / "fourth_pass" / "source_recovery_filled_3.jsonl",
    ]


def default_known_public_adverse_paths() -> list[Path]:
    return [
        PROJECT_ROOT / "outputs" / "adverse_hunt" / "excluded_known_public_cases.csv",
        PROJECT_ROOT / "outputs" / "adverse_hunt" / "high_confidence_public_cases.csv",
        PROJECT_ROOT / "outputs" / "adverse_hunt" / "adverse_source_hits.jsonl",
        PROJECT_ROOT / "outputs" / "adverse_hunt" / "manual_adverse_evidence_filled.jsonl",
    ]


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--min-amount", type=float, default=1_000_000)
    parser.add_argument("--output-dir", type=Path, default=PROJECT_ROOT / "outputs" / "fraud_indicator_hunt")
    parser.add_argument("--raw-dir", type=Path, default=PROJECT_ROOT / "data" / "raw")
    parser.add_argument("--top-n-per-typology", type=int, default=25)
    parser.add_argument("--input-csv", action="append", type=Path, default=[])
    parser.add_argument("--evidence-jsonl", action="append", type=Path, default=[])
    parser.add_argument("--known-public-adverse", action="append", type=Path, default=[])
    return parser.parse_args(argv)


def top_rows_per_typology(rows: list[dict[str, str]], top_n: int) -> list[dict[str, str]]:
    selected: list[dict[str, str]] = []
    seen: set[str] = set()
    typologies = sorted({row.get("primary_typology", "") for row in rows if row.get("primary_typology")})
    for typology in typologies:
        matched = [row for row in rows if row.get("primary_typology") == typology]
        matched.sort(key=lambda row: (-int(row.get("fraud_indicator_score") or 0), row.get("entity", "")))
        for row in matched[:top_n]:
            cid = row.get("candidate_id", "")
            if cid not in seen:
                selected.append(row)
                seen.add(cid)
    return selected


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    out = project_path(args.output_dir)
    out.mkdir(parents=True, exist_ok=True)

    input_paths = [project_path(path) for path in (args.input_csv or default_input_paths())]
    evidence_paths = [project_path(path) for path in (args.evidence_jsonl or default_evidence_paths())]
    known_paths = [project_path(path) for path in (args.known_public_adverse or default_known_public_adverse_paths())]

    result = run_hunt(input_paths, project_path(args.raw_dir), evidence_paths, known_paths, args.min_amount)
    rows = result["scored"]
    factor_map = result["factor_map"]

    high = [row for row in rows if row.get("fraud_indicator_route") == "high_public_record_concern"]
    elevated = [row for row in rows if row.get("fraud_indicator_route") == "elevated_public_record_concern"]
    public_gap = [row for row in rows if row.get("fraud_indicator_route") == "public_gap_only"]
    benign = [row for row in rows if row.get("fraud_indicator_route") == "benign_explanation_confirmed"]
    packet_rows = top_rows_per_typology(rows, args.top_n_per_typology)

    write_csv(out / "fraud_indicator_candidates_scored.csv", rows, SCORED_FIELDS)
    write_csv(out / "typology_queue_summary.csv", result["queue_summary"], QUEUE_SUMMARY_FIELDS)
    write_csv(out / "high_public_record_concern_candidates.csv", high, SCORED_FIELDS)
    write_csv(out / "elevated_public_record_concern_candidates.csv", elevated, SCORED_FIELDS)
    write_csv(out / "public_gap_only_candidates.csv", public_gap, SCORED_FIELDS)
    write_csv(out / "benign_explanation_confirmed.csv", benign, SCORED_FIELDS)
    packet_paths = write_case_packets(packet_rows, factor_map, out / "case_packets")
    write_comet_prompts(out / "comet_fraud_indicator_prompts.md", packet_rows, factor_map)
    files = [
        out / "fraud_indicator_candidates_scored.csv",
        out / "typology_queue_summary.csv",
        out / "high_public_record_concern_candidates.csv",
        out / "elevated_public_record_concern_candidates.csv",
        out / "public_gap_only_candidates.csv",
        out / "benign_explanation_confirmed.csv",
        out / "fraud_indicator_hunt_summary.md",
        out / "comet_fraud_indicator_prompts.md",
        *packet_paths,
    ]
    write_summary(out / "fraud_indicator_hunt_summary.md", rows, factor_map, files, PROJECT_ROOT)

    print(f"DHS over-$1M universe size: {len(result['universe'])}")
    print(f"Known public adverse cases excluded: {len(result['excluded_known_public_adverse'])}")
    print(f"Typology-queue candidates scored: {len(rows)}")
    print(f"High public-record concern count: {len(high)}")
    print(f"Elevated public-record concern count: {len(elevated)}")
    print("Top candidates per typology:")
    for row in packet_rows[: max(1, args.top_n_per_typology) * 7]:
        print(
            f"- {row.get('primary_typology')} | {row.get('fraud_indicator_score')} {row.get('fraud_indicator_route')} | "
            f"{row.get('entity')} | {row.get('piid')} | ${float(row.get('amount_at_issue') or 0):,.2f}"
        )
    if high:
        print("80+ lead exists: yes, at least one candidate met the hardened high-tier rule set.")
    else:
        print("80+ lead exists: no, no public-source high-concern lead was found under the hardened gate.")
    print("Files created:")
    for file_path in files:
        try:
            display_path = file_path.relative_to(PROJECT_ROOT)
        except ValueError:
            display_path = file_path
        print(f"- {display_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
