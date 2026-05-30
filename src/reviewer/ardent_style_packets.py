"""Ardent-style scoring overlay and packet writer."""

from __future__ import annotations

import csv
import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from src.reviewer.latent_case_packets import money
from src.reviewer.latent_signal_extractors import clean_text, parse_amount


ARDENT_SCORE_FIELDS = [
    "candidate_id",
    "entity",
    "PIID",
    "amount_at_issue",
    "ardent_overlay_score",
    "ardent_style_route",
    "review_level",
    "independent_concern_factor_count",
    "official_or_quasi_contradiction_source_count",
    "hard_official_contradiction_count",
    "strong_benign_explanation",
    "score_reasons",
    "agency_files_needed",
]


def write_csv(path: Path, rows: list[dict[str, Any]], fields: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def safe_filename(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", clean_text(value))[:90].strip("_") or "case"


def _group(rows: list[dict[str, Any]], key: str = "candidate_id") -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        grouped[clean_text(row.get(key))].append(row)
    return grouped


def _flag_yes(row: dict[str, Any], *keys: str) -> bool:
    return any(clean_text(row.get(key)).lower() == "yes" for key in keys)


def score_candidates(
    candidates: list[dict[str, Any]],
    claims: list[dict[str, Any]],
    contradictions: list[dict[str, Any]],
    capability_rows: list[dict[str, Any]],
    timeline_rows: list[dict[str, Any]],
    signature_rows: list[dict[str, Any]],
    entity_diff_rows: list[dict[str, Any]],
    negative_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    claims_by_id = _group(claims)
    contradictions_by_id = _group(contradictions)
    capability_by_id = _group(capability_rows)
    timeline_by_id = _group(timeline_rows)
    signature_by_id = _group(signature_rows)
    entity_by_id = _group(entity_diff_rows)
    negative_by_id = _group(negative_rows)
    scored: list[dict[str, Any]] = []
    for candidate in candidates:
        cid = clean_text(candidate.get("candidate_id"))
        score = 0
        factors: list[str] = []
        official_sources = 0
        hard = 0

        for row in contradictions_by_id.get(cid, []):
            official_sources += 1
            materiality = clean_text(row.get("materiality")).lower()
            if materiality.startswith("high"):
                score += 35
                hard += 1
                factors.append(f"hard official-document contradiction: {row.get('contradiction_type')}")
            else:
                score += 30
                factors.append(f"J&A load-bearing claim contradicted by public record: {row.get('contradiction_type')}")
            if "only_one_source" in clean_text(row.get("contradiction_type")) or "market_response" in clean_text(row.get("contradiction_type")):
                score += 15
                factors.append("RFI/alternate source acknowledged but only one source solicited")

        for row in capability_by_id.get(cid, []):
            if row.get("contradiction_flag") == "yes":
                score += 30
                official_sources += 1
                factors.append(f"regulated capability marker missing for {row.get('service_category')}")
            elif row.get("benign_capability_flag") == "yes":
                score -= 30
                factors.append(f"strong public capability marker for {row.get('service_category')}")

        for row in entity_by_id.get(cid, []):
            if _flag_yes(row, "SAM_type_vs_state_type_mismatch", "inactive_or_revoked_during_award", "legal_name_or_DBA_mismatch"):
                score += 25
                official_sources += 1
                factors.append("SAM/state/entity representation discrepancy")
            if _flag_yes(row, "CMRA_or_mailbox_address", "residential_principal_office") and any(cap.get("service_category") != "unclassified" for cap in capability_by_id.get(cid, [])):
                score += 15
                factors.append("CMRA/residential address plus specialized regulated service context")

        for row in timeline_by_id.get(cid, []):
            if row.get("timeline_issue_flag") == "yes":
                score += 25
                official_sources += 1
                factors.append("letter-contract definitization or ratification overlap issue")

        for row in signature_by_id.get(cid, []):
            if row.get("signature_issue_flag") == "yes":
                score += 20
                official_sources += 1
                factors.append("signature/approval integrity issue")

        for row in negative_by_id.get(cid, []):
            if clean_text(row.get("can_support_concern")).startswith("yes"):
                score += 20
                official_sources += 1
                factors.append("no prior public prime/subaward history despite J&A prior-performance claim")

        benign_strength = clean_text(candidate.get("benign_explanation_strength")).lower()
        benign_summary = clean_text(candidate.get("benign_explanation_summary")).lower()
        strong_benign = benign_strength == "strong" or "oem" in benign_summary or "incumbent" in benign_summary
        if strong_benign:
            score -= 25
            factors.append("strong benign explanation from prior public-source layer")
        if int(float(candidate.get("negative_search_count") or 0)) > 0:
            score -= 10
            factors.append("negative adverse search completed with no adverse result")

        score = max(0, score)
        independent = len({factor.split(":")[0] for factor in factors if not factor.startswith("strong ") and not factor.startswith("negative adverse")})
        if not claims_by_id.get(cid) and not contradictions_by_id.get(cid) and not capability_by_id.get(cid):
            score = min(score, 49)
        if not official_sources:
            score = min(score, 59)
        if strong_benign:
            score = min(score, 59)

        review_level = "none"
        route = "public_gap_only"
        if score >= 80 and independent >= 4 and official_sources >= 2 and not strong_benign:
            route = "public_record_contradiction"
            review_level = "high"
        elif score >= 60 and official_sources >= 1 and not strong_benign:
            route = "agency_file_needed"
            review_level = "elevated"
        elif strong_benign and score < 60:
            route = "benign_explanation_confirmed"
        elif claims_by_id.get(cid) or capability_by_id.get(cid) or entity_by_id.get(cid) or timeline_by_id.get(cid) or signature_by_id.get(cid):
            route = "agency_file_needed" if score > 0 else "public_gap_only"

        scored.append(
            {
                "candidate_id": cid,
                "entity": candidate.get("entity", ""),
                "PIID": candidate.get("piid", ""),
                "amount_at_issue": candidate.get("amount_at_issue", ""),
                "ardent_overlay_score": score,
                "ardent_style_route": route,
                "review_level": review_level,
                "independent_concern_factor_count": independent,
                "official_or_quasi_contradiction_source_count": official_sources,
                "hard_official_contradiction_count": hard,
                "strong_benign_explanation": "yes" if strong_benign else "no",
                "score_reasons": "; ".join(factors),
                "agency_files_needed": "; ".join(
                    [
                        "J&A and market research file",
                        "source-selection and responsibility records",
                        "SAM snapshots and representations/certifications",
                        "subcontracting and performance records",
                    ]
                ),
            }
        )
    scored.sort(key=lambda row: (-int(row["ardent_overlay_score"]), row["entity"], row["PIID"]))
    return scored


def _section(title: str, rows: list[str]) -> list[str]:
    return ["", f"## {title}", "", *(rows or ["- None in loaded public records."])]


def write_case_packets(
    out_dir: Path,
    scored: list[dict[str, Any]],
    claims: list[dict[str, Any]],
    contradictions: list[dict[str, Any]],
    capabilities: list[dict[str, Any]],
    entity_diffs: list[dict[str, Any]],
    timelines: list[dict[str, Any]],
    signatures: list[dict[str, Any]],
    negatives: list[dict[str, Any]],
    top_n: int,
) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("*.md"):
        old.unlink()
    grouped = {
        "claims": _group(claims),
        "contradictions": _group(contradictions),
        "capabilities": _group(capabilities),
        "entity": _group(entity_diffs),
        "timelines": _group(timelines),
        "signatures": _group(signatures),
        "negatives": _group(negatives),
    }
    written: list[Path] = []
    for idx, row in enumerate(scored[:top_n], start=1):
        cid = row["candidate_id"]
        lines = [
            f"# Ardent-Style Packet: {clean_text(row.get('entity'))}",
            "",
            "Public-source procurement-integrity triage only. This is not an allegation, adjudication, or finding.",
            "",
            "## Award Identity",
            f"- PIID: {row.get('PIID')}",
            f"- amount: {money(parse_amount(row.get('amount_at_issue')))}",
            f"- overlay score: {row.get('ardent_overlay_score')}",
            f"- route: {row.get('ardent_style_route')}",
        ]
        lines += _section("J&A / Load-Bearing Claims", [f"- {r.get('claim_type')}: {r.get('claim_text')}" for r in grouped["claims"].get(cid, [])])
        lines += _section("Public Records Tested", [f"- {r.get('source_searched')}: {r.get('result')}" for r in grouped["negatives"].get(cid, [])])
        lines += _section("Contradictions Found", [f"- {r.get('contradiction_type')}: {r.get('contrary_public_record')}" for r in grouped["contradictions"].get(cid, [])])
        lines += _section("Regulated Capability Checks", [f"- {r.get('service_category')}: found={r.get('markers_found') or 'none'}; not_found={r.get('markers_not_found') or 'none'}" for r in grouped["capabilities"].get(cid, [])])
        lines += _section("Entity Representation Diff", [f"- SAM/state flags: {', '.join(k for k, v in r.items() if v == 'yes')}" for r in grouped["entity"].get(cid, [])])
        lines += _section("Timeline Issues", [f"- {r.get('notes')}" for r in grouped["timelines"].get(cid, [])])
        lines += _section("Signature / Approval Issues", [f"- {r.get('notes')}" for r in grouped["signatures"].get(cid, [])])
        lines += _section("Negative Evidence Ledger", [f"- {r.get('searched_for')}: {r.get('result')} ({r.get('notes')})" for r in grouped["negatives"].get(cid, [])])
        lines += _section("Benign Explanations Tested", [f"- {row.get('strong_benign_explanation')}: {row.get('score_reasons') or 'No source-backed benign explanation in overlay.'}"])
        lines += _section("Agency Files Needed", [f"- {item}" for item in clean_text(row.get("agency_files_needed")).split("; ") if item])
        path = out_dir / f"{idx:02d}_{safe_filename(row.get('entity', 'candidate'))}.md"
        path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
        written.append(path)
    return written


def write_summary(
    path: Path,
    docs: list[dict[str, Any]],
    claims: list[dict[str, Any]],
    contradictions: list[dict[str, Any]],
    capabilities: list[dict[str, Any]],
    entity_diffs: list[dict[str, Any]],
    timelines: list[dict[str, Any]],
    signatures: list[dict[str, Any]],
    scored: list[dict[str, Any]],
) -> None:
    parsed_docs = [doc for doc in docs if doc.get("parse_status") == "parsed_text"]
    claim_candidates = {row.get("candidate_id") for row in claims}
    contradiction_candidates = {row.get("candidate_id") for row in contradictions}
    capability_contradictions = {row.get("candidate_id") for row in capabilities if row.get("contradiction_flag") == "yes"}
    entity_issue_candidates = {
        row.get("candidate_id")
        for row in entity_diffs
        if any(value == "yes" for key, value in row.items() if key not in {"candidate_id", "PIID"})
    }
    timeline_issues = {row.get("candidate_id") for row in timelines if row.get("timeline_issue_flag") == "yes"}
    signature_issues = {row.get("candidate_id") for row in signatures if row.get("signature_issue_flag") == "yes"}
    high = [row for row in scored if row.get("review_level") == "high"]
    elevated = [row for row in scored if row.get("review_level") == "elevated"]
    route_counts = Counter(row.get("ardent_style_route") for row in scored)
    lines = [
        "# Ardent Methodology Expansion Summary",
        "",
        "This expansion is document-contradiction driven and remains public-source procurement-integrity triage only. It does not make allegations, adjudications, or findings.",
        "",
        f"- Candidates scored: {len(scored)}",
        f"- Parsed J&A / justification documents: {len([doc for doc in parsed_docs if doc.get('document_type') in {'justification', 'limited_source_justification', 'sole_source_notice', 'urgency_justification'}])}",
        f"- Candidates with load-bearing claims extracted: {len(claim_candidates)}",
        f"- Candidates with official-document contradictions: {len(contradiction_candidates)}",
        f"- Candidates with regulated capability contradictions: {len(capability_contradictions)}",
        f"- Candidates with SAM-vs-state/entity representation discrepancies: {len(entity_issue_candidates)}",
        f"- Candidates with letter-contract/ratification/timeline issues: {len(timeline_issues)}",
        f"- Candidates with signature/approval issues: {len(signature_issues)}",
        f"- Any candidate crossing 80+: {'yes' if high else 'no'}",
        "",
        "## Route Counts",
        "",
    ]
    for route, count in sorted(route_counts.items()):
        lines.append(f"- {route}: {count}")
    lines.extend(["", "## Top Ardent-Style Candidates", ""])
    for row in scored[:10]:
        why = clean_text(row.get("score_reasons")) or "No source-backed public-record contradiction in loaded documents."
        lines.append(f"- {row.get('ardent_overlay_score')} | {row.get('ardent_style_route')} | {row.get('entity')} / {row.get('PIID')} | {why}")
    lines.extend(["", "## Elevated / High Status", ""])
    if high or elevated:
        for row in high + elevated:
            lines.append(f"- {row.get('review_level')}: {row.get('entity')} / {row.get('PIID')} / score {row.get('ardent_overlay_score')}")
    else:
        lines.append("- No candidate had enough official/quasi-official contradiction support for elevated or high routing under the hardened gate.")
    path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
