#!/usr/bin/env python3
"""Daily convenience wrapper for the integrated review pipeline."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from workflows.run_integrated_review_pipeline import main as run_integrated_main


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Run the daily review refresh: amount reconciliation, corrected top-candidate export, "
            "automated public evidence review, and integrated routing summary."
        )
    )
    parser.add_argument("--raw-dir", type=Path, default=Path("data/raw"))
    parser.add_argument("--output-dir", type=Path, default=Path("outputs"))
    parser.add_argument("--top-n", type=int, default=25)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--refresh", action="store_true")
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--rebuild", action="store_true", help="Rebuild raw subaward and prime triage outputs before review.")
    parser.add_argument("--input-candidates", type=Path, default=None)
    parser.add_argument("--relationship-only", dest="relationship_only", action="store_true", default=True)
    parser.add_argument("--no-relationship-only", dest="relationship_only", action="store_false")
    parser.add_argument("--min-amount", type=float, default=None)
    parser.add_argument("--dhs-only", dest="dhs_only", action="store_true", default=True)
    parser.add_argument("--no-dhs-only", dest="dhs_only", action="store_false")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    integrated_args = [
        "--raw-dir",
        str(args.raw_dir),
        "--output-dir",
        str(args.output_dir),
        "--top-n",
        str(args.top_n),
    ]
    if args.limit is not None:
        integrated_args.extend(["--limit", str(args.limit)])
    if args.refresh:
        integrated_args.append("--refresh")
    if args.offline:
        integrated_args.append("--offline")
    if not args.rebuild:
        integrated_args.append("--skip-raw-rebuild")
    if args.input_candidates is not None:
        integrated_args.extend(["--input-candidates", str(args.input_candidates)])
    if not args.relationship_only:
        integrated_args.append("--no-relationship-only")
    if args.min_amount is not None:
        integrated_args.extend(["--min-amount", str(args.min_amount)])
    if not args.dhs_only:
        integrated_args.append("--no-dhs-only")
    return run_integrated_main(integrated_args)


if __name__ == "__main__":
    raise SystemExit(main())
