#!/usr/bin/env python3
"""Autocollect public SAM.gov documents for acquisition-plan candidates."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.reviewer.public_document_autocollect import run_autocollect


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--acquisition-plan", type=Path, default=PROJECT_ROOT / "outputs" / "document_acquisition" / "document_acquisition_plan.csv")
    parser.add_argument("--output-root", type=Path, default=PROJECT_ROOT / "data" / "public_documents")
    parser.add_argument("--manifest-dir", type=Path, default=PROJECT_ROOT / "outputs" / "document_acquisition")
    parser.add_argument("--top-n", type=int, default=25)
    parser.add_argument("--mode", default="public-only")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--rerun-core", action="store_true")
    parser.add_argument("--max-api-results", type=int, default=10)
    parser.add_argument("--include-benign", action="store_true")
    parser.add_argument("--no-download-attachments", action="store_true")
    parser.add_argument("--sleep-seconds", type=float, default=0.5)
    parser.add_argument("--raw-dir", type=Path, default=PROJECT_ROOT / "data" / "raw")
    return parser.parse_args(argv)


def project_path(path: Path) -> Path:
    return path if path.is_absolute() else PROJECT_ROOT / path


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    summary = run_autocollect(
        project_path(args.acquisition_plan),
        project_path(args.output_root),
        project_path(args.manifest_dir),
        top_n=args.top_n,
        mode=args.mode,
        dry_run=args.dry_run,
        rerun_core=args.rerun_core,
        max_api_results=args.max_api_results,
        include_benign=args.include_benign,
        no_download_attachments=args.no_download_attachments,
        sleep_seconds=args.sleep_seconds,
        raw_dir=project_path(args.raw_dir),
    )
    print(f"Notices found: {summary['notices_found']}")
    print(f"Attachments downloaded: {summary['attachments_downloaded']}")
    print(f"J&As downloaded: {summary['jas_downloaded']}")
    print(f"Award records found: {summary['award_records_found']}")
    print(f"Entity records found: {summary['entity_records_found']}")
    print(f"Exclusions searched: {summary['exclusions_searched']}")
    print(f"Failures/manual fallback count: {summary['failure_count']}")
    if summary.get("failure_types"):
        print("Top failures by error type:")
        for error_type, count in sorted(summary["failure_types"].items(), key=lambda item: (-item[1], item[0]))[:10]:
            print(f"- {error_type}: {count}")
    print("Output paths:")
    for key in ("manifest_path", "failures_path", "manual_tasks_path", "summary_path"):
        print(f"- {summary[key]}")
    print("Next command to rerun core:")
    print(summary["next_command"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
