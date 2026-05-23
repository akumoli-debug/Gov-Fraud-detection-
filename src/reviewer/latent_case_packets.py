"""Packet and prompt rendering for latent DHS public-evidence leads."""

from __future__ import annotations

import csv
import re
from pathlib import Path
from typing import Any

from src.reviewer.safety import redact_restricted, scan


LATENT_FORBIDDEN = {
    "fraud",
    "high probability fraud",
    "finding of wrongdoing",
    "conclusion of wrongdoing",
}


def safe_filename(name: str) -> str:
    base = re.sub(r"[^A-Za-z0-9._-]+", "_", name.strip())[:100].strip("_")
    return base or "latent_case"


def latent_forbidden_hits(text: str) -> list[str]:
    found = scan(text)
    lower = text.lower()
    found.extend(term for term in LATENT_FORBIDDEN if term in lower)
    return sorted(set(found))


def money(value: Any) -> str:
    try:
        return f"${float(value):,.2f}"
    except (TypeError, ValueError):
        return ""


def clean_output(text: Any) -> str:
    return redact_restricted(str(text or "").replace("\u200b", " ").strip())


def render_public_concern_stack(factors: list[dict[str, Any]]) -> list[str]:
    if not factors:
        return ["- No independent public concern factors above scoring thresholds were extracted from loaded public evidence."]
    lines: list[str] = []
    for factor in factors:
        lines.extend(
            [
                f"- source family: {clean_output(factor.get('source_family'))}",
                f"  evidence: {clean_output(factor.get('evidence'))}",
                f"  source/reference: {clean_output(factor.get('source_reference'))}",
                f"  confidence: {clean_output(factor.get('confidence'))}",
                f"  official/quasi-official: {'yes' if factor.get('official_or_quasi') else 'no'}",
            ]
        )
    return lines


def render_benign_tests(rows: list[dict[str, Any]]) -> list[str]:
    out: list[str] = []
    for row in rows:
        out.append(
            f"- {row.get('explanation')}: support found={row.get('support_found')}; unresolved={row.get('unresolved')}; {clean_output(row.get('evidence'))}"
        )
    return out or ["- No benign explanation tests were available."]


def render_latent_case_packet(case: dict[str, Any]) -> str:
    lines = [
        f"# Latent Public-Evidence Lead: {clean_output(case.get('entity'))}",
        "",
        "This packet is a procurement-integrity review candidate only. It is not an allegation, adjudication, or finding.",
        "",
        "## Candidate identity",
        f"- entity: {clean_output(case.get('entity'))}",
        f"- DHS component: {clean_output(case.get('dhs_component'))}",
        f"- PIID: {clean_output(case.get('piid'))}",
        f"- amount: {money(case.get('amount_at_issue'))}",
        f"- candidate type: {clean_output(case.get('candidate_type'))}",
        f"- award description: {clean_output(case.get('award_description'))}",
        "",
        "## Why this is unpublished/latent",
        "- No DOJ/OIG/GAO/Court/SAM adverse public case was found in loaded adverse-source outputs and local public-evidence records.",
        "- Negative public searches document no loaded public adverse case found; they do not resolve the underlying procurement questions.",
        "- This is not an allegation or finding.",
        "",
        "## Public concern stack",
        *render_public_concern_stack(case.get("concern_factors") or []),
        "",
        "## Benign explanations tested",
        *render_benign_tests(case.get("benign_test_rows") or []),
        "",
        "## What agency files would decide",
        "- source selection/J&A",
        "- market research",
        "- responsibility determination",
        "- subcontracting plan",
        "- invoices",
        "- deliverables",
        "- COR acceptance",
        "- payment records",
        "- communications",
        "",
        "## Recommended next step",
        f"- {clean_output(case.get('recommended_next_step'))}",
        "",
    ]
    text = "\n".join(lines)
    hits = latent_forbidden_hits(text)
    if hits:
        raise ValueError(f"Forbidden latent packet language: {hits}")
    return text


def write_case_packets(cases: list[dict[str, Any]], packet_dir: Path) -> list[Path]:
    packet_dir.mkdir(parents=True, exist_ok=True)
    for old in packet_dir.glob("*.md"):
        old.unlink()
    written: list[Path] = []
    for idx, case in enumerate(cases, start=1):
        path = packet_dir / f"{idx:02d}_{safe_filename(str(case.get('entity') or 'case'))}.md"
        path.write_text(render_latent_case_packet(case), encoding="utf-8")
        written.append(path)
    return written


def write_csv(path: Path, rows: list[dict[str, Any]], fieldnames: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def write_comet_prompts(path: Path, cases: list[dict[str, Any]]) -> None:
    lines = [
        "# Comet Latent DHS Public-Evidence Research Prompts",
        "",
        "Use these prompts to verify latent public-evidence leads. Return sourced public evidence only. Do not make allegations or findings.",
        "",
    ]
    for case in cases[:25]:
        entity = clean_output(case.get("entity"))
        piid = clean_output(case.get("piid"))
        lines.extend(
            [
                f"## {entity} / {piid or 'no PIID'}",
                "",
                "Verify and cite source URLs for:",
                "- company capability for the loaded DHS award scope",
                "- operating footprint, offices, facilities, jobs, and LinkedIn/company presence",
                "- state registration and incorporation timing",
                "- SAM/UEI/CAGE registration and exclusion status",
                "- public adverse no-hit searches across DOJ, DHS OIG, Oversight.gov, GAO, CourtListener, and SAM exclusions",
                "- benign explanations such as set-aside, JV, mentor-protege, tribal/ANC/NHO, incumbent/bridge, specialized contractor, parent/subsidiary, or emergency context",
                "- source URLs for every claim",
                "",
                f"Loaded context: DHS component={clean_output(case.get('dhs_component'))}; amount={money(case.get('amount_at_issue'))}; description={clean_output(case.get('award_description'))}.",
                "",
            ]
        )
    text = "\n".join(lines).rstrip() + "\n"
    hits = latent_forbidden_hits(text)
    if hits:
        raise ValueError(f"Forbidden latent prompt language: {hits}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
