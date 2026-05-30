#!/usr/bin/env python3
"""Run the fluid DHS procurement-integrity review pipeline."""

from __future__ import annotations

import argparse
import os
import sys
from collections import Counter
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# Install IPv4-only DNS + default socket timeout before any HTTP-capable
# modules are imported. The shim's auto-install is gated on FLUID_FORCE_IPV4,
# which we set here so test fixtures that import the shim without setting the
# var are unaffected.
os.environ.setdefault("FLUID_FORCE_IPV4", "1")
from src.clients import net_safety  # noqa: E402, F401 - IPv4-only + timeouts
net_safety.install()

from src.reviewer.confirmation_classifier import DISCLAIMER, FINAL_STATUSES  # noqa: E402
from src.reviewer.fluid_pipeline import run_fluid_pipeline
from src.reviewer.live_source_search import load_dotenv, provider_configuration


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run fluid DHS procurement-integrity public-source review pipeline.")
    parser.add_argument("--raw-dir", type=Path, default=Path("data/raw"))
    parser.add_argument("--output-dir", type=Path, default=Path("outputs"))
    parser.add_argument("--skip-raw-rebuild", action="store_true", help="Reuse existing scored/worklist outputs.")
    parser.add_argument("--top-n", type=int, default=25, help="Number of corrected candidates to move through review.")
    parser.add_argument("--limit", type=int, default=None, help="Optional raw input cap during rebuild.")
    parser.add_argument("--refresh", action="store_true", help="Refresh cached public-source evidence.")
    parser.add_argument("--live", action="store_true", help="Query configured live public-source providers.")
    parser.add_argument("--allow-partial-source-coverage", action="store_true", help="Allow classification to proceed when a non-core web provider is unavailable.")
    parser.add_argument("--input-candidates", type=Path, default=None, help="Optional candidate CSV override.")
    parser.add_argument("--min-amount", type=float, default=None, help="Optional corrected relationship amount floor.")
    parser.add_argument(
        "--suspicion-limit",
        type=int,
        default=None,
        help=(
            "Optional cap on the suspicion-queue size written to 01_suspicion_queue.csv. "
            "When omitted, defaults to --top-n to preserve previous behavior. "
            "Set higher than --top-n (e.g. 250) to expand candidate generation while keeping the review batch small."
        ),
    )
    parser.add_argument(
        "--min-suspicion-score",
        type=float,
        default=None,
        help=(
            "Optional floor on priority_score / anomaly_score when building the suspicion queue. "
            "Default behavior (None) preserves the prior priority-sorted top-N selection with no score floor."
        ),
    )
    parser.add_argument(
        "--candidate-source",
        choices=[
            "integrated_final_top_candidates",
            "public_corroboration_worklist",
            "master_candidates",
            "relationship_scoped_candidates",
            "ardent_profile",
        ],
        default="public_corroboration_worklist",
        help=(
            "Which candidate CSV under --output-dir to read for suspicion-queue construction. "
            "Default ('public_corroboration_worklist') matches prior behavior. "
            "'master_candidates' is the largest source and is the typical choice for expanded runs."
        ),
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    load_dotenv(PROJECT_ROOT / ".env")
    config = provider_configuration()

    print("Provider configuration:", flush=True)
    print(f"  SAM_API_KEY configured: {bool(config['SAM_API_KEY'])}", flush=True)
    print(f"  HIGHERGOV_API_KEY configured: {bool(config['HIGHERGOV_API_KEY'])}", flush=True)
    print(f"  SERPAPI_API_KEY configured: {bool(config['SERPAPI_API_KEY'])}", flush=True)
    print(f"  GOOGLE_CSE_API_KEY configured: {bool(config['GOOGLE_CSE_API_KEY'])}", flush=True)
    print(f"  GOOGLE_CSE_ID configured: {bool(config['GOOGLE_CSE_ID'])}", flush=True)
    print("Strict source coverage requires SAM.gov, USASpending/local data, amount reconciliation, and one live web-search provider. Google CSE is supplemental.", flush=True)

    result = run_fluid_pipeline(args)
    counts = Counter(c.final_queue for c in result["classifications"])
    print("\nFLUID PROCUREMENT-INTEGRITY REVIEW PIPELINE COMPLETE")
    print(f"Run id: {result['run_id']}")
    print(f"Candidates considered: {result['candidates_considered']:,}")
    print("Final queue counts:")
    for status in FINAL_STATUSES:
        print(f"  {status}: {counts.get(status, 0):,}")
    print("Output paths created:")
    for key in [
        "suspicion_queue",
        "auto_reviewer_results",
        "final_summary_md",
        "final_candidates_md",
        "final_candidates_csv",
        "agency_file_questions",
        "live_public_evidence",
        "negative_searches",
        "source_coverage",
    ]:
        path = result["paths"].get(key)
        if path:
            print(f"  {path}")
    print(DISCLAIMER)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
