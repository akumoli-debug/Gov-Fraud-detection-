#!/usr/bin/env python3
"""Export a third-pass Comet/manual research pack for unresolved latent leads."""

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


def project_path(path: Path) -> Path:
    return path if path.is_absolute() else PROJECT_ROOT / path


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--diversified", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--only-route", default="public_source_followup_benign_support_present")
    parser.add_argument("--top-n", type=int, default=8)
    return parser.parse_args(argv)


def select_candidates(rows: list[dict[str, str]], only_route: str, top_n: int) -> list[dict[str, str]]:
    selected = [row for row in rows if clean_text(row.get("second_pass_route")) == only_route]
    selected.sort(key=lambda row: (int(float(row.get("diversified_rank") or 9999)), -float(row.get("second_pass_public_record_concern_score") or 0)))
    return selected[:top_n]


def render_prompt(row: dict[str, Any], idx: int) -> str:
    return "\n".join(
        [
            f"## Candidate {idx}: {clean_output(row.get('entity'))} / {clean_output(row.get('piid'))}",
            "",
            "Return one JSON object matching the template for this candidate. Every factual claim must have a URL and source title in `sources`.",
            "",
            "Verify with source-backed answers:",
            "- exact PIID / award amount / DHS component",
            "- recipient legal entity and parent/subsidiary relationship",
            "- award scope and NAICS/PSC",
            "- public capability match",
            "- official/quasi-official sources found",
            "- SAM.gov status if available",
            "- state registration status if available",
            "- address/office/operating footprint",
            "- LinkedIn/headcount/jobs only as weak supporting context",
            "- public past performance or incumbent evidence",
            "- negative search across DOJ, DHS OIG, GAO, CourtListener, SAM exclusions",
            "- strongest benign explanation",
            "- strongest unresolved concern",
            "- whether any hard contradiction exists",
            "- URLs and source titles for every factual claim",
            "",
            "Do not make allegations or findings. If a fact cannot be verified publicly, mark the relevant field null or unknown and explain the limitation in `unresolved_public_concern`.",
            "",
            "Loaded candidate context:",
            f"- candidate_id: {clean_output(row.get('candidate_id'))}",
            f"- recipient/entity: {clean_output(row.get('entity'))}",
            f"- PIID: {clean_output(row.get('piid'))}",
            f"- amount: {money(row.get('amount_at_issue'))}",
            f"- DHS component: {clean_output(row.get('dhs_component'))}",
            f"- NAICS / PSC: {clean_output(row.get('naics'))} / {clean_output(row.get('psc'))}",
            f"- award description: {clean_output(row.get('award_description'))}",
            f"- second-pass reason: {clean_output(row.get('benign_incumbent_reasons'))}",
            "",
        ]
    )


def evidence_template(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "candidate_id": row.get("candidate_id", ""),
        "recipient_name": row.get("entity", ""),
        "piid": row.get("piid", ""),
        "amount": float(row.get("amount_at_issue") or 0),
        "sources": [
            {
                "url": "",
                "title": "",
                "source_type": "official|quasi_official|company|news|database|other",
                "claim": "",
                "supports": "benign|concern|neutral",
                "confidence": "high|medium|low",
            }
        ],
        "award_linkage_confirmed": None,
        "known_public_adverse_case_found": None,
        "capability_match": "strong|partial|weak|contradiction|unknown",
        "sam_or_registration_issue": None,
        "state_registration_issue": None,
        "required_license_issue": None,
        "thin_footprint_issue": None,
        "procurement_pattern_issue": None,
        "network_or_shared_address_issue": None,
        "benign_explanation": "",
        "unresolved_public_concern": "",
        "recommended_route": "benign_explanation_confirmed|public_gap_only|agency_file_needed_not_publicly_confirmable|elevated_public_record_concern|high_public_record_concern",
    }


def write_task_pack(path: Path, candidates: list[dict[str, str]]) -> None:
    lines = [
        "# Third-Pass Latent DHS Comet Task Pack",
        "",
        "Use public sources only. These are procurement-integrity triage candidates, not allegations or findings.",
        "Return one JSON object per candidate using the schema shown in the template file.",
        "",
        "Validation guardrails:",
        "- No URL means the row will be rejected.",
        "- Company websites, generic search snippets, LinkedIn, headcount, or jobs pages cannot independently upgrade a candidate.",
        "- Elevated/high concern requires actual source-backed concern evidence.",
        "- High concern requires at least two official/quasi-official concern-supporting sources.",
        "- Strong source-backed benign explanations should route to benign_explanation_confirmed or agency_file_needed_not_publicly_confirmable.",
        "",
    ]
    for idx, row in enumerate(candidates, start=1):
        lines.append(render_prompt(row, idx))
    path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")


def write_template(path: Path, candidates: list[dict[str, str]]) -> None:
    with path.open("w", encoding="utf-8") as fh:
        for row in candidates:
            fh.write(json.dumps(evidence_template(row), sort_keys=True) + "\n")


def write_checklist(path: Path, candidates: list[dict[str, str]]) -> None:
    fields = [
        "candidate_id",
        "diversified_rank",
        "entity",
        "piid",
        "amount_at_issue",
        "dhs_component",
        "naics",
        "psc",
        "award_linkage_checked",
        "capability_checked",
        "sam_checked",
        "state_registration_checked",
        "adverse_no_hit_checked",
        "benign_explanation_checked",
        "hard_contradiction_checked",
        "jsonl_filled",
    ]
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for row in candidates:
            out = {field: row.get(field, "") for field in fields}
            for field in fields[8:]:
                out[field] = "no"
            writer.writerow(out)


def export_pack(diversified: Path, output_dir: Path, only_route: str, top_n: int) -> list[Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    candidates = select_candidates(load_csv(diversified), only_route, top_n)
    pack = output_dir / "comet_task_pack_8.md"
    template = output_dir / "comet_evidence_template_8.jsonl"
    checklist = output_dir / "candidate_research_checklist_8.csv"
    write_task_pack(pack, candidates)
    write_template(template, candidates)
    write_checklist(checklist, candidates)
    return [pack, template, checklist]


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    diversified = project_path(args.diversified)
    output_dir = project_path(args.output_dir)
    files = export_pack(diversified, output_dir, args.only_route, args.top_n)
    selected = select_candidates(load_csv(diversified), args.only_route, args.top_n)
    print(f"Exported third-pass task pack candidates: {len(selected)}")
    for row in selected:
        print(f"- {row.get('diversified_rank')}: {row.get('entity')} | {row.get('piid')} | {money(row.get('amount_at_issue'))}")
    print("Files created:")
    for path in files:
        try:
            print(f"- {path.relative_to(PROJECT_ROOT)}")
        except ValueError:
            print(f"- {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
