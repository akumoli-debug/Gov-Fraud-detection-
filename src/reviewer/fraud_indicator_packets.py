"""Packet, prompt, and summary rendering for typology-first review leads."""

from __future__ import annotations

import csv
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from src.reviewer.latent_case_packets import money
from src.reviewer.safety import redact_restricted, scan


FORBIDDEN_OUTPUT_PHRASES = {
    "high probability fraud",
    "conclusion of wrongdoing",
    "finding of wrongdoing",
    "fraud finding",
    "confirmed fraud",
}


def clean_output(value: Any) -> str:
    return redact_restricted(str(value or "").replace("\u200b", " ").strip())


def safe_filename(name: str) -> str:
    base = re.sub(r"[^A-Za-z0-9._-]+", "_", clean_output(name))[:100].strip("_")
    return base or "case"


def forbidden_hits(text: str) -> list[str]:
    lower = text.lower()
    hits = [phrase for phrase in FORBIDDEN_OUTPUT_PHRASES if phrase in lower]
    hits.extend(scan(text))
    return sorted(set(hits))


def write_csv(path: Path, rows: list[dict[str, Any]], fieldnames: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def render_case_packet(row: dict[str, Any], factors: list[dict[str, Any]]) -> str:
    lines = [
        f"# Public-Source Indicator Lead: {clean_output(row.get('entity'))}",
        "",
        "This packet is a procurement-integrity review candidate only. It is not an allegation, adjudication, or finding.",
        "",
        "## Candidate identity",
        f"- entity: {clean_output(row.get('entity'))}",
        f"- DHS component: {clean_output(row.get('dhs_component'))}",
        f"- PIID: {clean_output(row.get('piid'))}",
        f"- amount: {money(row.get('amount_at_issue'))}",
        f"- primary typology: {clean_output(row.get('primary_typology'))}",
        f"- route: {clean_output(row.get('fraud_indicator_route'))}",
        f"- score: {clean_output(row.get('fraud_indicator_score'))}",
        "",
        "## Why this is indicator-shaped",
    ]
    if factors:
        for factor in factors:
            lines.append(
                f"- {clean_output(factor.get('typology'))} / {clean_output(factor.get('factor'))}: "
                f"{clean_output(factor.get('evidence'))} "
                f"(source: {clean_output(factor.get('source_reference'))}; official/quasi-official: {'yes' if factor.get('official_or_quasi') else 'no'})"
            )
    else:
        lines.append("- No source-backed concern factor was extracted.")
    lines.extend(
        [
            "",
            "## Official or quasi-official concern sources",
        ]
    )
    official = [f for f in factors if f.get("official_or_quasi")]
    if official:
        for factor in official:
            lines.append(f"- {clean_output(factor.get('source_reference'))}: {clean_output(factor.get('factor'))}")
    else:
        lines.append("- None in loaded evidence.")
    lines.extend(
        [
            "",
            "## Benign explanations tested",
            f"- strength: {clean_output(row.get('benign_explanation_strength'))}",
            f"- summary: {clean_output(row.get('benign_explanation_summary'))}",
            "- Negative public searches, where present, mean no public adverse case was found in loaded records; they do not resolve agency-file questions.",
            "",
            "## What agency files would decide",
            "- solicitation, source-selection, J&A, set-aside eligibility, responsibility, and SAM records",
            "- state registration timing and responsibility file, where relevant",
            "- subcontracting plan, consent-to-subcontract, invoices, deliverables, and COR acceptance",
            "- price analysis, quantity/unit-price support, and modification history",
            "",
        ]
    )
    text = "\n".join(lines).rstrip() + "\n"
    hits = forbidden_hits(text)
    if hits:
        raise ValueError(f"Forbidden indicator packet language: {hits}")
    return text


def write_case_packets(rows: list[dict[str, Any]], factor_map: dict[str, list[dict[str, Any]]], packet_dir: Path) -> list[Path]:
    packet_dir.mkdir(parents=True, exist_ok=True)
    for old in packet_dir.glob("*.md"):
        old.unlink()
    written: list[Path] = []
    for idx, row in enumerate(rows, start=1):
        path = packet_dir / f"{idx:02d}_{safe_filename(str(row.get('primary_typology')))}_{safe_filename(str(row.get('entity')))}.md"
        path.write_text(render_case_packet(row, factor_map.get(row.get("candidate_id"), [])), encoding="utf-8")
        written.append(path)
    return written


def write_comet_prompts(path: Path, rows: list[dict[str, Any]], factor_map: dict[str, list[dict[str, Any]]]) -> None:
    lines = [
        "# Comet Public-Source Indicator Research Prompts",
        "",
        "Return sourced public evidence only. Do not make allegations, adjudications, or findings.",
        "",
    ]
    for row in rows:
        lines.extend(
            [
                f"## {clean_output(row.get('entity'))} / {clean_output(row.get('piid'))}",
                "",
                f"- primary typology: {clean_output(row.get('primary_typology'))}",
                f"- amount: {money(row.get('amount_at_issue'))}",
                f"- DHS component: {clean_output(row.get('dhs_component'))}",
                f"- award scope: {clean_output(row.get('award_description'))}",
                "",
                "Verify with URLs:",
                "- award and amount linkage",
                "- official/quasi-official concern sources for the typology",
                "- state registration, SAM, set-aside, SBA/OHA, affiliate, license, competition, modification, price, and subcontracting records as applicable",
                "- benign explanations including capability match, incumbent/specialty/OEM status, JV/mentor-protege, tribal/ANC/NHO, emergency/disaster authority, clean SAM/relevant NAICS, and public past performance",
                "- negative public adverse searches, reported only as no public adverse case found if no relevant result is found",
                "",
            ]
        )
        for factor in factor_map.get(row.get("candidate_id"), []):
            lines.append(f"- loaded factor to verify: {clean_output(factor.get('factor'))} / {clean_output(factor.get('evidence'))}")
        lines.append("")
    text = "\n".join(lines).rstrip() + "\n"
    hits = forbidden_hits(text)
    if hits:
        raise ValueError(f"Forbidden indicator prompt language: {hits}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def write_summary(path: Path, rows: list[dict[str, Any]], factors: dict[str, list[dict[str, Any]]], files: list[Path], project_root: Path) -> None:
    by_route = Counter(row.get("fraud_indicator_route", "") for row in rows)
    by_typology = Counter()
    per_typology: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        for typology in str(row.get("typologies", "")).split(";"):
            if typology:
                by_typology[typology] += 1
        per_typology[row.get("primary_typology", "")].append(row)

    high = [row for row in rows if row.get("fraud_indicator_route") == "high_public_record_concern"]
    lines = [
        "# Public-Source Indicator-First Hunt Summary",
        "",
        "This workflow organizes DHS public-source procurement-integrity review candidates by typology. It does not make allegations, adjudications, or findings.",
        "",
        "## Counts by typology queue",
        "",
    ]
    for typology, count in sorted(by_typology.items()):
        lines.append(f"- {typology}: {count}")
    if not by_typology:
        lines.append("- No typology queue candidates were scored.")
    lines.extend(["", "## Counts by route", ""])
    for route, count in sorted(by_route.items()):
        lines.append(f"- {route}: {count}")
    lines.extend(["", "## Top candidates per typology", ""])
    for typology in sorted(k for k in per_typology if k):
        lines.append(f"### {typology}")
        for row in sorted(per_typology[typology], key=lambda r: (-int(r.get("fraud_indicator_score") or 0), r.get("entity", "")))[:5]:
            official = [f for f in factors.get(row.get("candidate_id"), []) if f.get("official_or_quasi")]
            lines.append(
                f"- {row.get('fraud_indicator_score')} `{row.get('fraud_indicator_route')}`: "
                f"{clean_output(row.get('entity'))} / {clean_output(row.get('piid'))} / {money(row.get('amount_at_issue'))}"
            )
            lines.append(f"  why indicator-shaped: {clean_output(row.get('score_reasons'))}")
            lines.append(f"  official/quasi-official concern sources: {len(official)}")
            lines.append(f"  benign explanations tested: {clean_output(row.get('benign_explanation_summary'))}")
    lines.extend(["", "## 80+ Lead Status", ""])
    if high:
        lines.append("- At least one candidate crosses 80 under the hardened high-tier rule set.")
    else:
        lines.append("- No candidate crosses 80 in this run. The workflow did not force a high public-record concern lead.")
    lines.extend(["", "## Files Created", ""])
    for file_path in files:
        try:
            rel = file_path.relative_to(project_root)
        except ValueError:
            rel = file_path
        lines.append(f"- `{rel}`")
    text = "\n".join(lines).rstrip() + "\n"
    hits = forbidden_hits(text)
    if hits:
        raise ValueError(f"Forbidden indicator summary language: {hits}")
    path.write_text(text, encoding="utf-8")
