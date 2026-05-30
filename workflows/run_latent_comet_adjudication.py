#!/usr/bin/env python3
"""Adjudicate third-pass latent DHS leads from filled Comet/manual evidence."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.reviewer.latent_comet_adjudication import (
    adjudicate_candidate,
    build_benign_matrix,
    build_concern_matrix,
    build_source_matrix,
    candidate_by_id,
    load_csv,
    load_jsonl,
    write_csv,
    write_packets,
    write_summary,
)
from src.reviewer.latent_signal_extractors import clean_text
from workflows.export_latent_comet_task_pack import export_pack


SCORE_FIELDS = [
    "candidate_id",
    "diversified_rank",
    "entity",
    "recipient_or_prime",
    "piid",
    "contract_award_unique_key",
    "amount_at_issue",
    "dhs_component",
    "naics",
    "psc",
    "second_pass_public_record_concern_score",
    "second_pass_route",
    "benign_incumbent_score",
    "benign_incumbent_reasons",
    "adjudicated_score",
    "adjudicated_route",
    "evidence_valid",
    "validation_errors",
    "official_concern_source_count",
    "official_benign_source_count",
    "independent_concern_factor_count",
    "hard_public_contradiction_found",
    "strong_benign_explanation_source_backed",
    "crossed_80",
    "benign_explanation",
    "unresolved_public_concern",
    "adjudication_notes",
]


def project_path(path: Path) -> Path:
    return path if path.is_absolute() else PROJECT_ROOT / path


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--diversified", type=Path, required=True)
    parser.add_argument("--filled-evidence", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--only-route", default="public_source_followup_benign_support_present")
    parser.add_argument("--top-n", type=int, default=8)
    return parser.parse_args(argv)


def unresolved_candidates(rows: list[dict[str, str]], only_route: str, top_n: int) -> list[dict[str, str]]:
    selected = [row for row in rows if clean_text(row.get("second_pass_route")) == only_route]
    selected.sort(key=lambda row: int(float(row.get("diversified_rank") or 9999)))
    return selected[:top_n]


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    diversified = project_path(args.diversified)
    filled = project_path(args.filled_evidence)
    out = project_path(args.output_dir)
    out.mkdir(parents=True, exist_ok=True)

    if not filled.exists():
        files = export_pack(diversified, out, args.only_route, args.top_n)
        print(f"Filled evidence file not found: {filled}")
        print("Created third-pass task pack and template. Fill the JSONL from Comet/public-source research before adjudication can upgrade or downgrade candidates.")
        for path in files:
            try:
                print(f"- {path.relative_to(PROJECT_ROOT)}")
            except ValueError:
                print(f"- {path}")
        return 2

    candidates = unresolved_candidates(load_csv(diversified), args.only_route, args.top_n)
    evidence_rows = load_jsonl(filled)
    evidence_by_id = candidate_by_id(evidence_rows)
    adjudicated = [adjudicate_candidate(row, evidence_by_id.get(clean_text(row.get("candidate_id")))) for row in candidates]
    adjudicated.sort(key=lambda row: (-int(row.get("adjudicated_score") or 0), int(float(row.get("diversified_rank") or 9999))))

    score_path = out / "latent_comet_adjudicated_scores.csv"
    source_path = out / "source_matrix_8.csv"
    concern_path = out / "concern_factor_matrix_8.csv"
    benign_path = out / "benign_explanation_matrix_8.csv"
    summary_path = out / "latent_comet_adjudication_summary.md"

    write_csv(score_path, adjudicated, SCORE_FIELDS)
    write_csv(source_path, build_source_matrix(adjudicated, evidence_by_id), ["candidate_id", "entity", "piid", "url", "title", "source_type", "supports", "confidence", "claim"])
    write_csv(concern_path, build_concern_matrix(adjudicated, evidence_by_id), ["candidate_id", "entity", "piid", "concern_factor", "official_concern_source_count", "adjudicated_route"])
    write_csv(benign_path, build_benign_matrix(adjudicated, evidence_by_id), ["candidate_id", "entity", "piid", "benign_explanation", "source_type", "source_title", "source_url", "claim", "strong_benign_explanation_source_backed"])
    packet_paths = write_packets(out, adjudicated, evidence_by_id)
    write_summary(summary_path, adjudicated)

    counts = {}
    for row in adjudicated:
        counts[row["adjudicated_route"]] = counts.get(row["adjudicated_route"], 0) + 1
    print(f"Number adjudicated: {len(adjudicated)}")
    print(f"Benign confirmed: {counts.get('benign_explanation_confirmed', 0)}")
    print(f"Public gap only: {counts.get('public_gap_only', 0)}")
    print(f"Agency-file-needed: {counts.get('agency_file_needed_not_publicly_confirmable', 0)}")
    print(f"Elevated public-record concern: {counts.get('elevated_public_record_concern', 0)}")
    print(f"High public-record concern: {counts.get('high_public_record_concern', 0)}")
    print(f"Any candidate crossing 80+: {'yes' if any(row.get('crossed_80') == 'yes' for row in adjudicated) else 'no'}")
    if adjudicated:
        top = adjudicated[0]
        print(f"Top remaining candidate: {top.get('entity')} | {top.get('piid')} | score={top.get('adjudicated_score')} | route={top.get('adjudicated_route')}")
        print(f"Threshold explanation: {top.get('adjudication_notes')}")
    print("Files created:")
    for path in [score_path, summary_path, source_path, concern_path, benign_path, *packet_paths]:
        try:
            print(f"- {path.relative_to(PROJECT_ROOT)}")
        except ValueError:
            print(f"- {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
