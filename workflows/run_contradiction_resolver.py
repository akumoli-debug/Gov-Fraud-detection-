#!/usr/bin/env python3
"""Resolve metadata anomalies versus public-record contradictions."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.reviewer.contradiction_resolver import run_resolver


def project_path(path: Path) -> Path:
    return path if path.is_absolute() else PROJECT_ROOT / path


def default_raw_paths() -> list[Path]:
    return [
        PROJECT_ROOT / "outputs" / "amount_reconciliation_checked_candidates.csv",
        PROJECT_ROOT / "outputs" / "master_candidates.csv",
        PROJECT_ROOT / "outputs" / "deep_near_miss_review" / "deep_review_candidates.csv",
        PROJECT_ROOT / "outputs" / "fraud_indicator_hunt" / "public_gap_only_candidates.csv",
        PROJECT_ROOT / "outputs" / "fraud_indicator_hunt" / "benign_explanation_confirmed.csv",
    ]


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=PROJECT_ROOT / "outputs" / "fraud_indicator_hunt" / "fraud_indicator_candidates_scored.csv")
    parser.add_argument("--output-dir", type=Path, default=PROJECT_ROOT / "outputs" / "contradiction_resolver")
    parser.add_argument("--top-n", type=int, default=50)
    parser.add_argument("--raw-csv", action="append", type=Path, default=[])
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    input_path = project_path(args.input)
    output_dir = project_path(args.output_dir)
    raw_paths = [project_path(path) for path in (args.raw_csv or default_raw_paths())]
    result = run_resolver(input_path, output_dir, raw_paths, args.top_n)

    audit = result["audit"]
    official_candidates = {row.get("candidate_id") for row in audit if row.get("is_official_or_quasi_concern_source") == "True"}
    metadata_only_candidates = {row.get("candidate_id") for row in audit if row.get("is_procurement_metadata_only") == "True"} - official_candidates
    hard_candidates = {row.get("candidate_id") for row in audit if row.get("hard_public_contradiction_supported") == "True"}
    elevated = [row for row in result["priority"] if row.get("resolver_route") in {"elevated_public_record_concern", "high_public_record_concern"}]

    print(f"Candidates reviewed: {len(result['rows'])}")
    print(f"Actual official/quasi-official concern-source candidates: {len(official_candidates)}")
    print(f"Procurement-metadata-only candidates: {len(metadata_only_candidates)}")
    print(f"State-registration candidates deep-inspected: {len(result['state_rows'])}")
    print(f"Pass-through candidates deep-inspected: {len(result['pass_rows'])}")
    print(f"Price-only candidates separated: {len(result['price_rows'])}")
    print(f"Hard public contradiction candidates: {len(hard_candidates)}")
    print(f"Elevated/high after resolver: {len(elevated)}")
    print("Top multi-typology intersection candidates:")
    for row in [r for r in result["priority"] if int(r.get("typology_count") or 0) > 1][:10]:
        print(f"- {row.get('contradiction_priority_score')} | {row.get('entity')} | {row.get('piid')} | {row.get('typologies_triggered')}")
    print("Files created:")
    for file_path in result["files"]:
        try:
            display = file_path.relative_to(PROJECT_ROOT)
        except ValueError:
            display = file_path
        print(f"- {display}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
