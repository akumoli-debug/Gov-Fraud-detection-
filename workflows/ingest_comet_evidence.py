#!/usr/bin/env python3
"""Ingest Comet-filled evidence and produce an augmented conviction review.

Inputs:
  outputs/fluid_review/comet_evidence_filled.jsonl (or .csv)
  outputs/fluid_review/final_candidates.csv
  outputs/fluid_review/survivor_5_conviction_scores.csv (optional, for diffing)

Outputs:
  outputs/fluid_review/comet_ingested_evidence.jsonl
  outputs/fluid_review/comet_ingested_scores.csv
  outputs/fluid_review/comet_augmented_conviction_review.md
  outputs/fluid_review/comet_source_matrix.csv
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.reviewer.comet_evidence import (  # noqa: E402
    coverage_grade_from_comet,
    ingest,
    load_evidence_file,
)

DISCLAIMER = (
    "These are public-source procurement-integrity review priorities. They are "
    "not fraud findings or conclusions of wrongdoing."
)

OUTPUT_DIR_DEFAULT = PROJECT_ROOT / "outputs" / "fluid_review"

FORBIDDEN = ["fraud", "criminal", "illegal", "guilty", "wrongdoing"]
DISCLAIMER_SUBSTRINGS = (
    "not fraud findings",
    "no fraud finding",
    "not a fraud finding",
    "not conclusions of wrongdoing",
    "no conclusions of wrongdoing",
    "not criminal",
    "no criminal",
    "not illegal",
    "no illegal",
    "review priorities",
    "review candidates only",
)


def parse_args(argv: List[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input", type=Path,
                   default=OUTPUT_DIR_DEFAULT / "comet_evidence_filled.jsonl",
                   help="Path to Comet-filled evidence (.jsonl or .csv)")
    p.add_argument("--final-candidates", type=Path,
                   default=OUTPUT_DIR_DEFAULT / "final_candidates.csv")
    p.add_argument("--prior-scores", type=Path,
                   default=OUTPUT_DIR_DEFAULT / "survivor_5_conviction_scores.csv")
    p.add_argument("--output-dir", type=Path, default=OUTPUT_DIR_DEFAULT)
    return p.parse_args(argv)


def load_final_candidates(path: Path) -> Dict[str, Dict[str, str]]:
    out: Dict[str, Dict[str, str]] = {}
    if not path.exists():
        return out
    with path.open() as f:
        for row in csv.DictReader(f):
            cid = row.get("candidate_id", "")
            if cid and cid not in out:
                out[cid] = row
    return out


def load_prior_scores(path: Path) -> Dict[str, Dict[str, str]]:
    out: Dict[str, Dict[str, str]] = {}
    if not path.exists():
        return out
    with path.open() as f:
        for row in csv.DictReader(f):
            cid = row.get("candidate_id", "")
            if cid:
                out[cid] = row
    return out


def grep_forbidden(text: str) -> List[str]:
    hits: List[str] = []
    for line in text.splitlines():
        lower = line.lower()
        for f in FORBIDDEN:
            if re.search(rf"\b{f}\b", lower):
                if any(s in lower for s in DISCLAIMER_SUBSTRINGS):
                    continue
                hits.append(f"{f}: {line.strip()}")
    return hits


def write_outputs(
    scored: List[Dict[str, Any]],
    warnings: List[str],
    final_rows: Dict[str, Dict[str, str]],
    prior_scores: Dict[str, Dict[str, str]],
    output_dir: Path,
) -> List[Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    files: List[Path] = []

    # 1) Ingested evidence JSONL (canonical, post-validation, post-dedup)
    p_jsonl = output_dir / "comet_ingested_evidence.jsonl"
    with p_jsonl.open("w") as f:
        for rec in scored:
            payload = {"disclaimer": DISCLAIMER, **rec}
            f.write(json.dumps(payload) + "\n")
    files.append(p_jsonl)

    # 2) Scores CSV
    p_scores = output_dir / "comet_ingested_scores.csv"
    with p_scores.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow([
            "candidate_id", "prime_name", "piid",
            "score_from_comet_evidence",
            "conviction_tier_from_comet_evidence",
            "source_coverage_grade",
            "recommended_tier_from_comet",
            "cited_official_or_high_count",
            "cited_contradiction",
            "completed_negative_search_count",
            "not_checked_negative_search_count",
            "prior_tier", "prior_score",
        ])
        for rec in scored:
            cid = rec["candidate_id"]
            prior = prior_scores.get(cid, {})
            w.writerow([
                cid, rec["prime_name"], rec["piid"],
                rec["score_from_comet_evidence"],
                rec["conviction_tier_from_comet_evidence"],
                coverage_grade_from_comet(rec),
                rec.get("recommended_tier_from_comet", ""),
                rec["cited_official_or_high_count"],
                rec["cited_contradiction"],
                rec["completed_negative_search_count"],
                rec["not_checked_negative_search_count"],
                prior.get("public_record_conviction_tier", ""),
                prior.get("public_evidence_concern_score", ""),
            ])
    files.append(p_scores)

    # 3) Source matrix CSV
    p_matrix = output_dir / "comet_source_matrix.csv"
    with p_matrix.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow([
            "candidate_id", "prime_name",
            "claim_type", "source_quality", "source_title", "source_url",
            "supports_benign", "raises_concern", "is_contradiction", "confidence",
        ])
        for rec in scored:
            for it in rec["evidence_items"]:
                w.writerow([
                    rec["candidate_id"], rec["prime_name"],
                    it["claim_type"], it["source_quality"],
                    it["source_title"], it["source_url"],
                    it["supports_benign_explanation"],
                    it["raises_public_concern"],
                    it["is_public_contradiction"],
                    it["confidence"],
                ])
    files.append(p_matrix)

    # 4) Markdown augmented review
    md_path = output_dir / "comet_augmented_conviction_review.md"
    lines: List[str] = []
    lines.append("# Comet-augmented conviction review")
    lines.append("")
    lines.append(f"_{DISCLAIMER}_")
    lines.append("")
    tiers = [r["conviction_tier_from_comet_evidence"] for r in scored]
    low = sum(t == "low_public_concern" for t in tiers)
    mod = sum(t == "moderate_public_gap" for t in tiers)
    elev = sum(t == "elevated_public_concern" for t in tiers)
    high = sum(t == "high_public_record_concern" for t in tiers)
    contra = sum(t == "public_record_contradiction_review_needed" for t in tiers)
    lines.append(
        f"Comet-augmented result: {low} low concern, {mod} moderate gaps, "
        f"{elev} elevated concerns, {high} high public-record concerns, "
        f"{contra} public-record contradictions. These are not fraud findings; "
        f"they are public-source procurement-integrity review priorities."
    )
    lines.append("")
    if warnings:
        lines.append("## Validation warnings")
        lines.append("")
        for w in warnings:
            lines.append(f"- {w}")
        lines.append("")

    for i, rec in enumerate(scored, start=1):
        cid = rec["candidate_id"]
        prior = prior_scores.get(cid, {})
        coverage = coverage_grade_from_comet(rec)
        lines.append(f"## {i}. {rec['prime_name']}")
        lines.append("")
        lines.append(f"- Candidate ID: `{cid}`")
        lines.append(f"- PIID: `{rec['piid']}`")
        lines.append(f"- Comet-evidence score: **{rec['score_from_comet_evidence']}**")
        lines.append(f"- Comet-evidence tier: `{rec['conviction_tier_from_comet_evidence']}`")
        lines.append(f"- Source coverage grade (Comet): {coverage}")
        if prior:
            lines.append(
                f"- Prior tier: `{prior.get('public_record_conviction_tier','')}`  "
                f"|  Prior score: {prior.get('public_evidence_concern_score','')}"
            )
        if rec.get("recommended_tier_from_comet"):
            lines.append(f"- Comet-recommended tier: `{rec['recommended_tier_from_comet']}`")
        lines.append("")
        lines.append("**Cited evidence items:**")
        cited = [it for it in rec["evidence_items"] if it.get("source_url")]
        for it in cited:
            lines.append(
                f"- (`{it['claim_type']}` / `{it['source_quality']}`) {it['finding']} "
                f"[source]({it['source_url']})"
            )
        if not cited:
            lines.append("- (no cited evidence items returned)")
        uncited = [it for it in rec["evidence_items"] if not it.get("source_url")]
        if uncited:
            lines.append("")
            lines.append("**Uncited claims (capped impact, treated as low-weight):**")
            for it in uncited:
                lines.append(f"- (`{it['claim_type']}`) {it['finding']}")
        lines.append("")
        lines.append("**Negative searches:**")
        for n in rec["negative_searches_completed"]:
            lines.append(f"- `{n['query']}` → {n['result']}{(' — ' + n['notes']) if n['notes'] else ''}")
        if not rec["negative_searches_completed"]:
            lines.append("- (none reported)")
        lines.append("")
        lines.append("**Score deltas applied:**")
        for d in rec["deltas"]:
            arrow = "+" if d["delta"] > 0 else ""
            src = f" [{d['source_url']}]" if d.get("source_url") else ""
            lines.append(f"- ({arrow}{d['delta']}) {d['reason']}{src}")
        lines.append("")
        if rec.get("bottom_line"):
            lines.append("**Comet bottom line:**")
            lines.append("")
            lines.append(rec["bottom_line"])
            lines.append("")
        lines.append("---")
        lines.append("")

    md = "\n".join(lines)
    forbidden_hits = grep_forbidden(md)
    if forbidden_hits:
        # Strip lines containing forbidden language. The disclaimer-format
        # check above already permits the standard disclaimer phrasings, so
        # any remaining hit is foreign content from Comet — drop it.
        cleaned = []
        for line in md.splitlines():
            lower = line.lower()
            if any(re.search(rf"\b{f}\b", lower) for f in FORBIDDEN) and not any(
                s in lower for s in DISCLAIMER_SUBSTRINGS
            ):
                cleaned.append(
                    "[redacted forbidden language — source contained a term outside "
                    "the public-source procurement-integrity register]"
                )
            else:
                cleaned.append(line)
        md = "\n".join(cleaned)
    md_path.write_text(md)
    files.append(md_path)

    return files


def main(argv: List[str] | None = None) -> int:
    args = parse_args(argv)

    if not args.input.exists():
        print(f"ERROR: Comet evidence file not found: {args.input}", file=sys.stderr)
        print("Generate the template first with:", file=sys.stderr)
        print("  python3 workflows/export_comet_research_prompts.py", file=sys.stderr)
        return 2

    raw_records = load_evidence_file(args.input)
    scored, warnings = ingest(raw_records)

    final_rows = load_final_candidates(args.final_candidates)
    prior = load_prior_scores(args.prior_scores)

    files = write_outputs(scored, warnings, final_rows, prior, args.output_dir)

    print(f"Ingested Comet evidence for {len(scored)} candidate(s).")
    for rec in scored:
        print(
            f"  - {rec['prime_name']:<45} score={rec['score_from_comet_evidence']:>3}  "
            f"tier={rec['conviction_tier_from_comet_evidence']:<45} "
            f"coverage={coverage_grade_from_comet(rec)}  "
            f"cited={rec['cited_official_or_high_count']}"
        )
    if warnings:
        print()
        print(f"Validation warnings: {len(warnings)}")
        for w in warnings[:10]:
            print(f"  - {w}")

    def _rel(p: Path) -> str:
        try:
            return str(p.relative_to(PROJECT_ROOT))
        except ValueError:
            return str(p)

    print()
    print("Files written:")
    for p in files:
        print(f"  {_rel(p)}")

    print()
    print("Next: rerun the survivor conviction review with manual Comet evidence:")
    print("  python3 workflows/run_survivor_conviction_review.py \\")
    print(f"    --manual-evidence {_rel(args.input)} \\")
    print("    --manual-comet-mode")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
