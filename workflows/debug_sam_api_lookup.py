#!/usr/bin/env python3
"""Debug SAM.gov API lookup shapes for a known public award/entity."""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.reviewer.public_document_autocollect import classify_result_relationship
from src.reviewer.sam_api_client import SamApiClient, SamApiError, extract_contract_award_fields, result_items


ATTEMPT_FIELDS = [
    "endpoint_family",
    "purpose",
    "url_without_api_key",
    "http_status",
    "response_byte_length",
    "top_level_keys",
    "result_count",
    "error_message",
    "exact_piid_matched",
    "referenced_idv_matched",
    "uei_cage_entity_matched",
    "raw_response_path",
]


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--piid", default="")
    parser.add_argument("--referenced-idv", default="")
    parser.add_argument("--uei", default="")
    parser.add_argument("--cage", default="")
    parser.add_argument("--entity", default="")
    parser.add_argument("--signed-date", default="")
    parser.add_argument("--max-api-results", type=int, default=10)
    parser.add_argument("--output-dir", type=Path, default=PROJECT_ROOT / "outputs" / "document_acquisition" / "debug_sam")
    return parser.parse_args(argv)


def project_path(path: Path) -> Path:
    return path if path.is_absolute() else PROJECT_ROOT / path


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    output_dir = project_path(args.output_dir)
    raw_dir = output_dir / "raw_responses"
    raw_dir.mkdir(parents=True, exist_ok=True)
    candidate = {
        "PIID": args.piid,
        "referenced_idv": args.referenced_idv,
        "UEI": args.uei,
        "CAGE": args.cage,
        "entity": args.entity,
    }
    client = SamApiClient(os.environ.get("SAM_API_KEY", ""))
    try:
        attempts = client.debug_lookup(
            piid=args.piid,
            referenced_idv=args.referenced_idv,
            uei=args.uei,
            cage=args.cage,
            entity=args.entity,
            signed_date=args.signed_date,
            max_results=args.max_api_results,
        )
    except SamApiError as exc:
        output_dir.mkdir(parents=True, exist_ok=True)
        (output_dir / "debug_summary.md").write_text(f"# SAM API Debug Summary\n\nDebug failed: {exc}\n", encoding="utf-8")
        print(f"Debug failed: {exc}")
        return 1

    endpoint_rows: list[dict[str, str]] = []
    parsed_results: dict[str, list[dict[str, Any]]] = {"opportunities": [], "contract_awards": [], "entity": [], "exclusions": []}
    for idx, attempt in enumerate(attempts, start=1):
        raw_path = raw_dir / f"{idx:03d}_{attempt.family}_{attempt.purpose}.json"
        raw_path.write_bytes(attempt.raw_response)
        results = result_items(attempt.payload, attempt.family)
        matches = [classify_result_relationship(result, candidate) for result in results]
        for result, match in zip(results, matches):
            parsed_results.setdefault(attempt.family, []).append(
                {
                    "endpoint_family": attempt.family,
                    "purpose": attempt.purpose,
                    "match_classification": match,
                    "award_fields": extract_contract_award_fields(result),
                    "result": result,
                }
            )
        endpoint_rows.append(
            {
                "endpoint_family": attempt.family,
                "purpose": attempt.purpose,
                "url_without_api_key": attempt.redacted_url,
                "http_status": str(attempt.http_status),
                "response_byte_length": str(attempt.response_bytes),
                "top_level_keys": ";".join(attempt.top_level_keys),
                "result_count": str(attempt.result_count),
                "error_message": attempt.error_message,
                "exact_piid_matched": "yes" if "direct_exact_piid_match" in matches else "no",
                "referenced_idv_matched": "yes" if any(match in {"direct_exact_referenced_idv_match", "related_award_family_context"} for match in matches) else "no",
                "uei_cage_entity_matched": "yes" if any(match in {"direct_exact_uei_match", "direct_exact_cage_match", "entity_name_match", "related_award_family_context"} for match in matches) else "no",
                "raw_response_path": str(raw_path),
            }
        )

    with (output_dir / "attempted_endpoints.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=ATTEMPT_FIELDS)
        writer.writeheader()
        writer.writerows(endpoint_rows)
    (output_dir / "parsed_results.json").write_text(json.dumps(parsed_results, indent=2, sort_keys=True), encoding="utf-8")
    summary = build_summary(endpoint_rows, parsed_results)
    (output_dir / "debug_summary.md").write_text(summary, encoding="utf-8")
    print(summary)
    return 0


def build_summary(endpoint_rows: list[dict[str, str]], parsed_results: dict[str, list[dict[str, Any]]]) -> str:
    families = ("opportunities", "contract_awards", "entity", "exclusions")
    quota_rows = [
        row
        for row in endpoint_rows
        if row.get("http_status") == "429"
        or "throttled" in row.get("error_message", "").lower()
        or "quota" in row.get("error_message", "").lower()
    ]
    quota_limited = bool(endpoint_rows) and len(quota_rows) == len(endpoint_rows)
    next_access = first_next_access(endpoint_rows)
    lines = [
        "# SAM API Debug Summary",
        "",
        "Public-source acquisition debugging only. This output records API/search behavior and does not promote candidates or score concern evidence.",
        "",
        "## Result Counts",
        "",
    ]
    for family in families:
        attempt_count = sum(1 for row in endpoint_rows if row["endpoint_family"] == family)
        result_count = len(parsed_results.get(family, []))
        lines.append(f"- {family}: {result_count} parsed result(s) across {attempt_count} attempt(s)")
    known_positive_found = any(item.get("match_classification") == "direct_exact_piid_match" for item in parsed_results.get("contract_awards", []))
    lines.extend(
        [
            "",
            f"Known-positive award found by exact PIID: {'yes' if known_positive_found else 'no'}",
            f"SAM API quota/access limited all attempts: {'yes' if quota_limited else 'no'}",
        ]
    )
    if next_access:
        lines.append(f"Next SAM API access time reported: {next_access}")
    if quota_limited:
        lines.extend(
            [
                "",
                "Interpretation: SAM.gov throttled every attempted endpoint, so this run cannot determine whether the known-positive award is exposed through these API parameters. Treat this as an acquisition-system retry condition only; it is not public-record concern evidence.",
            ]
        )
    status_counts: dict[str, int] = {}
    for row in endpoint_rows:
        status = row.get("http_status") or "0"
        status_counts[status] = status_counts.get(status, 0) + 1
    if status_counts:
        lines.extend(["", "## HTTP Status Counts", ""])
        for status, count in sorted(status_counts.items()):
            lines.append(f"- {status}: {count}")
    lines.extend(
        [
            "",
            "## Outputs",
            "",
            "- `attempted_endpoints.csv`",
            "- `raw_responses/`",
            "- `parsed_results.json`",
        ]
    )
    return "\n".join(lines).rstrip() + "\n"


def first_next_access(endpoint_rows: list[dict[str, str]]) -> str:
    marker = "next access time:"
    for row in endpoint_rows:
        message = row.get("error_message", "")
        lower = message.lower()
        if marker not in lower:
            continue
        idx = lower.index(marker) + len(marker)
        return message[idx:].strip()
    return ""


if __name__ == "__main__":
    raise SystemExit(main())
