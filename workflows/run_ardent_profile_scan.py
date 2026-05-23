#!/usr/bin/env python3
"""Scan DHS prime awards for Ardent-profile (shell-like prime) candidates.

This workflow is anomaly triage only. It surfaces awards whose public
contract-data profile resembles the Ardent Group ICE 70CDCR26C00000003 award:
shell-like prime, sole-source / urgency, procedural irregularities, mission-
critical scope, high-dollar. None of the signals proves fraud, criminal
conduct, or wrongdoing. Every high-scoring candidate requires public-record
corroboration and innocent-explanation testing before any further interpretation.

The Ardent profile scorer is ADDITIVE to the existing fluid pipeline; it does
not touch the existing pipeline files or defaults. Outputs land under
`outputs/ardent_profile/`.
"""

from __future__ import annotations

import argparse
import csv
import os
import sys
from pathlib import Path

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# Install IPv4-only DNS + default socket timeout before any HTTP-capable
# modules are imported. The shim is gated on FLUID_FORCE_IPV4 so tests are
# unaffected.
os.environ.setdefault("FLUID_FORCE_IPV4", "1")
from src.clients import net_safety  # noqa: E402, F401 - IPv4-only + timeouts
net_safety.install()

from src.reviewer.ardent_profile_scorer import (  # noqa: E402
    ALL_SIGNALS,
    DERIVABLE_SIGNALS,
    DISCLAIMER,
    LIVE_CHECK_SIGNALS,
    SIGNAL_WEIGHTS,
    score_dataframe,
    select_top_candidates,
)
from workflows.run_prime_award_triage import load_prime_frames, aggregate_by_award
from src.triage_features import filter_dhs


PRIME_AWARDS_SCORED_DEFAULT = Path("outputs/prime_awards_scored.csv")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Scan DHS prime awards for Ardent-profile (shell-like prime) candidates. "
            "Outputs public-source review candidates only; never fraud findings."
        )
    )
    parser.add_argument(
        "--input",
        type=Path,
        default=None,
        help=(
            "Optional path to a pre-aggregated prime awards CSV "
            "(default: outputs/prime_awards_scored.csv if present, otherwise rebuild from data/raw)."
        ),
    )
    parser.add_argument("--raw-dir", type=Path, default=Path("data/raw"))
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("outputs/ardent_profile"),
        help="Where to write the Ardent-profile outputs (default: outputs/ardent_profile).",
    )
    parser.add_argument("--top-n", type=int, default=50, help="Number of top candidates to emit (default: 50).")
    parser.add_argument(
        "--dhs-only",
        action="store_true",
        default=True,
        help="Filter to DHS-funded prime awards (default: True).",
    )
    parser.add_argument(
        "--include-non-dhs",
        action="store_true",
        default=False,
        help="Disable the DHS-only filter (rarely needed; primarily for cross-agency triage runs).",
    )
    parser.add_argument(
        "--min-amount",
        type=float,
        default=750_000.0,
        help="Drop awards below this best-available-value (default: 750000).",
    )
    return parser.parse_args(argv)


def load_input(args: argparse.Namespace) -> pd.DataFrame:
    if args.input is not None:
        if not args.input.exists():
            raise SystemExit(f"--input file does not exist: {args.input}")
        return pd.read_csv(args.input, dtype="string", keep_default_na=False, low_memory=False)

    default = PROJECT_ROOT / PRIME_AWARDS_SCORED_DEFAULT
    if default.exists():
        return pd.read_csv(default, dtype="string", keep_default_na=False, low_memory=False)

    print(
        f"  {default} not found; rebuilding aggregated prime awards from {args.raw_dir}",
        flush=True,
    )
    primes, _labels, warnings = load_prime_frames(PROJECT_ROOT / args.raw_dir)
    for warning in warnings:
        print(f"  warning: {warning}", flush=True)
    if primes.empty:
        raise SystemExit("No prime data found; cannot run Ardent profile scan.")
    return aggregate_by_award(primes)


def apply_dhs_filter(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df
    kept, _dropped = filter_dhs(df)
    return kept


def apply_amount_floor(df: pd.DataFrame, min_amount: float) -> pd.DataFrame:
    if df.empty or min_amount <= 0:
        return df
    val_col = (
        "best_available_value"
        if "best_available_value" in df.columns
        else "amount_at_issue"
    )
    if val_col not in df.columns:
        return df
    values = pd.to_numeric(df[val_col], errors="coerce").fillna(0)
    return df[values >= min_amount].copy()


def write_csv(df: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False, quoting=csv.QUOTE_MINIMAL)


def format_amount(value: object) -> str:
    try:
        amount = float(str(value).replace(",", "").replace("$", ""))
    except (TypeError, ValueError):
        return ""
    return f"${amount:,.0f}"


def write_markdown(top: pd.DataFrame, total_scanned: int, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines: list[str] = []
    lines.append(f"<!-- {DISCLAIMER} -->")
    lines.append("")
    lines.append("# Ardent-profile (shell-like prime) candidates - public-source triage")
    lines.append("")
    lines.append(f"> {DISCLAIMER}")
    lines.append("")
    lines.append(
        "This list surfaces DHS prime awards whose loaded public-contract-data profile "
        "shares signals with the Ardent Group ICE 70CDCR26C00000003 award (sole-source / urgency, "
        "thin loaded vendor history, procedural deficiencies, mission-critical scope). "
        "These are review candidates only. Each entry requires live public-source corroboration "
        "(SAM.gov, state Secretary of State, FFATA subaward search, industry registry, J&A "
        "document retrieval, forecast cross-check) before any further interpretation."
    )
    lines.append("")
    lines.append(
        f"Total candidates scanned: {total_scanned:,}. Top {len(top)} shown, sorted by composite "
        "Ardent-profile score (ties broken by amount)."
    )
    lines.append("")
    lines.append(
        "| Rank | PIID | Vendor | UEI | Sub-agency | Amount | Score | Categories | Top signals |"
    )
    lines.append("|------|------|--------|-----|-----------|--------|-------|-----------|-------------|")
    for rank, row in enumerate(top.to_dict(orient="records"), start=1):
        piid = row.get("amount_at_issue_piid") or row.get("award_id_piid") or ""
        vendor = row.get("recipient_name_first_non_empty") or row.get("recipient_name") or ""
        uei = row.get("recipient_uei_first_non_empty") or row.get("recipient_uei") or ""
        sub = row.get("awarding_sub_agency_name_first_non_empty") or row.get("awarding_sub_agency_name") or ""
        amount = format_amount(row.get("best_available_value") or row.get("amount_at_issue"))
        score = row.get("ardent_profile_score", "")
        cats = row.get("ardent_profile_lit_categories", "")
        lit = (row.get("ardent_profile_lit_signals") or "").split("; ")
        lit = [s for s in lit if s][:3]
        lines.append(
            f"| {rank} | {piid} | {vendor} | {uei} | {sub} | {amount} | {score} | {cats} | "
            f"{'; '.join(lit)} |"
        )
    lines.append("")
    lines.append("## Signal weights")
    lines.append("")
    lines.append("| Signal | Category | Weight | Derivation |")
    lines.append("|--------|----------|--------|------------|")
    for sig_name, weight in SIGNAL_WEIGHTS.items():
        cat = sig_name[0]
        kind = "live-deferred" if sig_name in LIVE_CHECK_SIGNALS else "derivable"
        lines.append(f"| {sig_name} | {cat} | {weight} | {kind} |")
    lines.append("")
    lines.append("## Methodology notes")
    lines.append("")
    lines.append(
        "- Composite score = sum of weights of lit signals. Core signals "
        "(A1, A2, B1, B2, B3, D4) are weighted highest."
    )
    lines.append(
        "- A candidate is flagged `high_suspicion` only when >=6 signals across >=3 categories light up. "
        "This is a triage gate, not a finding."
    )
    lines.append(
        "- Live-deferred signals (A3, A4, A5, B5, C2, D1) require external lookups that are not in "
        "the loaded data; the scorer lights them as placeholders when the public-record context "
        "indicates the live check is worth running."
    )
    lines.append(
        "- All conclusions about specific awards require non-public contract-file materials and "
        "innocent-explanation testing. Public contract data cannot prove fraud or wrongdoing."
    )
    lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    print("Ardent-profile scan starting", flush=True)
    df = load_input(args)
    print(f"  loaded {len(df):,} aggregated prime award rows", flush=True)

    if args.include_non_dhs:
        print("  DHS filter: DISABLED (--include-non-dhs)", flush=True)
    else:
        before = len(df)
        df = apply_dhs_filter(df)
        print(f"  DHS filter: {before:,} -> {len(df):,}", flush=True)

    if args.min_amount > 0:
        before = len(df)
        df = apply_amount_floor(df, args.min_amount)
        print(f"  min_amount={args.min_amount:,.0f}: {before:,} -> {len(df):,}", flush=True)

    if df.empty:
        print("No candidates remain after filters; nothing to score.", flush=True)
        return 0

    print("  applying Ardent-profile scorer", flush=True)
    scored = score_dataframe(df)
    print("  score distribution:", flush=True)
    score_series = pd.to_numeric(scored["ardent_profile_score"], errors="coerce").fillna(0)
    bins = [(0, 19), (20, 39), (40, 59), (60, 79), (80, 100)]
    for lo, hi in bins:
        count = int(((score_series >= lo) & (score_series <= hi)).sum())
        print(f"    {lo:>3}-{hi:<3}: {count:,}", flush=True)
    high_susp = int(scored["ardent_profile_high_suspicion"].astype(bool).sum())
    print(f"  high_suspicion candidates: {high_susp:,}", flush=True)

    output_dir = PROJECT_ROOT / args.output_dir if not args.output_dir.is_absolute() else args.output_dir
    output_dir.mkdir(parents=True, exist_ok=True)

    # Full scored dataset for transparency.
    full_path = output_dir / "ardent_candidates_scored.csv"
    write_csv(scored, full_path)
    print(f"  wrote full scored set: {full_path}", flush=True)

    top = select_top_candidates(scored, top_n=args.top_n)
    top_path = output_dir / "ardent_candidates_top.csv"
    write_csv(top, top_path)
    md_path = output_dir / "ardent_candidates_top.md"
    write_markdown(top, total_scanned=len(scored), path=md_path)
    print(f"  wrote top-{len(top)} CSV: {top_path}", flush=True)
    print(f"  wrote top-{len(top)} markdown: {md_path}", flush=True)
    print(DISCLAIMER, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
