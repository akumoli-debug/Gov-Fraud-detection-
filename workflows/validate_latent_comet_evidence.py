#!/usr/bin/env python3
"""Validate third-pass latent Comet/manual evidence JSONL."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.reviewer.latent_comet_adjudication import load_jsonl, validation_table, write_csv


def project_path(path: Path) -> Path:
    return path if path.is_absolute() else PROJECT_ROOT / path


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=PROJECT_ROOT / "outputs" / "latent_hunt" / "third_pass" / "comet_evidence_validation.csv")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    input_path = project_path(args.input)
    output_path = project_path(args.output)
    rows = load_jsonl(input_path)
    table = validation_table(rows)
    write_csv(output_path, table, ["candidate_id", "valid", "errors", "source_count", "official_concern_source_count", "official_benign_source_count"])
    invalid = [row for row in table if row["valid"] != "yes"]
    print(f"Evidence rows checked: {len(table)}")
    print(f"Invalid rows: {len(invalid)}")
    print(f"Validation report: {output_path}")
    for row in invalid:
        print(f"- {row['candidate_id']}: {row['errors']}")
    return 1 if invalid else 0


if __name__ == "__main__":
    raise SystemExit(main())
