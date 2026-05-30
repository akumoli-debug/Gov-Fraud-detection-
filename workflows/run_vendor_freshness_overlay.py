#!/usr/bin/env python3
"""Run vendor-freshness and procurement-asymmetry overlay scoring."""

from __future__ import annotations

import argparse
import csv
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.reviewer.award_history_features import AWARD_HISTORY_FIELDS, award_history_features, default_raw_files, entity_key, iter_csv_rows, write_award_history_features
from src.reviewer.latent_signal_extractors import clean_text
from src.reviewer.procurement_asymmetry import PROCUREMENT_ASYMMETRY_FIELDS, build_procurement_asymmetry_features, write_procurement_asymmetry_features
from src.reviewer.vendor_freshness import (
    SCORED_FRESHNESS_FIELDS,
    VENDOR_FRESHNESS_FIELDS,
    build_vendor_freshness_features,
    packet_markdown,
    safe_filename,
    score_freshness_overlay,
    write_scored,
    write_vendor_freshness_features,
)


def project_path(path: Path) -> Path:
    return path if path.is_absolute() else PROJECT_ROOT / path


def csv_rows(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8-sig") as fh:
        return list(csv.DictReader(fh))


def write_csv(path: Path, rows: list[dict[str, Any]], fields: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def load_raw_rows(raw_dir: Path, extra_paths: list[Path], candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    candidate_entities = {entity_key(row) for row in candidates if entity_key(row)}
    rows: list[dict[str, Any]] = []
    for path in [*default_raw_files(raw_dir), *extra_paths]:
        for row in iter_csv_rows(path):
            if entity_key(row) in candidate_entities:
                rows.append(row)
    return rows


def group_by_id(rows: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        grouped[clean_text(row.get("candidate_id"))].append(row)
    return grouped


def write_prompts(path: Path, scored: list[dict[str, Any]], candidates_by_id: dict[str, dict[str, Any]], top_n: int) -> None:
    lines = [
        "# Vendor Freshness Comet Prompts",
        "",
        "Find official or quasi-official public sources that confirm or resolve vendor-freshness and procurement-asymmetry signals. Do not treat newness, missing web presence, or no-bid metadata as concern evidence by itself.",
        "",
    ]
    for row in scored[:top_n]:
        candidate = candidates_by_id.get(row["candidate_id"], {})
        lines.extend(
            [
                f"## {row.get('entity')} / {row.get('PIID')}",
                "",
                "Research tasks:",
                "- Find SAM.gov entity registration date, state formation/status, and any predecessor/affiliate/JV explanation.",
                "- Find USAspending/FFATA history showing whether this is the first federal, first DHS, first prime, first NAICS, or first PSC award.",
                "- Find J&A, sole-source notice, RFI, sources-sought, forecast, or award notice records tied to this PIID.",
                "- If a J&A claims incumbent/prior/same-service experience, test that claim against USAspending/FFATA and public past-performance records.",
                "- If the work is regulated or high-complexity, find official registry/license/certification sources where applicable.",
                "",
                f"Loaded context: entity={row.get('entity')}; PIID={row.get('PIID')}; amount={candidate.get('amount_at_issue')}; reasons={row.get('score_reasons') or 'none'}",
                "",
            ]
        )
    path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")


def write_packets(
    out_dir: Path,
    top_rows: list[dict[str, Any]],
    candidates_by_id: dict[str, dict[str, Any]],
    fresh_by_id: dict[str, dict[str, Any]],
    history_by_id: dict[str, dict[str, Any]],
    asym_by_id: dict[str, dict[str, Any]],
    claims_by_id: dict[str, list[dict[str, Any]]],
) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("*.md"):
        old.unlink()
    paths: list[Path] = []
    for idx, row in enumerate(top_rows, start=1):
        cid = row["candidate_id"]
        path = out_dir / f"{idx:02d}_{safe_filename(row.get('entity', 'candidate'))}.md"
        path.write_text(
            packet_markdown(
                candidates_by_id.get(cid, {}),
                fresh_by_id.get(cid, {}),
                history_by_id.get(cid, {}),
                asym_by_id.get(cid, {}),
                row,
                claims_by_id.get(cid, []),
            ),
            encoding="utf-8",
        )
        paths.append(path)
    return paths


def summary_lines(
    scored: list[dict[str, Any]],
    history_rows: list[dict[str, Any]],
    fresh_rows: list[dict[str, Any]],
    asym_rows: list[dict[str, Any]],
    claims_by_id: dict[str, list[dict[str, Any]]],
    top_rows: list[dict[str, Any]],
) -> list[str]:
    history = {row["candidate_id"]: row for row in history_rows}
    fresh = {row["candidate_id"]: row for row in fresh_rows}
    asym = {row["candidate_id"]: row for row in asym_rows}
    first_fed = [row for row in history_rows if row.get("is_first_federal_award") == "yes"]
    first_dhs = [row for row in history_rows if row.get("is_first_DHS_award") == "yes"]
    under90 = [row for row in fresh_rows if row.get("entity_age_bucket") == "under_90_days"]
    under180 = [row for row in fresh_rows if row.get("entity_age_bucket") in {"under_90_days", "under_180_days"}]
    first_over_10 = [row for row in history_rows if row.get("first_award_over_10m") == "yes"]
    first_no_bid = [
        row
        for row in scored
        if history.get(row["candidate_id"], {}).get("is_first_federal_award") == "yes"
        and asym.get(row["candidate_id"], {}).get("no_bid_or_limited_competition_flag") == "yes"
    ]
    first_weak = [
        row
        for row in scored
        if history.get(row["candidate_id"], {}).get("is_first_federal_award") == "yes"
        and "weak capability match" in row.get("score_reasons", "")
    ]
    ja_contra = [row for row in scored if row["candidate_id"] in claims_by_id and "J&A claims prior experience" in row.get("score_reasons", "")]
    high = [row for row in scored if row.get("review_level") == "high"]
    lines = [
        "# Vendor Freshness Overlay Summary",
        "",
        "This overlay surfaces vendor-freshness and procurement-asymmetry intersections for public-source procurement-integrity triage. Newness, missing evidence, and limited competition are not treated as concern evidence by themselves.",
        "",
        f"- Candidates scored: {len(scored)}",
        f"- First-ever federal contracts: {len(first_fed)}",
        f"- First-ever DHS contracts: {len(first_dhs)}",
        f"- Under 90 days old where formation date is known: {len(under90)}",
        f"- Under 180 days old where formation date is known: {len(under180)}",
        f"- Over $10M first federal contracts: {len(first_over_10)}",
        f"- First federal contract plus no-bid/limited competition: {len(first_no_bid)}",
        f"- First federal contract plus weak capability match: {len(first_weak)}",
        f"- J&A experience claims contradicted by no prior federal/FFATA history: {len(ja_contra)}",
        f"- Any candidate crossing 80+: {'yes' if high else 'no'}",
        "",
        "## Top 25 Freshness / Asymmetry Intersections",
        "",
    ]
    for row in top_rows[:25]:
        lines.append(f"- {row.get('freshness_overlay_score')} | {row.get('freshness_route')} | {row.get('entity')} / {row.get('PIID')} | {row.get('score_reasons') or 'No scored intersection'}")
    return lines


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidates", type=Path, default=PROJECT_ROOT / "outputs" / "fraud_indicator_hunt" / "fraud_indicator_candidates_scored.csv")
    parser.add_argument("--raw-dir", type=Path, default=PROJECT_ROOT / "data" / "raw")
    parser.add_argument("--raw-csv", action="append", type=Path, default=[])
    parser.add_argument("--justification-claims", type=Path, default=PROJECT_ROOT / "outputs" / "ardent_methodology" / "justification_claims.csv")
    parser.add_argument("--official-contradictions", type=Path, default=PROJECT_ROOT / "outputs" / "ardent_methodology" / "official_document_contradictions.csv")
    parser.add_argument("--amount-reconciliation", type=Path, default=PROJECT_ROOT / "outputs" / "amount_reconciliation_checked_candidates.csv")
    parser.add_argument("--output-dir", type=Path, default=PROJECT_ROOT / "outputs" / "vendor_freshness_overlay")
    parser.add_argument("--top-n", type=int, default=100)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    candidates = csv_rows(project_path(args.candidates))
    if not candidates:
        raise SystemExit(f"No candidates found at {project_path(args.candidates)}")
    raw_rows = load_raw_rows(project_path(args.raw_dir), [project_path(args.amount_reconciliation), *[project_path(path) for path in args.raw_csv]], candidates)
    claims = csv_rows(project_path(args.justification_claims))
    contradictions = csv_rows(project_path(args.official_contradictions))
    claims_by_id = group_by_id(claims)
    contradictions_by_id = group_by_id(contradictions)

    history_rows = award_history_features(candidates, raw_rows)
    fresh_rows = build_vendor_freshness_features(candidates, history_rows)
    asym_rows = build_procurement_asymmetry_features(candidates)
    scored = score_freshness_overlay(candidates, fresh_rows, history_rows, asym_rows, claims_by_id, contradictions_by_id)
    top_rows = [row for row in scored if row.get("freshness_route") != "benign_explanation_confirmed"][: args.top_n]
    if not top_rows:
        top_rows = scored[: args.top_n]

    output_dir = project_path(args.output_dir)
    write_award_history_features(output_dir / "award_history_features.csv", history_rows)
    write_vendor_freshness_features(output_dir / "vendor_freshness_features.csv", fresh_rows)
    write_procurement_asymmetry_features(output_dir / "procurement_asymmetry_features.csv", asym_rows)
    write_scored(output_dir / "freshness_scored_candidates.csv", scored)
    write_scored(output_dir / "high_priority_freshness_intersections.csv", top_rows)

    candidates_by_id = {row["candidate_id"]: row for row in candidates}
    fresh_by_id = {row["candidate_id"]: row for row in fresh_rows}
    history_by_id = {row["candidate_id"]: row for row in history_rows}
    asym_by_id = {row["candidate_id"]: row for row in asym_rows}
    write_prompts(output_dir / "comet_freshness_prompts.md", top_rows, candidates_by_id, args.top_n)
    packet_paths = write_packets(output_dir / "case_packets", top_rows, candidates_by_id, fresh_by_id, history_by_id, asym_by_id, claims_by_id)
    summary = summary_lines(scored, history_rows, fresh_rows, asym_rows, claims_by_id, top_rows)
    (output_dir / "vendor_freshness_summary.md").write_text("\n".join(summary).rstrip() + "\n", encoding="utf-8")

    for line in summary[:12]:
        if line.startswith("- "):
            print(line[2:])
    print("Top 25 high-priority freshness/asymmetry intersections:")
    for row in top_rows[:25]:
        print(f"- {row.get('freshness_overlay_score')} | {row.get('freshness_route')} | {row.get('entity')} | {row.get('PIID')} | {row.get('score_reasons') or 'No scored intersection'}")
    print("Files created:")
    for path in [
        output_dir / "vendor_freshness_features.csv",
        output_dir / "procurement_asymmetry_features.csv",
        output_dir / "award_history_features.csv",
        output_dir / "freshness_scored_candidates.csv",
        output_dir / "high_priority_freshness_intersections.csv",
        output_dir / "vendor_freshness_summary.md",
        output_dir / "comet_freshness_prompts.md",
        *packet_paths,
    ]:
        try:
            print(f"- {path.relative_to(PROJECT_ROOT)}")
        except ValueError:
            print(f"- {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
