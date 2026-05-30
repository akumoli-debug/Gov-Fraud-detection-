#!/usr/bin/env python3
"""Export fourth-pass source-recovery tasks for agency-file-needed latent candidates."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.reviewer.latent_case_packets import clean_output, money
from src.reviewer.latent_comet_adjudication import load_csv
from src.reviewer.latent_signal_extractors import clean_text
from src.reviewer.latent_source_recovery import select_recovery_candidates


def project_path(path: Path) -> Path:
    return path if path.is_absolute() else PROJECT_ROOT / path


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--adjudicated", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--routes", default="agency_file_needed_not_publicly_confirmable")
    return parser.parse_args(argv)


def route_set(value: str) -> set[str]:
    return {clean_text(part) for part in value.split(",") if clean_text(part)}


def source_stub() -> dict[str, str]:
    return {
        "url": "",
        "title": "",
        "source_type": "official|quasi_official|company|news|database|other",
        "claim": "",
        "supports": "benign|concern|neutral",
        "confidence": "high|medium|low",
    }


def template_row(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "candidate_id": row.get("candidate_id", ""),
        "recipient_name": row.get("entity", ""),
        "piid": row.get("piid", ""),
        "award_linkage_sources": [source_stub()],
        "capability_sources": [source_stub()],
        "benign_sources": [source_stub()],
        "concern_sources": [source_stub()],
        "negative_search_sources": [source_stub()],
        "award_linkage_confirmed": None,
        "capability_match": "strong|partial|weak|contradiction|unknown",
        "official_concern_factor_count": 0,
        "total_independent_concern_factor_count": 0,
        "strong_benign_explanation_found": False,
        "hard_public_contradiction_found": False,
        "recommended_route": "benign_explanation_confirmed|public_gap_only|agency_file_needed_not_publicly_confirmable|elevated_public_record_concern|high_public_record_concern",
        "analyst_note": "",
    }


def prompt(row: dict[str, Any], idx: int) -> str:
    return "\n".join(
        [
            f"## Candidate {idx}: {clean_output(row.get('entity'))} / {clean_output(row.get('piid'))}",
            "",
            "Find source URLs for this specific candidate. Every factual claim must include URL, title, source type, quote or paraphrased claim, and whether it supports benign, concern, or neutral.",
            "",
            "1. Official award identity",
            "- PIID",
            "- DHS component",
            "- award amount",
            "- award description",
            "- NAICS/PSC",
            "- contract type",
            "- competition / number of offers / sole source status if available",
            "",
            "2. Official/quasi-official entity identity",
            "- SAM.gov profile if accessible",
            "- UEI/CAGE if available",
            "- state registration",
            "- parent/subsidiary/JV relationship",
            "- AbilityOne / set-aside / public-authority / disaster-response / OEM / specialty-vendor explanation if applicable",
            "",
            "3. Public capability match",
            "- official or company source showing relevant capability",
            "- past performance",
            "- contract vehicle",
            "- DHS/CBP/FEMA/USCG prior award history",
            "- product/service page that matches the award scope",
            "",
            "4. Concern-only checks",
            "- DOJ",
            "- DHS OIG",
            "- GAO",
            "- CourtListener",
            "- SAM exclusions",
            "- state corporate status issue",
            "- licensing/certification issue if relevant",
            "- hard contradiction between public capability/status and award scope",
            "",
            "Do not make allegations or findings. Missing public evidence is not concern evidence.",
            "",
            "Loaded candidate context:",
            f"- candidate_id: {clean_output(row.get('candidate_id'))}",
            f"- recipient/entity: {clean_output(row.get('entity'))}",
            f"- PIID: {clean_output(row.get('piid'))}",
            f"- amount: {money(row.get('amount_at_issue'))}",
            f"- DHS component: {clean_output(row.get('dhs_component'))}",
            f"- NAICS / PSC: {clean_output(row.get('naics'))} / {clean_output(row.get('psc'))}",
            f"- third-pass note: {clean_output(row.get('unresolved_public_concern'))}",
            f"- previous validation errors: {clean_output(row.get('validation_errors'))}",
            "",
        ]
    )


def export_pack(adjudicated: Path, output_dir: Path, routes: set[str]) -> list[Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    candidates = select_recovery_candidates(load_csv(adjudicated), routes)
    pack = output_dir / "source_recovery_task_pack_3.md"
    template = output_dir / "source_recovery_template_3.jsonl"
    checklist = output_dir / "source_recovery_checklist_3.csv"

    lines = [
        "# Fourth-Pass Latent Source Recovery Task Pack",
        "",
        "Use public sources only. These are procurement-integrity triage candidates, not allegations or findings.",
        "The goal is to recover PIID-specific source URLs or confirm that public records remain insufficient.",
        "",
        "Validation guardrails:",
        "- Rows with no URLs will be rejected.",
        "- Missing website, thin footprint, LinkedIn/headcount, jobs, or company-only sources cannot upgrade concern.",
        "- Elevated concern requires at least one official/quasi-official concern source and at least three independent concern factors.",
        "- High concern still requires the existing 80+ gate.",
        "",
    ]
    for idx, row in enumerate(candidates, start=1):
        lines.append(prompt(row, idx))
    pack.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")

    with template.open("w", encoding="utf-8") as fh:
        for row in candidates:
            fh.write(json.dumps(template_row(row), sort_keys=True) + "\n")

    fields = [
        "candidate_id",
        "entity",
        "piid",
        "amount_at_issue",
        "award_identity_recovered",
        "entity_identity_recovered",
        "capability_recovered",
        "benign_checked",
        "concern_checks_completed",
        "jsonl_filled",
    ]
    with checklist.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for row in candidates:
            out = {field: row.get(field, "") for field in fields}
            for field in fields[4:]:
                out[field] = "no"
            writer.writerow(out)
    return [pack, template, checklist]


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    files = export_pack(project_path(args.adjudicated), project_path(args.output_dir), route_set(args.routes))
    candidates = select_recovery_candidates(load_csv(project_path(args.adjudicated)), route_set(args.routes))
    print(f"Exported source-recovery candidates: {len(candidates)}")
    for row in candidates:
        print(f"- {row.get('entity')} | {row.get('piid')} | {money(row.get('amount_at_issue'))}")
    print("Files created:")
    for path in files:
        try:
            print(f"- {path.relative_to(PROJECT_ROOT)}")
        except ValueError:
            print(f"- {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
