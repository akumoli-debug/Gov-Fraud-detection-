"""Case packet rendering for DHS adverse-evidence hunt outputs."""

from __future__ import annotations

import csv
import re
from pathlib import Path
from typing import Any

from src.reviewer.safety import scan


ALLOWED_OFFICIAL_CONTEXT_TERMS = {
    "fraud",
}


def safe_filename(name: str) -> str:
    base = re.sub(r"[^A-Za-z0-9._-]+", "_", name.strip())[:90].strip("_")
    return base or "case"


def forbidden_output_hits(text: str) -> list[str]:
    """Safety scan with allowance for the word used in official source titles."""
    return [term for term in scan(text) if term not in ALLOWED_OFFICIAL_CONTEXT_TERMS]


def _money(value: Any) -> str:
    try:
        return f"${float(value):,.2f}"
    except (TypeError, ValueError):
        return ""


def render_case_packet(case: dict[str, Any]) -> str:
    status = str(case.get("official_status") or "")
    status_note = ""
    if status == "settlement_allegations_only":
        status_note = "DOJ settlement record: allegations resolved by settlement are allegations only unless the source states a conviction."
    elif status == "lawsuit_allegations_only":
        status_note = "DOJ lawsuit record: allegations in a complaint are allegations only unless resolved by later official record."
    elif status == "conviction":
        status_note = "Official conviction record: use only the conviction language stated by the official source."
    lines = [
        f"# {case.get('entity_name', 'Unknown entity')}",
        "",
        "Public-corroborated procurement-integrity case for agency-file review.",
        "",
        "## DHS Award Over $1M",
        "",
        f"- PIID: `{case.get('piid', '')}`",
        f"- Contract award key: `{case.get('contract_award_unique_key', '')}`",
        f"- DHS component: {case.get('dhs_component', '')}",
        f"- Amount: {_money(case.get('amount'))}",
        f"- Award date: {case.get('award_date', '')}",
        f"- NAICS / PSC: {case.get('naics', '')} / {case.get('psc', '')}",
        f"- Competition path: {case.get('extent_competed', '')}; {case.get('solicitation_procedures', '')}; {case.get('set_aside', '')}",
        f"- Description: {case.get('award_description', '')}",
        "",
        "## Official Adverse Public Evidence",
        "",
        f"- Source: {case.get('source_name', '')}",
        f"- Source date: {case.get('source_date', '')}",
        f"- URL: {case.get('source_url', '')}",
        f"- Official status: {status or 'official adverse public record'}",
        f"- Status note: {status_note}",
        f"- Summary: {case.get('adverse_summary', '')}",
        "",
        "## Linkage And Score",
        "",
        f"- Award linkage confidence: {case.get('award_linkage_confidence', '')}",
        f"- Match basis: {case.get('match_basis', '')}",
        f"- Manual review required: {case.get('manual_review_required', '')}",
        f"- Concern score: {case.get('public_record_concern_score', '')}",
        f"- Tier: `{case.get('public_record_concern_tier', '')}`",
        f"- Score reasons: {case.get('score_reasons', '')}",
        "",
        "## Review Notes",
        "",
        f"- Benign explanations tested: {case.get('benign_explanations_tested', '')}",
        f"- Missing agency-file records: {case.get('missing_agency_file_records', '')}",
        f"- Recommended next step: {case.get('recommended_next_step', '')}",
        "",
    ]
    return "\n".join(lines)


def write_case_packets(cases: list[dict[str, Any]], packet_dir: Path) -> list[Path]:
    packet_dir.mkdir(parents=True, exist_ok=True)
    for old_packet in packet_dir.glob("*.md"):
        old_packet.unlink()
    written: list[Path] = []
    for idx, case in enumerate(cases, start=1):
        path = packet_dir / f"{idx:02d}_{safe_filename(str(case.get('entity_name') or 'case'))}.md"
        text = render_case_packet(case)
        hits = forbidden_output_hits(text)
        if hits:
            raise ValueError(f"Forbidden language in case packet {path}: {hits}")
        path.write_text(text, encoding="utf-8")
        written.append(path)
    return written


def write_linkage_review_packets(cases: list[dict[str, Any]], packet_dir: Path) -> list[Path]:
    return write_case_packets(cases, packet_dir)


def write_cases_markdown(cases: list[dict[str, Any]], path: Path) -> None:
    lines = [
        "# DHS High-Confidence Public Cases",
        "",
        "These are public-corroborated procurement-integrity cases and agency-file review candidates.",
        "",
    ]
    if not cases:
        lines.append("No tier 1 or tier 2 public-record concern cases were produced from available local evidence.")
    for case in cases:
        lines.extend(
            [
                f"## {case.get('entity_name', '')}",
                "",
                f"- Tier: `{case.get('public_record_concern_tier', '')}`",
                f"- Score: {case.get('public_record_concern_score', '')}",
                f"- DHS award: `{case.get('piid', '')}` ({_money(case.get('amount'))})",
                f"- Official adverse source: {case.get('source_name', '')}",
                f"- Linkage: {case.get('match_basis', '')}",
                f"- Recommended next step: {case.get('recommended_next_step', '')}",
                "",
            ]
        )
    text = "\n".join(lines).rstrip() + "\n"
    hits = forbidden_output_hits(text)
    if hits:
        raise ValueError(f"Forbidden language in markdown summary {path}: {hits}")
    path.write_text(text, encoding="utf-8")


def write_csv(path: Path, rows: list[dict[str, Any]], fieldnames: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
