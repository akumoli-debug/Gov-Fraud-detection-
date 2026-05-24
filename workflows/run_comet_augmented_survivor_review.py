#!/usr/bin/env python3
"""Validate, ingest, and rerun the Comet-augmented survivor review."""

from __future__ import annotations

import argparse
import csv
import json
import subprocess
import sys
from pathlib import Path
from typing import List

PROJECT_ROOT = Path(__file__).resolve().parents[1]
OUTPUT_DIR = PROJECT_ROOT / "outputs" / "fluid_review"
DEFAULT_FILLED = OUTPUT_DIR / "comet_evidence_filled.jsonl"
VALIDATED = OUTPUT_DIR / "comet_evidence_validated.jsonl"
INGESTED = OUTPUT_DIR / "comet_ingested_evidence.jsonl"
TASK_PACK = OUTPUT_DIR / "comet_task_pack_for_user.md"
SUMMARY = OUTPUT_DIR / "comet_augmented_final_summary.md"
SCOPED_FILLED = OUTPUT_DIR / "comet_evidence_survivor_5_only.jsonl"
SURVIVOR_IDS = {
    "ardent-70Z02325C932",
    "ardent-70SBUR23C000",
    "ardent-70RCSA22C000",
    "ardent-70SBUR22C000",
    "ardent-70Z02325CSAL",
}


def parse_args(argv: List[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input", type=Path, default=DEFAULT_FILLED)
    p.add_argument("--output-dir", type=Path, default=OUTPUT_DIR)
    return p.parse_args(argv)


def _rel(path: Path) -> str:
    try:
        return str(path.relative_to(PROJECT_ROOT))
    except ValueError:
        return str(path)


def write_summary(lines: List[str]) -> None:
    SUMMARY.parent.mkdir(parents=True, exist_ok=True)
    SUMMARY.write_text("\n".join(lines).rstrip() + "\n")


def run_step(cmd: List[str]) -> int:
    print()
    print("Running: " + " ".join(_rel(Path(c)) if c.startswith(str(PROJECT_ROOT)) else c for c in cmd))
    proc = subprocess.run(cmd, cwd=PROJECT_ROOT)
    return proc.returncode


def load_survivor_scores(path: Path) -> List[dict[str, str]]:
    if not path.exists():
        return []
    with path.open() as f:
        return list(csv.DictReader(f))


def write_scoped_survivor_input(path: Path, output: Path) -> Path:
    """Write a survivor-only evidence file when the filled input has extras."""
    records: list[dict[str, object]] = []
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            text = line.strip()
            if not text:
                continue
            try:
                payload = json.loads(text)
            except json.JSONDecodeError:
                records.append({"__raw_invalid_json__": text})
                continue
            if str(payload.get("candidate_id", "")) in SURVIVOR_IDS:
                records.append(payload)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8") as fh:
        for record in records:
            fh.write(json.dumps(record) + "\n")
    return output


def main(argv: List[str] | None = None) -> int:
    args = parse_args(argv)
    filled = args.input

    if not filled.exists():
        msg = (
            "Comet must be run interactively. Open outputs/fluid_review/comet_task_pack_for_user.md, "
            "paste each prompt into Comet, and save JSONL to outputs/fluid_review/comet_evidence_filled.jsonl."
        )
        print(msg)
        write_summary([
            "# Comet-augmented survivor review summary",
            "",
            "Status: waiting for Comet evidence.",
            "",
            f"- Task pack: `{_rel(TASK_PACK)}`",
            f"- Expected filled evidence: `{_rel(DEFAULT_FILLED)}`",
            "- Ingested: no",
            "- Survivor rerun: no",
            "",
            msg,
        ])
        return 0

    scoped_filled = write_scoped_survivor_input(filled, SCOPED_FILLED)
    if scoped_filled != filled:
        print(f"Scoped survivor evidence written: {_rel(scoped_filled)}")

    validate_cmd = [
        sys.executable,
        str(PROJECT_ROOT / "workflows" / "validate_comet_evidence.py"),
        "--input",
        str(scoped_filled),
        "--output",
        str(VALIDATED),
    ]
    rc = run_step(validate_cmd)
    if rc != 0:
        write_summary([
            "# Comet-augmented survivor review summary",
            "",
            "Status: validation did not pass.",
            "",
            f"- Filled evidence: `{_rel(filled)}`",
            f"- Scoped survivor evidence: `{_rel(scoped_filled)}`",
            "- Ingested: no",
            "- Survivor rerun: no",
            "",
            "Run `python3 workflows/validate_comet_evidence.py` for line-level details.",
        ])
        return rc

    ingest_cmd = [
        sys.executable,
        str(PROJECT_ROOT / "workflows" / "ingest_comet_evidence.py"),
        "--input",
        str(VALIDATED),
        "--output-dir",
        str(args.output_dir),
    ]
    rc = run_step(ingest_cmd)
    if rc != 0:
        write_summary([
            "# Comet-augmented survivor review summary",
            "",
            "Status: ingest did not complete.",
            "",
            f"- Validated evidence: `{_rel(VALIDATED)}`",
            "- Ingested: no",
            "- Survivor rerun: no",
        ])
        return rc

    survivor_cmd = [
        sys.executable,
        str(PROJECT_ROOT / "workflows" / "run_survivor_conviction_review.py"),
        "--manual-evidence",
        str(INGESTED),
        "--manual-comet-mode",
    ]
    rc = run_step(survivor_cmd)
    if rc != 0:
        write_summary([
            "# Comet-augmented survivor review summary",
            "",
            "Status: survivor rerun did not complete.",
            "",
            f"- Ingested evidence: `{_rel(INGESTED)}`",
            "- Ingested: yes",
            "- Survivor rerun: no",
        ])
        return rc

    rows = load_survivor_scores(OUTPUT_DIR / "survivor_5_conviction_scores.csv")
    lines = [
        "# Comet-augmented survivor review summary",
        "",
        "Status: complete.",
        "",
        f"- Filled evidence: `{_rel(filled)}`",
        f"- Scoped survivor evidence: `{_rel(scoped_filled)}`",
        f"- Validated evidence: `{_rel(VALIDATED)}`",
        f"- Ingested evidence: `{_rel(INGESTED)}`",
        "- Ingested: yes",
        "- Survivor rerun: yes",
        "",
        "## Candidate results",
        "",
    ]
    if rows:
        for row in rows:
            lines.append(
                "- {prime}: score {score}, tier `{tier}`, coverage {coverage}, next `{next_step}`".format(
                    prime=row.get("prime_name", ""),
                    score=row.get("public_evidence_concern_score", ""),
                    tier=row.get("public_record_conviction_tier", ""),
                    coverage=row.get("source_coverage_grade", ""),
                    next_step=row.get("recommended_next_step", ""),
                )
            )
    else:
        lines.append("- Survivor score CSV was not found after rerun.")
    write_summary(lines)
    print()
    print(f"Final summary written: {_rel(SUMMARY)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
