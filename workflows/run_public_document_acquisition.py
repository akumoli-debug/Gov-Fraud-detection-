#!/usr/bin/env python3
"""Create a public-document acquisition plan for the v1 core queue."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.reviewer.public_document_acquisition import run_acquisition_plan


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--core-queue", type=Path, default=PROJECT_ROOT / "outputs" / "core_review" / "final_triage_queue.csv")
    parser.add_argument("--diagnostic", type=Path, default=PROJECT_ROOT / "outputs" / "core_review" / "no_promotion_diagnostic.md")
    parser.add_argument("--output-dir", type=Path, default=PROJECT_ROOT / "outputs" / "document_acquisition")
    parser.add_argument("--raw-dir", type=Path, default=PROJECT_ROOT / "data" / "raw")
    parser.add_argument("--top-n", type=int, default=250)
    parser.add_argument("--include-benign", action="store_true")
    return parser.parse_args(argv)


def project_path(path: Path) -> Path:
    return path if path.is_absolute() else PROJECT_ROOT / path


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    output_dir = project_path(args.output_dir)
    summary = run_acquisition_plan(project_path(args.core_queue), output_dir, raw_dir=project_path(args.raw_dir), diagnostic_path=project_path(args.diagnostic), top_n=args.top_n, include_benign=args.include_benign)
    print(f"Document acquisition targets created: {summary['candidate_count']}")
    print(f"J&A/justification targets: {summary['ja_needed']}")
    print(f"Forecast targets: {summary['forecast_needed']}")
    print(f"State/SAM/entity targets: {summary['state_needed']}")
    print(f"Regulated registry targets: {summary['registry_needed']}")
    print(f"Excluded as benign: {summary['excluded_benign_count']}")
    print(f"Excluded as price-only: {summary['excluded_price_only_count']}")
    print(f"Target order non-alphabetical: {'yes' if summary['alphabetical_warning'] == 'no' else 'no'}")
    quality = summary["top25_quality"]
    print(f"Top 25 obvious incumbents/integrators: {quality['obvious_incumbents']}")
    print(f"Top 25 utilities/public authorities: {quality['utilities_or_public_authorities']}")
    print(f"Top 25 unverified first-federal/DHS claims: {quality['unverified_first_federal_claims']}")
    print(f"Ranking passes top-25 quality check: {'yes' if summary['ranking_quality_warning'] == 'no' else 'no'}")
    print("Top 25 acquisition targets:")
    for idx, row in enumerate(summary["top_targets"][:25], start=1):
        print(f"- {idx}. {row.get('entity')} / {row.get('PIID') or row.get('piid')} / score {row.get('acquisition_priority_score')} / reasons: {row.get('acquisition_priority_reasons')} / deprioritizers: {row.get('deprioritization_reasons') or 'none'}")
    print("Files created:")
    for name in (
        "document_acquisition_plan.csv",
        "sam_notice_candidates.csv",
        "sam_attachment_manifest.csv",
        "procurement_forecast_targets.csv",
        "state_entity_targets.csv",
        "regulated_registry_targets.csv",
        "manual_collection_tasks.md",
        "acquisition_summary.md",
    ):
        print(f"- {output_dir / name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
