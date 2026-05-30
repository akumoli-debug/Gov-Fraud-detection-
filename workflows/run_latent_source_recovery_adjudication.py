#!/usr/bin/env python3
"""Adjudicate fourth-pass source recovery for unresolved latent DHS candidates."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.reviewer.latent_comet_adjudication import load_csv, load_jsonl, write_csv
from src.reviewer.latent_signal_extractors import clean_text
from src.reviewer.latent_source_recovery import (
    adjudicate_recovery_candidate,
    matrix_rows,
    recovery_by_id,
    select_recovery_candidates,
    write_case_packets,
    write_summary,
)
from workflows.export_latent_source_recovery_pack import export_pack, route_set


SCORE_FIELDS = [
    "candidate_id",
    "entity",
    "piid",
    "amount_at_issue",
    "dhs_component",
    "naics",
    "psc",
    "adjudicated_score",
    "adjudicated_route",
    "fourth_pass_score",
    "fourth_pass_route",
    "fourth_pass_valid",
    "fourth_pass_validation_errors",
    "fourth_pass_notes",
    "fourth_pass_crossed_80",
    "source_recovery_url_count",
    "source_recovery_official_concern_source_count",
    "source_recovery_independent_concern_factor_count",
    "source_recovery_strong_benign_explanation_found",
    "source_recovery_hard_public_contradiction_found",
    "source_recovery_analyst_note",
]


def project_path(path: Path) -> Path:
    return path if path.is_absolute() else PROJECT_ROOT / path


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--adjudicated", type=Path, required=True)
    parser.add_argument("--source-recovery", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--routes", default="agency_file_needed_not_publicly_confirmable")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    adjudicated_path = project_path(args.adjudicated)
    recovery_path = project_path(args.source_recovery)
    out = project_path(args.output_dir)
    out.mkdir(parents=True, exist_ok=True)
    routes = route_set(args.routes)

    if not recovery_path.exists():
        files = export_pack(adjudicated_path, out, routes)
        print(f"Filled source-recovery file not found: {recovery_path}")
        print("Created source-recovery task pack and template. Fill the JSONL from Comet/public-source research before fourth-pass adjudication can upgrade or downgrade candidates.")
        for path in files:
            try:
                print(f"- {path.relative_to(PROJECT_ROOT)}")
            except ValueError:
                print(f"- {path}")
        return 2

    candidates = select_recovery_candidates(load_csv(adjudicated_path), routes)
    recovery_rows = load_jsonl(recovery_path)
    recovery_map = recovery_by_id(recovery_rows)
    results = [adjudicate_recovery_candidate(row, recovery_map.get(clean_text(row.get("candidate_id")))) for row in candidates]
    results.sort(key=lambda row: (-int(row.get("fourth_pass_score") or 0), clean_text(row.get("entity"))))

    scores = out / "source_recovery_adjudicated_scores.csv"
    summary = out / "source_recovery_summary.md"
    matrix = out / "source_recovery_matrix.csv"
    write_csv(scores, results, SCORE_FIELDS)
    write_csv(matrix, matrix_rows(results, recovery_map), ["candidate_id", "entity", "piid", "source_group", "url", "title", "source_type", "supports", "claim", "confidence", "fourth_pass_route"])
    packet_paths = write_case_packets(out, results, recovery_map)
    write_summary(summary, results)

    counts: dict[str, int] = {}
    for row in results:
        counts[row["fourth_pass_route"]] = counts.get(row["fourth_pass_route"], 0) + 1
    print(f"Number adjudicated: {len(results)}")
    print(f"Benign confirmed: {counts.get('benign_explanation_confirmed', 0)}")
    print(f"Public gap only: {counts.get('public_gap_only', 0)}")
    print(f"Agency-file-needed: {counts.get('agency_file_needed_not_publicly_confirmable', 0)}")
    print(f"Elevated public-record concern: {counts.get('elevated_public_record_concern', 0)}")
    print(f"High public-record concern: {counts.get('high_public_record_concern', 0)}")
    print(f"Any candidate crossing 80+: {'yes' if any(row.get('fourth_pass_crossed_80') == 'yes' for row in results) else 'no'}")
    print("Files created:")
    for path in [scores, summary, matrix, *packet_paths]:
        try:
            print(f"- {path.relative_to(PROJECT_ROOT)}")
        except ValueError:
            print(f"- {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
