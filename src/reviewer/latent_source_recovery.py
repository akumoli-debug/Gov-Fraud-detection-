"""Fourth-pass source recovery for unresolved latent DHS candidates."""

from __future__ import annotations

import csv
import json
import re
from pathlib import Path
from typing import Any

from src.reviewer.latent_case_packets import clean_output, money, safe_filename
from src.reviewer.latent_comet_adjudication import ROUTES, boolish, load_csv, load_jsonl, write_csv
from src.reviewer.latent_signal_extractors import clean_text


SOURCE_GROUPS = [
    "award_linkage_sources",
    "capability_sources",
    "benign_sources",
    "concern_sources",
    "negative_search_sources",
]
VALID_SOURCE_TYPES = {"official", "quasi_official", "company", "news", "database", "other"}
VALID_SUPPORTS = {"benign", "concern", "neutral"}
VALID_CONFIDENCE = {"high", "medium", "low", ""}
OFFICIAL_TYPES = {"official", "quasi_official"}
WEAK_CONTEXT = re.compile(r"\blinkedin|headcount|jobs?|hiring|indeed|glassdoor|employee count\b", re.I)


def select_recovery_candidates(rows: list[dict[str, str]], routes: set[str]) -> list[dict[str, str]]:
    selected = [row for row in rows if clean_text(row.get("adjudicated_route")) in routes]
    selected.sort(key=lambda row: (-int(float(row.get("adjudicated_score") or 0)), int(float(row.get("diversified_rank") or 9999))))
    return selected


def all_sources(row: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for group in SOURCE_GROUPS:
        values = row.get(group) or []
        if isinstance(values, list):
            for item in values:
                if isinstance(item, dict):
                    source = dict(item)
                    source["source_group"] = group
                    out.append(source)
    return out


def source_url_count(row: dict[str, Any]) -> int:
    return sum(1 for src in all_sources(row) if clean_text(src.get("url")))


def official_concern_sources(row: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        src
        for src in all_sources(row)
        if src.get("source_group") == "concern_sources"
        and clean_text(src.get("source_type")).lower() in OFFICIAL_TYPES
        and clean_text(src.get("supports")).lower() == "concern"
    ]


def concern_sources(row: dict[str, Any]) -> list[dict[str, Any]]:
    return [src for src in all_sources(row) if src.get("source_group") == "concern_sources" or clean_text(src.get("supports")).lower() == "concern"]


def benign_sources(row: dict[str, Any]) -> list[dict[str, Any]]:
    return [src for src in all_sources(row) if src.get("source_group") == "benign_sources" or clean_text(src.get("supports")).lower() == "benign"]


def weak_context_only(sources: list[dict[str, Any]]) -> bool:
    if not sources:
        return False
    return all(WEAK_CONTEXT.search(" ".join([clean_text(src.get("title")), clean_text(src.get("claim")), clean_text(src.get("url"))])) for src in sources)


def validate_recovery_row(row: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if not clean_text(row.get("candidate_id")):
        errors.append("candidate_id is required")
    sources = all_sources(row)
    if not sources or source_url_count(row) == 0:
        errors.append("at least one source URL is required")
    for idx, src in enumerate(sources, start=1):
        if not clean_text(src.get("url")):
            errors.append(f"source {idx} missing url")
        if not clean_text(src.get("title")):
            errors.append(f"source {idx} missing title")
        if clean_text(src.get("source_type")).lower() not in VALID_SOURCE_TYPES:
            errors.append(f"source {idx} has invalid source_type")
        if clean_text(src.get("supports")).lower() and clean_text(src.get("supports")).lower() not in VALID_SUPPORTS:
            errors.append(f"source {idx} has invalid supports")
        if clean_text(src.get("confidence")).lower() not in VALID_CONFIDENCE:
            errors.append(f"source {idx} has invalid confidence")
        if not clean_text(src.get("claim")):
            errors.append(f"source {idx} missing claim")
    route = clean_text(row.get("recommended_route"))
    if route and route not in ROUTES:
        errors.append("recommended_route is invalid")
    if route in {"elevated_public_record_concern", "high_public_record_concern"}:
        if not official_concern_sources(row):
            errors.append("concern upgrade requires at least one official/quasi-official concern-supporting source")
        if int(row.get("total_independent_concern_factor_count") or 0) < 3:
            errors.append("elevated concern requires at least 3 independent concern factors")
        if weak_context_only(concern_sources(row)):
            errors.append("LinkedIn/headcount/jobs cannot independently upgrade concern")
        if boolish(row.get("strong_benign_explanation_found")):
            errors.append("concern upgrade rejected because strong benign explanation is source-backed")
    if route == "high_public_record_concern" and len(official_concern_sources(row)) < 2:
        errors.append("high concern requires at least two official/quasi-official concern-supporting sources")
    return errors


def recovery_validation_table(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for row in rows:
        errors = validate_recovery_row(row)
        out.append(
            {
                "candidate_id": clean_text(row.get("candidate_id")),
                "valid": "yes" if not errors else "no",
                "errors": "; ".join(errors),
                "source_count": len(all_sources(row)),
                "url_source_count": source_url_count(row),
                "official_concern_source_count": len(official_concern_sources(row)),
                "independent_concern_factor_count": int(row.get("total_independent_concern_factor_count") or 0),
            }
        )
    return out


def source_backed_strong_benign(row: dict[str, Any]) -> bool:
    if not boolish(row.get("strong_benign_explanation_found")):
        return False
    return bool(benign_sources(row) or [src for src in all_sources(row) if clean_text(src.get("supports")).lower() == "benign"])


def adjudicate_recovery_candidate(base: dict[str, Any], recovery: dict[str, Any] | None) -> dict[str, Any]:
    score = int(float(base.get("adjudicated_score") or 0))
    if not recovery:
        return {
            **base,
            "fourth_pass_score": min(score, 59),
            "fourth_pass_route": "agency_file_needed_not_publicly_confirmable",
            "fourth_pass_valid": "no",
            "fourth_pass_validation_errors": "missing source recovery row",
            "fourth_pass_notes": "No filled source-recovery row supplied.",
            "fourth_pass_crossed_80": "no",
            "source_recovery_url_count": 0,
            "source_recovery_official_concern_source_count": 0,
            "source_recovery_independent_concern_factor_count": 0,
        }

    errors = validate_recovery_row(recovery)
    official_concern_count = max(len(official_concern_sources(recovery)), int(recovery.get("official_concern_factor_count") or 0))
    independent_count = int(recovery.get("total_independent_concern_factor_count") or 0)
    notes: list[str] = []
    route = "agency_file_needed_not_publicly_confirmable"

    if errors:
        score = min(score, 59)
        notes.append("source recovery row did not pass validation")
    elif source_backed_strong_benign(recovery):
        score = min(score, 39)
        route = "benign_explanation_confirmed"
        notes.append("source-backed strong benign explanation found")
    elif official_concern_count and independent_count >= 3 and not boolish(recovery.get("strong_benign_explanation_found")):
        score = max(score, 60)
        route = "elevated_public_record_concern"
        notes.append("official/quasi-official concern source and 3+ independent concern factors supplied")
    elif source_url_count(recovery) and clean_text(recovery.get("capability_match")).lower() in {"weak", "unknown"} and not official_concern_count:
        score = min(score, 59)
        route = "agency_file_needed_not_publicly_confirmable"
        notes.append("mixed or incomplete public evidence without official contradiction")
    elif source_url_count(recovery):
        score = min(score, 59)
        route = clean_text(recovery.get("recommended_route")) if clean_text(recovery.get("recommended_route")) in {"public_gap_only", "agency_file_needed_not_publicly_confirmable"} else "agency_file_needed_not_publicly_confirmable"
        notes.append("source recovery did not supply official contradiction or source-backed strong benign resolution")

    if concern_sources(recovery) and not official_concern_sources(recovery):
        score = min(score, 59)
        if route in {"elevated_public_record_concern", "high_public_record_concern"}:
            route = "agency_file_needed_not_publicly_confirmable"
        notes.append("concern sources are not official/quasi-official")
    if weak_context_only(concern_sources(recovery)):
        score = min(score, 59)
        route = "agency_file_needed_not_publicly_confirmable"
        notes.append("weak context cannot independently upgrade")

    high_gate = (
        score >= 80
        and boolish(recovery.get("award_linkage_confirmed")) is True
        and official_concern_count >= 2
        and independent_count >= 4
        and not boolish(recovery.get("strong_benign_explanation_found"))
    )
    if score >= 80 and not high_gate:
        score = 79
        route = "elevated_public_record_concern"
        notes.append("80+ gate not met")
    if score >= 90 and not boolish(recovery.get("hard_public_contradiction_found")):
        score = 89
        notes.append("90+ requires hard public contradiction")
    if high_gate:
        route = "high_public_record_concern"

    recommended = clean_text(recovery.get("recommended_route"))
    if not errors and recommended in {"benign_explanation_confirmed", "public_gap_only", "agency_file_needed_not_publicly_confirmable"} and route not in {"benign_explanation_confirmed", "high_public_record_concern", "elevated_public_record_concern"}:
        route = recommended

    return {
        **base,
        "fourth_pass_score": int(score),
        "fourth_pass_route": route,
        "fourth_pass_valid": "yes" if not errors else "no",
        "fourth_pass_validation_errors": "; ".join(errors),
        "fourth_pass_notes": "; ".join(notes) or "No route-changing source recovery evidence supplied.",
        "fourth_pass_crossed_80": "yes" if route == "high_public_record_concern" and int(score) >= 80 else "no",
        "source_recovery_url_count": source_url_count(recovery),
        "source_recovery_official_concern_source_count": official_concern_count,
        "source_recovery_independent_concern_factor_count": independent_count,
        "source_recovery_strong_benign_explanation_found": "yes" if source_backed_strong_benign(recovery) else "no",
        "source_recovery_hard_public_contradiction_found": "yes" if boolish(recovery.get("hard_public_contradiction_found")) else "no",
        "source_recovery_analyst_note": clean_text(recovery.get("analyst_note")),
    }


def recovery_by_id(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {clean_text(row.get("candidate_id")): row for row in rows}


def matrix_rows(adjudicated: list[dict[str, Any]], recovery_by_candidate: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for row in adjudicated:
        recovery = recovery_by_candidate.get(clean_text(row.get("candidate_id"))) or {}
        for src in all_sources(recovery):
            out.append(
                {
                    "candidate_id": row.get("candidate_id"),
                    "entity": row.get("entity"),
                    "piid": row.get("piid"),
                    "source_group": src.get("source_group"),
                    "url": clean_text(src.get("url")),
                    "title": clean_text(src.get("title")),
                    "source_type": clean_text(src.get("source_type")),
                    "supports": clean_text(src.get("supports")),
                    "claim": clean_text(src.get("claim")),
                    "confidence": clean_text(src.get("confidence")),
                    "fourth_pass_route": row.get("fourth_pass_route"),
                }
            )
    return out


def render_case_packet(row: dict[str, Any], recovery: dict[str, Any] | None) -> str:
    sources = all_sources(recovery or {})
    source_lines = [
        f"- {clean_output(src.get('source_group'))}: {clean_output(src.get('title'))}; {clean_output(src.get('url'))}; supports={clean_output(src.get('supports'))}; {clean_output(src.get('claim'))}"
        for src in sources
    ] or ["- No valid source-recovery URLs were supplied."]
    lines = [
        f"# Fourth-Pass Source Recovery: {clean_output(row.get('entity'))}",
        "",
        "Public-source procurement-integrity triage only. This is not an allegation, adjudication, or legal finding.",
        "",
        "## Candidate",
        f"- entity: {clean_output(row.get('entity'))}",
        f"- PIID: {clean_output(row.get('piid'))}",
        f"- DHS component: {clean_output(row.get('dhs_component'))}",
        f"- amount: {money(row.get('amount_at_issue'))}",
        f"- NAICS/PSC: {clean_output(row.get('naics'))} / {clean_output(row.get('psc'))}",
        "",
        "## Fourth-pass result",
        f"- route: {clean_output(row.get('fourth_pass_route'))}",
        f"- score: {clean_output(row.get('fourth_pass_score'))}",
        f"- validation: {clean_output(row.get('fourth_pass_valid'))}",
        f"- crossed 80: {clean_output(row.get('fourth_pass_crossed_80'))}",
        f"- notes: {clean_output(row.get('fourth_pass_notes'))}",
        "",
        "## Source recovery evidence",
        *source_lines,
        "",
        "## Agency-file records still needed",
        "- contract file and modifications",
        "- source selection/J&A and market research",
        "- responsibility determination",
        "- pricing and price-reasonableness records",
        "- deliverables, invoices, COR acceptance, and payment records",
        "- communications",
        "",
    ]
    return "\n".join(lines)


def write_case_packets(out_dir: Path, adjudicated: list[dict[str, Any]], recovery_by_candidate: dict[str, dict[str, Any]]) -> list[Path]:
    packet_dir = out_dir / "final_3_case_packets"
    packet_dir.mkdir(parents=True, exist_ok=True)
    for old in packet_dir.glob("*.md"):
        old.unlink()
    paths: list[Path] = []
    for idx, row in enumerate(adjudicated, start=1):
        path = packet_dir / f"{idx:02d}_{safe_filename(clean_text(row.get('entity')))}.md"
        path.write_text(render_case_packet(row, recovery_by_candidate.get(clean_text(row.get("candidate_id")))), encoding="utf-8")
        paths.append(path)
    return paths


def write_summary(path: Path, adjudicated: list[dict[str, Any]]) -> None:
    routes = {route: sum(1 for row in adjudicated if row.get("fourth_pass_route") == route) for route in ROUTES}
    top = sorted(adjudicated, key=lambda row: (-int(row.get("fourth_pass_score") or 0), clean_text(row.get("entity"))))
    lines = [
        "# Fourth-Pass Source Recovery Summary",
        "",
        "This pass attempts source recovery for the three agency-file-needed latent candidates. It does not use missing evidence as concern evidence and does not loosen the high-tier gate.",
        "",
        f"- Number adjudicated: {len(adjudicated)}",
        f"- Benign confirmed: {routes['benign_explanation_confirmed']}",
        f"- Public gap only: {routes['public_gap_only']}",
        f"- Agency-file-needed: {routes['agency_file_needed_not_publicly_confirmable']}",
        f"- Elevated public-record concern: {routes['elevated_public_record_concern']}",
        f"- High public-record concern: {routes['high_public_record_concern']}",
        f"- Any candidate crossing 80+: {'yes' if any(row.get('fourth_pass_crossed_80') == 'yes' for row in adjudicated) else 'no'}",
        "",
        "## Candidates",
        "",
        "| score | route | entity | PIID | amount | validation |",
        "| ---: | --- | --- | --- | ---: | --- |",
    ]
    for row in top:
        lines.append(
            f"| {row.get('fourth_pass_score')} | {row.get('fourth_pass_route')} | {clean_output(row.get('entity'))} | {clean_output(row.get('piid'))} | {money(row.get('amount_at_issue'))} | {row.get('fourth_pass_valid')} |"
        )
    path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
