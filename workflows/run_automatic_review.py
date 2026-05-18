"""
Automatic Reviewer Layer
========================

Mode 1 (default): Read existing pipeline outputs and produce reviewer artifacts.
Mode 2 (--run-pipeline): Orchestrate the full public-corroboration pipeline first,
    then run Mode 1 on the resulting outputs.

Usage (Mode 1):
    python3 workflows/run_automatic_review.py \
        --input-dir outputs/live_100_award_specific \
        --output-dir outputs/reviewer_100 \
        [--master-candidates outputs/master_candidates.csv] \
        [--worklist outputs/public_corroboration_worklist.csv] \
        [--strict-safety]

Usage (Mode 2):
    python3 workflows/run_automatic_review.py \
        --run-pipeline \
        --worklist outputs/public_corroboration_worklist.csv \
        --output-dir outputs/reviewer_100 \
        [--master-candidates outputs/master_candidates.csv] \
        [--offline] \
        [--strict-safety]
"""

from __future__ import annotations

import argparse
import logging
import os
import subprocess
import sys
from datetime import datetime, timezone

# Allow running from repo root without installing as a package.
_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from src.reviewer.models import ReviewCandidate, from_enriched_row
from src.reviewer.load_inputs import load_enriched, load_evidence, load_master_candidates, load_worklist
from src.reviewer.evidence_index import build_index, summarize_for_candidate
from src.reviewer.review_rules import apply_rules
from src.reviewer.exports import write_all
from src.reviewer.safety import check as safety_check, SafetyViolation

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s — %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("run_automatic_review")


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def build_candidates(
    enriched_rows: list[dict],
    evidence_index: dict,
    strict_safety: bool,
) -> list[ReviewCandidate]:
    candidates: list[ReviewCandidate] = []
    for row in enriched_rows:
        rc = from_enriched_row(row)
        if not rc.candidate_id:
            continue

        # Attach evidence summary
        summary = summarize_for_candidate(rc.candidate_id, evidence_index)
        rc.checked_source_count = summary["checked_source_count"]
        rc.matched_source_count = summary["matched_source_count"]
        rc.top_evidence_snippets = summary["top_evidence_snippets"]

        # Apply routing rules
        apply_rules(rc)

        # Safety scan the recommended label/next step
        try:
            safety_check(
                rc.recommended_label + " " + rc.recommended_next_step,
                strict=strict_safety,
                context=rc.candidate_id,
            )
        except SafetyViolation:
            logger.error("Safety violation in candidate %s — skipping.", rc.candidate_id)
            continue

        candidates.append(rc)
    return candidates


def run_mode1(args: argparse.Namespace) -> None:
    input_dir = args.input_dir
    output_dir = args.output_dir
    strict_safety = args.strict_safety

    if not os.path.isdir(input_dir):
        logger.error("Input directory not found: %s", input_dir)
        sys.exit(1)

    os.makedirs(output_dir, exist_ok=True)

    enriched_rows = load_enriched(input_dir)
    if not enriched_rows:
        logger.error("No enriched CSV rows loaded from %s", input_dir)
        sys.exit(1)

    evidence_rows = load_evidence(input_dir)
    evidence_index = build_index(evidence_rows)

    logger.info(
        "Building reviewer candidates from %d enriched rows, %d evidence records",
        len(enriched_rows), len(evidence_rows),
    )

    candidates = build_candidates(enriched_rows, evidence_index, strict_safety)
    logger.info("Produced %d ReviewCandidate objects", len(candidates))

    run_meta = {
        "run_at": _utc_now(),
        "mode": "1",
        "input_dir": input_dir,
        "enriched_rows": len(enriched_rows),
        "evidence_records": len(evidence_rows),
        "candidates": len(candidates),
    }

    paths = write_all(candidates, output_dir, run_meta, strict_safety=strict_safety)

    logger.info("Reviewer outputs written to: %s", output_dir)
    for name, path in paths.items():
        logger.info("  %s: %s", name, path)

    # Print summary stats
    bucket_counts: dict[str, int] = {}
    for rc in candidates:
        bucket_counts[rc.review_bucket] = bucket_counts.get(rc.review_bucket, 0) + 1
    print("\nBucket distribution:")
    for bucket, count in sorted(bucket_counts.items(), key=lambda x: -x[1]):
        print(f"  {bucket}: {count}")
    print(f"\nTotal candidates: {len(candidates)}")
    print(f"Output directory: {output_dir}")


def run_mode2(args: argparse.Namespace) -> None:
    """Run the full pipeline then Mode 1."""
    if not args.worklist:
        logger.error("--worklist is required for --run-pipeline mode")
        sys.exit(1)

    # Derive a pipeline output dir inside output_dir
    pipeline_output_dir = os.path.join(args.output_dir, "pipeline_outputs")
    os.makedirs(pipeline_output_dir, exist_ok=True)

    cmd = [
        sys.executable, "-m", "public_corroboration_engine.workflows.run_public_corroboration",
        "--worklist", args.worklist,
        "--output-dir", pipeline_output_dir,
    ]
    if args.master_candidates:
        cmd += ["--master-candidates", args.master_candidates]
    if getattr(args, "offline", False):
        cmd.append("--offline")

    logger.info("Running pipeline: %s", " ".join(cmd))
    result = subprocess.run(cmd, cwd=_REPO_ROOT)
    if result.returncode != 0:
        logger.error("Pipeline exited with code %d", result.returncode)
        sys.exit(result.returncode)

    # Now run Mode 1 on the pipeline outputs
    args.input_dir = pipeline_output_dir
    run_mode1(args)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Automatic Reviewer Layer for public-corroboration pipeline outputs."
    )
    parser.add_argument(
        "--input-dir",
        default="",
        help="Directory containing enriched CSV and evidence JSONL (Mode 1).",
    )
    parser.add_argument(
        "--output-dir",
        default="outputs/reviewer",
        help="Directory where reviewer artifacts are written.",
    )
    parser.add_argument(
        "--master-candidates",
        default="",
        help="Path to master candidates CSV (optional).",
    )
    parser.add_argument(
        "--worklist",
        default="",
        help="Path to public corroboration worklist CSV.",
    )
    parser.add_argument(
        "--run-pipeline",
        action="store_true",
        help="Mode 2: run the full pipeline before review.",
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Pass --offline to the pipeline (Mode 2 only).",
    )
    parser.add_argument(
        "--strict-safety",
        action="store_true",
        help="Abort on any restricted-phrase violation instead of logging.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()

    if args.run_pipeline:
        run_mode2(args)
    else:
        if not args.input_dir:
            # Default to outputs/ if it exists
            default = os.path.join(_REPO_ROOT, "outputs")
            if os.path.isdir(default):
                args.input_dir = default
                logger.info("No --input-dir given; defaulting to %s", default)
            else:
                logger.error("--input-dir is required unless --run-pipeline is set")
                sys.exit(1)
        run_mode1(args)


if __name__ == "__main__":
    main()
