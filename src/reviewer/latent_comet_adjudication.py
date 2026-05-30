"""Third-pass Comet/manual-evidence adjudication for latent DHS leads."""

from __future__ import annotations

import csv
import json
import re
from pathlib import Path
from typing import Any

from src.reviewer.latent_case_packets import clean_output, money, safe_filename
from src.reviewer.latent_signal_extractors import clean_text, parse_amount


ROUTES = {
    "benign_explanation_confirmed",
    "public_gap_only",
    "agency_file_needed_not_publicly_confirmable",
    "elevated_public_record_concern",
    "high_public_record_concern",
}
OFFICIAL_TYPES = {"official", "quasi_official"}
COMPANY_ONLY_TYPES = {"company", "other"}
WEAK_CONTEXT_PATTERNS = re.compile(r"\blinkedin|headcount|jobs?|hiring|indeed|glassdoor\b", re.I)


def load_csv(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8-sig") as fh:
        return list(csv.DictReader(fh))


def write_csv(path: Path, rows: list[dict[str, Any]], fieldnames: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            rows.append(json.loads(line))
    return rows


def source_urls(evidence: dict[str, Any]) -> list[str]:
    return [clean_text(src.get("url")) for src in evidence.get("sources") or [] if isinstance(src, dict) and clean_text(src.get("url"))]


def concern_sources(evidence: dict[str, Any]) -> list[dict[str, Any]]:
    return [src for src in evidence.get("sources") or [] if isinstance(src, dict) and clean_text(src.get("supports")).lower() == "concern"]


def benign_sources(evidence: dict[str, Any]) -> list[dict[str, Any]]:
    return [src for src in evidence.get("sources") or [] if isinstance(src, dict) and clean_text(src.get("supports")).lower() == "benign"]


def official_concern_sources(evidence: dict[str, Any]) -> list[dict[str, Any]]:
    return [src for src in concern_sources(evidence) if clean_text(src.get("source_type")).lower() in OFFICIAL_TYPES]


def official_benign_sources(evidence: dict[str, Any]) -> list[dict[str, Any]]:
    return [src for src in benign_sources(evidence) if clean_text(src.get("source_type")).lower() in OFFICIAL_TYPES]


def has_weak_only_sources(sources: list[dict[str, Any]]) -> bool:
    if not sources:
        return False
    return all(WEAK_CONTEXT_PATTERNS.search(" ".join([clean_text(src.get("title")), clean_text(src.get("claim")), clean_text(src.get("url"))])) for src in sources)


def boolish(value: Any) -> bool | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    text = clean_text(value).lower()
    if text in {"true", "yes", "1", "y"}:
        return True
    if text in {"false", "no", "0", "n"}:
        return False
    return None


def validate_evidence_row(evidence: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if not clean_text(evidence.get("candidate_id")):
        errors.append("candidate_id is required")
    sources = evidence.get("sources")
    if not isinstance(sources, list) or not sources:
        errors.append("at least one cited source is required")
        return errors
    if not source_urls(evidence):
        errors.append("at least one source URL is required")
    for idx, src in enumerate(sources, start=1):
        if not isinstance(src, dict):
            errors.append(f"source {idx} must be an object")
            continue
        if not clean_text(src.get("url")):
            errors.append(f"source {idx} missing url")
        if not clean_text(src.get("title")):
            errors.append(f"source {idx} missing title")
        if clean_text(src.get("source_type")).lower() not in {"official", "quasi_official", "company", "news", "database", "other"}:
            errors.append(f"source {idx} has invalid source_type")
        if clean_text(src.get("supports")).lower() not in {"benign", "concern", "neutral"}:
            errors.append(f"source {idx} has invalid supports")
        if clean_text(src.get("confidence")).lower() not in {"high", "medium", "low"}:
            errors.append(f"source {idx} has invalid confidence")
        if not clean_text(src.get("claim")):
            errors.append(f"source {idx} missing claim")

    recommended = clean_text(evidence.get("recommended_route"))
    if recommended and recommended not in ROUTES:
        errors.append("recommended_route is invalid")

    concern = concern_sources(evidence)
    official_concern = official_concern_sources(evidence)
    concern_source_types = {clean_text(src.get("source_type")).lower() for src in concern}
    if recommended in {"elevated_public_record_concern", "high_public_record_concern"}:
        if not official_concern:
            errors.append("concern upgrade requires at least one official/quasi-official concern-supporting source")
        if concern and concern_source_types <= COMPANY_ONLY_TYPES:
            errors.append("concern upgrade cannot rely only on company/other sources")
        if has_weak_only_sources(concern):
            errors.append("LinkedIn/headcount/jobs sources cannot independently upgrade concern")
        if strong_benign_supported(evidence):
            errors.append("elevated/high concern rejected because a strong benign explanation is source-backed")
    if recommended == "high_public_record_concern" and len(official_concern) < 2:
        errors.append("high concern requires at least two official/quasi-official concern-supporting sources")
    return errors


def validation_table(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "candidate_id": clean_text(row.get("candidate_id")),
            "valid": "yes" if not validate_evidence_row(row) else "no",
            "errors": "; ".join(validate_evidence_row(row)),
            "source_count": len(row.get("sources") or []),
            "official_concern_source_count": len(official_concern_sources(row)),
            "official_benign_source_count": len(official_benign_sources(row)),
        }
        for row in rows
    ]


def strong_benign_supported(evidence: dict[str, Any]) -> bool:
    benign = benign_sources(evidence)
    if not benign:
        return False
    capability = clean_text(evidence.get("capability_match")).lower()
    text = " ".join([clean_text(evidence.get("benign_explanation"))] + [clean_text(src.get("claim")) for src in benign]).lower()
    official_or_company_benign = any(clean_text(src.get("source_type")).lower() in {"official", "quasi_official", "company", "database"} for src in benign)
    return official_or_company_benign and (
        capability == "strong"
        or bool(re.search(r"\bincumbent|past performance|specialized|authorized|oem|disaster|emergency|utility|public authority|contract vehicle\b", text))
    )


def independent_concern_factors(evidence: dict[str, Any]) -> list[str]:
    factors: list[str] = []
    if clean_text(evidence.get("capability_match")).lower() == "contradiction":
        factors.append("scope_capability_mismatch")
    if boolish(evidence.get("sam_or_registration_issue")):
        factors.append("sam_or_registration_issue")
    if boolish(evidence.get("state_registration_issue")):
        factors.append("state_registration_issue")
    if boolish(evidence.get("required_license_issue")):
        factors.append("required_license_issue")
    if boolish(evidence.get("procurement_pattern_issue")):
        factors.append("procurement_pattern_issue")
    if boolish(evidence.get("network_or_shared_address_issue")):
        factors.append("network_or_shared_address_issue")
    if boolish(evidence.get("thin_footprint_issue")):
        factors.append("thin_footprint_issue")
    if hard_contradiction(evidence):
        factors.append("hard_official_contradiction")
    for src in concern_sources(evidence):
        claim = clean_text(src.get("claim")).lower()
        if "contradiction" in claim:
            factors.append("source_claim_contradiction")
        elif "registration" in claim or "sam" in claim:
            factors.append("source_claim_registration")
        elif "license" in claim or "certification" in claim:
            factors.append("source_claim_license")
    return sorted(set(factors))


def hard_contradiction(evidence: dict[str, Any]) -> bool:
    if clean_text(evidence.get("capability_match")).lower() == "contradiction" and official_concern_sources(evidence):
        return True
    return any("hard contradiction" in clean_text(src.get("claim")).lower() for src in official_concern_sources(evidence))


def negative_search_completed(evidence: dict[str, Any]) -> bool:
    if boolish(evidence.get("known_public_adverse_case_found")) is False:
        return True
    text = " ".join(clean_text(src.get("claim")).lower() for src in evidence.get("sources") or [] if isinstance(src, dict))
    return "no adverse" in text or "no relevant adverse" in text or "no exclusion" in text


def adjudicate_candidate(base: dict[str, Any], evidence: dict[str, Any] | None) -> dict[str, Any]:
    score = int(float(base.get("second_pass_public_record_concern_score") or base.get("latent_public_record_concern_score") or 0))
    route = "public_gap_only"
    notes: list[str] = []
    validation_errors: list[str] = []
    if not evidence:
        return {
            **base,
            "adjudicated_score": min(score, 59),
            "adjudicated_route": "agency_file_needed_not_publicly_confirmable",
            "adjudication_notes": "No filled third-pass evidence row supplied; no public-source upgrade or downgrade was made.",
            "evidence_valid": "no",
            "validation_errors": "missing filled evidence row",
            "official_concern_source_count": 0,
            "official_benign_source_count": 0,
            "independent_concern_factor_count": 0,
            "crossed_80": "no",
        }

    validation_errors = validate_evidence_row(evidence)
    official_concern_count = len(official_concern_sources(evidence))
    official_benign_count = len(official_benign_sources(evidence))
    concern_factor_count = len(independent_concern_factors(evidence))

    if hard_contradiction(evidence):
        score += 30
        notes.append("hard official contradiction")
    if boolish(evidence.get("sam_or_registration_issue")):
        score += 25
        notes.append("official/quasi-official registration/SAM/status issue")
    if clean_text(evidence.get("capability_match")).lower() == "contradiction":
        score += 25
        notes.append("official/quasi-official scope/capability mismatch")
    if boolish(evidence.get("required_license_issue")):
        score += 25
        notes.append("required license/certification issue")
    if clean_text(evidence.get("capability_match")).lower() == "strong":
        score -= 25
        notes.append("strong public past performance/capability match")
    if strong_benign_supported(evidence):
        score -= 25
        notes.append("clear incumbent/specialized/disaster/utility/public-authority explanation")
    elif benign_sources(evidence):
        score -= 10 if official_benign_count else 5
        notes.append("weak or company-only benign support")
    benign_text = clean_text(evidence.get("benign_explanation")).lower()
    if re.search(r"\bdisaster|emergency|utility|public authority\b", benign_text):
        score -= 25
        notes.append("disaster/emergency/utility/public-authority explanation")
    if negative_search_completed(evidence):
        score -= 10
        notes.append("negative adverse search completed with no result")

    score = max(0, min(100, score))

    concern = concern_sources(evidence)
    missing_or_thin_only = not official_concern_count and (
        boolish(evidence.get("thin_footprint_issue")) or clean_text(evidence.get("capability_match")).lower() in {"unknown", "weak", ""}
    )
    if official_concern_count == 0:
        score = min(score, 59)
        notes.append("no official/quasi-official concern source cap")
    if missing_or_thin_only:
        score = min(score, 59)
        notes.append("missing/thin-footprint-only cap")
    if concern and {clean_text(src.get("source_type")).lower() for src in concern} <= COMPANY_ONLY_TYPES:
        score = min(score, 59)
        notes.append("company/other-only concern-source cap")
    if has_weak_only_sources(concern):
        score = min(score, 59)
        notes.append("LinkedIn/headcount/jobs cannot independently upgrade")

    clean_linkage = boolish(evidence.get("award_linkage_confirmed")) is True
    known_adverse = boolish(evidence.get("known_public_adverse_case_found")) is True
    strong_benign = strong_benign_supported(evidence)
    high_gate = (
        score >= 80
        and clean_linkage
        and not known_adverse
        and concern_factor_count >= 4
        and official_concern_count >= 2
        and not strong_benign
    )
    if score >= 80 and not high_gate:
        score = 79
        notes.append("80+ gate not met")
    if score >= 90 and not hard_contradiction(evidence):
        score = 89
        notes.append("90+ requires hard public contradiction")

    if strong_benign:
        route = "benign_explanation_confirmed"
    elif validation_errors:
        route = "agency_file_needed_not_publicly_confirmable"
    elif score >= 80:
        route = "high_public_record_concern"
    elif score >= 60 and official_concern_count:
        route = "elevated_public_record_concern"
    elif not source_urls(evidence) or (not concern and not benign_sources(evidence)):
        route = "public_gap_only"
    else:
        route = "agency_file_needed_not_publicly_confirmable"

    if clean_text(evidence.get("recommended_route")) in ROUTES and not validation_errors and not strong_benign and route not in {"high_public_record_concern", "elevated_public_record_concern"}:
        route = clean_text(evidence.get("recommended_route"))
        if route in {"high_public_record_concern", "elevated_public_record_concern"} and (not official_concern_count or strong_benign):
            route = "agency_file_needed_not_publicly_confirmable"

    return {
        **base,
        "adjudicated_score": int(score),
        "adjudicated_route": route,
        "adjudication_notes": "; ".join(notes) or "No score-changing third-pass evidence supplied.",
        "evidence_valid": "yes" if not validation_errors else "no",
        "validation_errors": "; ".join(validation_errors),
        "official_concern_source_count": official_concern_count,
        "official_benign_source_count": official_benign_count,
        "independent_concern_factor_count": concern_factor_count,
        "hard_public_contradiction_found": "yes" if hard_contradiction(evidence) else "no",
        "strong_benign_explanation_source_backed": "yes" if strong_benign else "no",
        "crossed_80": "yes" if int(score) >= 80 and route == "high_public_record_concern" else "no",
        "benign_explanation": clean_text(evidence.get("benign_explanation")),
        "unresolved_public_concern": clean_text(evidence.get("unresolved_public_concern")),
    }


def build_source_matrix(adjudicated: list[dict[str, Any]], evidence_by_id: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for base in adjudicated:
        evidence = evidence_by_id.get(clean_text(base.get("candidate_id"))) or {}
        for src in evidence.get("sources") or []:
            if not isinstance(src, dict):
                continue
            rows.append(
                {
                    "candidate_id": base.get("candidate_id"),
                    "entity": base.get("entity"),
                    "piid": base.get("piid"),
                    "url": clean_text(src.get("url")),
                    "title": clean_text(src.get("title")),
                    "source_type": clean_text(src.get("source_type")),
                    "supports": clean_text(src.get("supports")),
                    "confidence": clean_text(src.get("confidence")),
                    "claim": clean_text(src.get("claim")),
                }
            )
    return rows


def build_concern_matrix(adjudicated: list[dict[str, Any]], evidence_by_id: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for base in adjudicated:
        evidence = evidence_by_id.get(clean_text(base.get("candidate_id"))) or {}
        for factor in independent_concern_factors(evidence):
            rows.append(
                {
                    "candidate_id": base.get("candidate_id"),
                    "entity": base.get("entity"),
                    "piid": base.get("piid"),
                    "concern_factor": factor,
                    "official_concern_source_count": base.get("official_concern_source_count"),
                    "adjudicated_route": base.get("adjudicated_route"),
                }
            )
    return rows


def build_benign_matrix(adjudicated: list[dict[str, Any]], evidence_by_id: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for base in adjudicated:
        evidence = evidence_by_id.get(clean_text(base.get("candidate_id"))) or {}
        for src in benign_sources(evidence):
            rows.append(
                {
                    "candidate_id": base.get("candidate_id"),
                    "entity": base.get("entity"),
                    "piid": base.get("piid"),
                    "benign_explanation": clean_text(evidence.get("benign_explanation")),
                    "source_type": clean_text(src.get("source_type")),
                    "source_title": clean_text(src.get("title")),
                    "source_url": clean_text(src.get("url")),
                    "claim": clean_text(src.get("claim")),
                    "strong_benign_explanation_source_backed": base.get("strong_benign_explanation_source_backed"),
                }
            )
    return rows


def render_packet(row: dict[str, Any], evidence: dict[str, Any] | None) -> str:
    sources = evidence.get("sources") if evidence else []
    source_lines = [
        f"- {clean_output(src.get('title'))}: {clean_output(src.get('url'))}; supports={clean_output(src.get('supports'))}; {clean_output(src.get('claim'))}"
        for src in sources or []
        if isinstance(src, dict)
    ] or ["- No filled third-pass source evidence was supplied."]
    lines = [
        f"# Third-Pass Latent Adjudication: {clean_output(row.get('entity'))}",
        "",
        "Public-source procurement-integrity triage only. This packet is not an allegation, adjudication, or legal finding.",
        "",
        "## Candidate identity",
        f"- entity: {clean_output(row.get('entity'))}",
        f"- PIID: {clean_output(row.get('piid'))}",
        f"- DHS component: {clean_output(row.get('dhs_component'))}",
        f"- amount: {money(row.get('amount_at_issue'))}",
        f"- NAICS/PSC: {clean_output(row.get('naics'))} / {clean_output(row.get('psc'))}",
        "",
        "## Adjudication result",
        f"- route: {clean_output(row.get('adjudicated_route'))}",
        f"- score: {clean_output(row.get('adjudicated_score'))}",
        f"- crossed 80: {clean_output(row.get('crossed_80'))}",
        f"- validation: {clean_output(row.get('evidence_valid'))}",
        f"- notes: {clean_output(row.get('adjudication_notes'))}",
        "",
        "## Sources",
        *source_lines,
        "",
        "## Benign explanation",
        f"- {clean_output(row.get('benign_explanation')) or clean_output(row.get('benign_incumbent_reasons'))}",
        "",
        "## Unresolved public concern",
        f"- {clean_output(row.get('unresolved_public_concern'))}",
        "",
        "## Agency files that would decide unresolved points",
        "- source selection/J&A",
        "- market research",
        "- responsibility determination",
        "- contract file and modifications",
        "- invoices, deliverables, COR acceptance, and payment records",
        "- communications",
        "",
    ]
    return "\n".join(lines)


def write_packets(out_dir: Path, adjudicated: list[dict[str, Any]], evidence_by_id: dict[str, dict[str, Any]]) -> list[Path]:
    packet_dir = out_dir / "final_case_packets"
    packet_dir.mkdir(parents=True, exist_ok=True)
    for old in packet_dir.glob("*.md"):
        old.unlink()
    paths: list[Path] = []
    for idx, row in enumerate(adjudicated, start=1):
        path = packet_dir / f"{idx:02d}_{safe_filename(clean_text(row.get('entity')))}.md"
        path.write_text(render_packet(row, evidence_by_id.get(clean_text(row.get("candidate_id")))), encoding="utf-8")
        paths.append(path)
    return paths


def write_summary(path: Path, adjudicated: list[dict[str, Any]]) -> None:
    counts = {route: sum(1 for row in adjudicated if row.get("adjudicated_route") == route) for route in ROUTES}
    crossed = [row for row in adjudicated if row.get("crossed_80") == "yes"]
    top = sorted(adjudicated, key=lambda row: (-int(row.get("adjudicated_score") or 0), clean_text(row.get("entity"))))
    lines = [
        "# Latent Comet/Manual Evidence Adjudication Summary",
        "",
        "This third pass uses only filled, cited public-source evidence. It does not loosen the high-tier gate and does not make allegations or findings.",
        "",
        f"- Number adjudicated: {len(adjudicated)}",
        f"- Benign confirmed: {counts['benign_explanation_confirmed']}",
        f"- Public gap only: {counts['public_gap_only']}",
        f"- Agency-file-needed: {counts['agency_file_needed_not_publicly_confirmable']}",
        f"- Elevated public-record concern: {counts['elevated_public_record_concern']}",
        f"- High public-record concern: {counts['high_public_record_concern']}",
        f"- Any candidate crossing 80+: {'yes' if crossed else 'no'}",
        "",
        "## Top Remaining Candidate",
        "",
    ]
    if top:
        row = top[0]
        lines.append(
            f"- {row.get('entity')} / {row.get('piid')} scored {row.get('adjudicated_score')} and routed to `{row.get('adjudicated_route')}`. "
            f"Threshold explanation: {clean_output(row.get('adjudication_notes'))}; official concern sources={row.get('official_concern_source_count')}; "
            f"independent concern factors={row.get('independent_concern_factor_count')}."
        )
    else:
        lines.append("- No candidates were adjudicated.")
    lines.extend(["", "## Adjudicated Candidates", "", "| score | route | entity | PIID | amount | validation |", "| ---: | --- | --- | --- | ---: | --- |"])
    for row in top:
        lines.append(
            f"| {row.get('adjudicated_score')} | {row.get('adjudicated_route')} | {clean_output(row.get('entity'))} | {clean_output(row.get('piid'))} | {money(row.get('amount_at_issue'))} | {row.get('evidence_valid')} |"
        )
    path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")


def candidate_by_id(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {clean_text(row.get("candidate_id")): row for row in rows}
