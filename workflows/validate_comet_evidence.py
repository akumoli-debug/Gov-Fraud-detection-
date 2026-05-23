#!/usr/bin/env python3
"""Validate pasted Comet evidence before ingestion.

Default input:
  outputs/fluid_review/comet_evidence_filled.jsonl

If the JSONL is valid and matches the expected candidate set, this writes:
  outputs/fluid_review/comet_evidence_validated.jsonl
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.reviewer.comet_evidence import validate_record  # noqa: E402

OUTPUT_DIR_DEFAULT = PROJECT_ROOT / "outputs" / "fluid_review"
DEFAULT_INPUT = OUTPUT_DIR_DEFAULT / "comet_evidence_filled.jsonl"
DEFAULT_OUTPUT = OUTPUT_DIR_DEFAULT / "comet_evidence_validated.jsonl"
DEFAULT_EXPECTED = OUTPUT_DIR_DEFAULT / "comet_empty_filled_file.jsonl"
FALLBACK_EXPECTED = OUTPUT_DIR_DEFAULT / "comet_evidence_template.jsonl"


def parse_args(argv: List[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    p.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    p.add_argument(
        "--expected-template",
        type=Path,
        default=DEFAULT_EXPECTED,
        help="JSONL template whose candidate_ids define the expected count.",
    )
    return p.parse_args(argv)


def _rel(path: Path) -> str:
    try:
        return str(path.relative_to(PROJECT_ROOT))
    except ValueError:
        return str(path)


def read_expected_ids(path: Path) -> List[str]:
    if not path.exists() and path == DEFAULT_EXPECTED and FALLBACK_EXPECTED.exists():
        path = FALLBACK_EXPECTED
    if not path.exists():
        return []
    out: List[str] = []
    with path.open() as f:
        for line in f:
            s = line.strip()
            if not s:
                continue
            try:
                obj = json.loads(s)
            except json.JSONDecodeError:
                continue
            cid = str(obj.get("candidate_id", "") or "").strip()
            if cid and cid not in out:
                out.append(cid)
    return out


def read_jsonl_strict(path: Path) -> Tuple[List[Tuple[int, Dict[str, Any]]], List[str]]:
    records: List[Tuple[int, Dict[str, Any]]] = []
    errors: List[str] = []
    with path.open() as f:
        for line_no, line in enumerate(f, start=1):
            s = line.strip()
            if not s:
                continue
            try:
                obj = json.loads(s)
            except json.JSONDecodeError as exc:
                errors.append(f"line {line_no}: JSON parse error at column {exc.colno}: {exc.msg}")
                continue
            if not isinstance(obj, dict):
                errors.append(f"line {line_no}: top-level JSON value must be an object")
                continue
            records.append((line_no, obj))
    return records, errors


def validate_records(
    numbered_records: List[Tuple[int, Dict[str, Any]]],
    expected_ids: List[str],
) -> Tuple[List[Dict[str, Any]], List[str], List[str], Tuple[int, int]]:
    cleaned: List[Dict[str, Any]] = []
    warnings: List[str] = []
    errors: List[str] = []
    seen_ids: List[str] = []
    source_total = 0
    source_present = 0

    for line_no, raw in numbered_records:
        norm, record_warnings = validate_record(raw)
        cid = norm.get("candidate_id", "")
        if not cid:
            errors.append(f"line {line_no}: missing candidate_id")
        elif cid in seen_ids:
            warnings.append(f"line {line_no}: duplicate candidate_id {cid}; downstream ingest will merge records")
        elif cid:
            seen_ids.append(cid)
        for warning in record_warnings:
            warnings.append(f"line {line_no} ({cid or '?'}): {warning}")
        for idx, item in enumerate(norm.get("evidence_items", []), start=1):
            source_total += 1
            if item.get("source_url"):
                source_present += 1
            else:
                warnings.append(
                    f"line {line_no} ({cid or '?'}), evidence_items[{idx}]: uncited item; source_url missing"
                )
        cleaned.append(norm)

    if expected_ids:
        expected_set = set(expected_ids)
        seen_set = set(seen_ids)
        if len(seen_set) != len(expected_set):
            errors.append(
                f"candidate count mismatch: expected {len(expected_set)}, found {len(seen_set)}"
            )
        missing = sorted(expected_set - seen_set)
        extra = sorted(seen_set - expected_set)
        if missing:
            errors.append(f"missing candidate_id(s): {', '.join(missing)}")
        if extra:
            errors.append(f"unexpected candidate_id(s): {', '.join(extra)}")
    else:
        warnings.append("expected candidate template not found; candidate count could not be checked")

    return cleaned, warnings, errors, (source_present, source_total)


def main(argv: List[str] | None = None) -> int:
    args = parse_args(argv)

    if not args.input.exists():
        print(f"Comet evidence file not found: {_rel(args.input)}", file=sys.stderr)
        print(
            "Comet must be run interactively. Open outputs/fluid_review/comet_task_pack_for_user.md, "
            "paste each prompt into Comet, and save JSONL to outputs/fluid_review/comet_evidence_filled.jsonl.",
            file=sys.stderr,
        )
        return 2

    expected_ids = read_expected_ids(args.expected_template)
    numbered_records, parse_errors = read_jsonl_strict(args.input)
    cleaned, warnings, validation_errors, source_counts = validate_records(numbered_records, expected_ids)
    errors = parse_errors + validation_errors

    source_present, source_total = source_counts
    rate = (source_present / source_total * 100.0) if source_total else 100.0

    print(f"Validated JSONL: {_rel(args.input)}")
    print(f"Candidate records: {len({r.get('candidate_id', '') for r in cleaned if r.get('candidate_id')})}")
    if expected_ids:
        print(f"Expected candidates: {len(expected_ids)}")
    print(f"source_url presence: {source_present}/{source_total} evidence_items ({rate:.1f}%)")

    if warnings:
        print()
        print(f"Warnings: {len(warnings)}")
        for warning in warnings:
            print(f"  - {warning}")

    if errors:
        print()
        print(f"Errors: {len(errors)}", file=sys.stderr)
        for error in errors:
            print(f"  - {error}", file=sys.stderr)
        print("No cleaned copy written.", file=sys.stderr)
        return 1

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w") as f:
        for record in cleaned:
            f.write(json.dumps(record) + "\n")
    print()
    print(f"Cleaned copy written: {_rel(args.output)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
