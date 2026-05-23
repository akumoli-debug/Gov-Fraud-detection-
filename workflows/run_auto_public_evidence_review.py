"""
Automated Public Evidence Review workflow.

For each candidate in the input CSV, automatically searches public sources,
runs a negative-search battery, scores the evidence, and produces a conservative
routing label.  Never produces a legal conclusion or fraud finding.

Usage
-----
# Offline run (no network; uses cache or generates search URLs):
python3 workflows/run_auto_public_evidence_review.py \\
    --input outputs/top_10_review_candidates_relationship_scoped.csv \\
    --output-dir outputs/auto_public_review \\
    --limit 10 \\
    --offline

# Live run (uses available API keys; caches results):
python3 workflows/run_auto_public_evidence_review.py \\
    --input outputs/top_10_review_candidates_relationship_scoped.csv \\
    --output-dir outputs/auto_public_review \\
    --limit 10

# Refresh cached evidence and re-run:
python3 workflows/run_auto_public_evidence_review.py \\
    --input outputs/top_10_review_candidates_relationship_scoped.csv \\
    --output-dir outputs/auto_public_review \\
    --refresh

Output files
------------
  auto_public_review_results.csv       — One row per candidate with all scores and label
  auto_public_review_evidence.jsonl    — One JSON object per evidence record
  auto_public_review_negative_searches.csv — One row per negative-search source per candidate
  auto_public_review_summary.md        — Human-readable run summary
  top_10_after_auto_review.csv         — Top 10 re-ranked after automated review
  top_10_after_auto_review.md          — Markdown summary of top 10
"""

from __future__ import annotations

import argparse
import csv
import json
import logging
import os
import sys
from datetime import datetime, timezone

# Allow running from repo root without installing as a package.
_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from src.reviewer.auto_public_review import (
    load_candidates,
    review_candidates,
    compute_summary_stats,
    select_top_10,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s — %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("run_auto_public_evidence_review")


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _fmt_amount(value: object) -> str:
    try:
        return f"${float(value):,.0f}"
    except (ValueError, TypeError):
        return str(value or "")


# ---------------------------------------------------------------------------
# Writers
# ---------------------------------------------------------------------------

RESULT_COLUMNS = [
    "candidate_id",
    "candidate_type",
    "prime_name",
    "subawardee_name",
    "matched_prime_piid",
    "amount_at_issue",
    "amount_at_issue_source",
    "amount_reconciliation_status",
    "deep_review_status",
    "award_linkage_score",
    "amount_provenance_score",
    "capability_support_score",
    "negative_search_coverage_score",
    "contradiction_score",
    "benign_explanation_score",
    "public_gap_score",
    "overall_review_priority_score",
    "automated_review_label",
    "strongest_public_support",
    "strongest_public_gap",
    "strongest_public_contradiction",
    "negative_searches_completed",
    "recommended_next_step",
    "evidence_count",
    "source_urls_or_refs",
    "sources_skipped",
]


def write_results_csv(result_rows: list[dict], output_dir: str) -> str:
    path = os.path.join(output_dir, "auto_public_review_results.csv")
    with open(path, "w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=RESULT_COLUMNS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(result_rows)
    logger.info("Wrote %d result rows to %s", len(result_rows), path)
    return path


def write_evidence_jsonl(jsonl_recs: list[dict], output_dir: str) -> str:
    path = os.path.join(output_dir, "auto_public_review_evidence.jsonl")
    with open(path, "w", encoding="utf-8") as fh:
        for rec in jsonl_recs:
            fh.write(json.dumps(rec, default=str) + "\n")
    logger.info("Wrote %d evidence records to %s", len(jsonl_recs), path)
    return path


NEG_COLUMNS = [
    "candidate_id",
    "prime_name",
    "subawardee_name",
    "source_name",
    "query",
    "status",
    "matched",
    "hit_type",
    "evidence_summary",
    "source_url",
    "confidence",
    "retrieved_at",
    "is_hit",
]


def write_negative_searches_csv(neg_rows: list[dict], output_dir: str) -> str:
    path = os.path.join(output_dir, "auto_public_review_negative_searches.csv")
    with open(path, "w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=NEG_COLUMNS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(neg_rows)
    logger.info("Wrote %d negative-search rows to %s", len(neg_rows), path)
    return path


def write_top10_csv(top10: list[dict], output_dir: str) -> str:
    path = os.path.join(output_dir, "top_10_after_auto_review.csv")
    with open(path, "w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=RESULT_COLUMNS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(top10)
    logger.info("Wrote top-%d rows to %s", len(top10), path)
    return path


def write_top10_md(top10: list[dict], output_dir: str) -> str:
    path = os.path.join(output_dir, "top_10_after_auto_review.md")
    lines = [
        "# Top 10 Candidates After Automated Public Evidence Review",
        "",
        "> This list is sorted by automated review priority score after public-evidence "
        "review. Labels are routing recommendations only — not findings, not fraud "
        "determinations, and not legal conclusions.",
        "",
    ]
    for i, row in enumerate(top10, 1):
        label = str(row.get("automated_review_label", ""))
        prime = str(row.get("prime_name", ""))
        sub = str(row.get("subawardee_name", ""))
        amount = _fmt_amount(row.get("amount_at_issue", ""))
        priority = row.get("overall_review_priority_score", "")
        support = str(row.get("strongest_public_support", ""))
        gap = str(row.get("strongest_public_gap", ""))
        contradiction = str(row.get("strongest_public_contradiction", ""))
        next_step = str(row.get("recommended_next_step", ""))
        lines += [
            f"## {i}. {prime} → {sub}",
            f"- **Label**: `{label}`",
            f"- **Amount at issue**: {amount}",
            f"- **Overall priority score**: {priority}",
            f"- **Strongest public support**: {support}",
            f"- **Strongest public gap**: {gap}",
            f"- **Strongest contradiction**: {contradiction}",
            f"- **Recommended next step**: {next_step}",
            "",
        ]
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))
    logger.info("Wrote top-10 markdown to %s", path)
    return path


def write_summary_md(
    stats: dict,
    result_rows: list[dict],
    top10: list[dict],
    args: argparse.Namespace,
    run_at: str,
    output_dir: str,
) -> str:
    path = os.path.join(output_dir, "auto_public_review_summary.md")
    skipped_sources = stats.get("sources_skipped_unique", [])
    mode = "offline" if args.offline else "live"
    lines = [
        "# Automated Public Evidence Review — Run Summary",
        "",
        f"- **Run at**: {run_at}",
        f"- **Mode**: {mode}",
        f"- **Input**: {args.input}",
        f"- **Candidates reviewed**: {stats['total_candidates']}",
        "",
        "## Label Distribution",
        "",
        "| Label | Count |",
        "|---|---|",
    ]
    for label, count in sorted(stats["label_counts"].items(), key=lambda x: -x[1]):
        lines.append(f"| `{label}` | {count} |")

    lines += [
        "",
        "## Key Counts",
        "",
        f"- Downgraded (benign explanation supported): **{stats['downgraded']}**",
        f"- Agency file needed (public record gap): **{stats['agency_file_needed']}**",
        f"- Public record contradiction — review needed: **{stats['contradiction_review']}**",
        f"- Basic relationship confirmed: **{stats['basic_relationship_confirmed']}**",
        f"- Amount / award linkage data-quality issue: **{stats['data_quality_issue']}**",
        f"- Unresolved / deeper review needed: **{stats['deeper_review_needed']}**",
        "",
        "## Sources Skipped (API Key or Client Unavailable)",
        "",
    ]
    if skipped_sources:
        for src in skipped_sources:
            lines.append(f"- {src} — `skipped_missing_client` or `skipped_missing_api_key`")
    else:
        lines.append("- None (all sources were attempted)")

    lines += [
        "",
        "## Important Framing",
        "",
        "- This review is DHS-focused public-source anomaly triage only.",
        "- The automated reviewer **never** produces a fraud conclusion.",
        "- Labels are routing recommendations for human analyst review only.",
        "- Missing public evidence is labeled `public_record_gap_agency_file_needed`, "
        "not as evidence of wrongdoing.",
        "- Contradictions require analyst validation before any further routing.",
        "",
    ]
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))
    logger.info("Wrote summary to %s", path)
    return path


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Automated public-evidence review for DHS subaward anomaly candidates.",
    )
    parser.add_argument(
        "--input",
        default="outputs/top_10_review_candidates_relationship_scoped.csv",
        help="Input CSV of candidates to review.",
    )
    parser.add_argument(
        "--output-dir",
        default="outputs/auto_public_review",
        help="Directory where review outputs are written.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=0,
        help="Maximum candidates to review (0 = all).",
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Offline mode: generate search URLs only; do not make live network calls.",
    )
    parser.add_argument(
        "--refresh",
        action="store_true",
        help="Ignore local cache and re-fetch all sources.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    run_at = _utc_now()

    if not os.path.exists(args.input):
        logger.error("Input file not found: %s", args.input)
        sys.exit(1)

    os.makedirs(args.output_dir, exist_ok=True)

    rows = load_candidates(args.input, limit=args.limit)
    if not rows:
        logger.error("No candidate rows loaded from %s", args.input)
        sys.exit(1)

    if args.offline:
        logger.info("Running in OFFLINE mode — live sources will not be queried.")

    result_rows, jsonl_recs, neg_rows = review_candidates(
        rows, offline=args.offline, refresh=args.refresh,
    )

    top10 = select_top_10(result_rows)
    stats = compute_summary_stats(result_rows)

    paths = {
        "results_csv": write_results_csv(result_rows, args.output_dir),
        "evidence_jsonl": write_evidence_jsonl(jsonl_recs, args.output_dir),
        "negative_searches_csv": write_negative_searches_csv(neg_rows, args.output_dir),
        "summary_md": write_summary_md(stats, result_rows, top10, args, run_at, args.output_dir),
        "top10_csv": write_top10_csv(top10, args.output_dir),
        "top10_md": write_top10_md(top10, args.output_dir),
    }

    # --- Print summary ---
    print("\n" + "=" * 72)
    print("AUTOMATED PUBLIC EVIDENCE REVIEW — RESULTS")
    print("=" * 72)
    print(f"\nFiles written:")
    for name, path in paths.items():
        print(f"  {name}: {path}")

    print(f"\nCandidates reviewed: {stats['total_candidates']}")
    print(f"  Downgraded (benign):          {stats['downgraded']}")
    print(f"  Agency file needed (gap):      {stats['agency_file_needed']}")
    print(f"  Contradiction review needed:   {stats['contradiction_review']}")
    print(f"  Basic relationship confirmed:  {stats['basic_relationship_confirmed']}")
    print(f"  Data-quality issue:            {stats['data_quality_issue']}")
    print(f"  Deeper review needed:          {stats['deeper_review_needed']}")

    skipped = stats.get("sources_skipped_unique", [])
    if skipped:
        print(f"\nSources skipped (no API key / client unavailable):")
        for src in skipped:
            print(f"  - {src}")
    else:
        print("\nAll sources were attempted.")

    print(f"\nFinal top 10 after auto review:")
    for i, row in enumerate(top10, 1):
        label = row.get("automated_review_label", "")
        prime = row.get("prime_name", "")
        sub = row.get("subawardee_name", "")
        score = row.get("overall_review_priority_score", "")
        print(f"  {i:>2}. [{label}] {prime} → {sub} (priority={score})")

    print("\nDone.")


if __name__ == "__main__":
    main()
