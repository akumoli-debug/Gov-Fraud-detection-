#!/usr/bin/env python3
"""Audit existing candidate outputs for amount/award-key provenance issues."""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.amount_reconciliation import WARNING_COLUMNS, is_relationship_candidate, reconcile_dataframe


DEFAULT_INPUTS = [
    "master_candidates.csv",
    "public_corroboration_worklist.csv",
    "deep_near_miss_review/deep_review_candidates.csv",
]


def _read_if_present(path: Path) -> pd.DataFrame:
    if not path.exists() or path.stat().st_size == 0:
        return pd.DataFrame()
    try:
        df = pd.read_csv(path, low_memory=False)
    except pd.errors.EmptyDataError:
        return pd.DataFrame()
    df["_amount_reconciliation_input"] = str(path)
    return df


def run(args: argparse.Namespace) -> int:
    output_dir = Path(args.output_dir)
    frames = [_read_if_present(output_dir / rel) for rel in DEFAULT_INPUTS]
    frames = [df for df in frames if not df.empty]

    if not frames:
        warnings = pd.DataFrame(columns=WARNING_COLUMNS)
        warnings.to_csv(output_dir / "amount_reconciliation_warnings.csv", index=False, quoting=csv.QUOTE_MINIMAL)
        print("Total candidates checked: 0")
        print("Relationship candidates checked: 0")
        print("Mismatches found: 0")
        print("Candidates corrected or recommended for correction: 0")
        print("Unresolved missing-provenance candidates: 0")
        return 0

    combined = pd.concat(frames, ignore_index=True, sort=False)
    if "candidate_id" in combined.columns:
        combined = combined.drop_duplicates(subset=["candidate_id", "_amount_reconciliation_input"], keep="first")
    reconciled, warnings = reconcile_dataframe(combined)
    relationship_count = sum(is_relationship_candidate(row) for row in combined.to_dict(orient="records"))
    warning_text = warnings.get("warning", pd.Series(dtype="object")).astype(str)
    mismatches = int(warning_text.str.contains("different award key/piid|PIID", case=False, regex=True).sum()) if not warnings.empty else 0
    corrected = int(warning_text.str.contains("overridden|different award key/piid", case=False, regex=True).sum()) if not warnings.empty else 0
    unresolved = int(warning_text.str.contains("missing|unresolved", case=False, regex=True).sum()) if not warnings.empty else 0

    output_dir.mkdir(parents=True, exist_ok=True)
    warnings.to_csv(output_dir / "amount_reconciliation_warnings.csv", index=False, quoting=csv.QUOTE_MINIMAL)
    reconciled.to_csv(output_dir / "amount_reconciliation_checked_candidates.csv", index=False, quoting=csv.QUOTE_MINIMAL)

    print(f"Total candidates checked: {len(combined):,}")
    print(f"Relationship candidates checked: {relationship_count:,}")
    print(f"Mismatches found: {mismatches:,}")
    print(f"Candidates corrected or recommended for correction: {corrected:,}")
    print(f"Unresolved missing-provenance candidates: {unresolved:,}")
    print(f"Wrote {output_dir / 'amount_reconciliation_warnings.csv'}")
    return 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Check existing outputs for amount/award-linkage contamination.")
    parser.add_argument("--output-dir", type=Path, default=Path("outputs"))
    return parser.parse_args()


if __name__ == "__main__":
    raise SystemExit(run(parse_args()))
