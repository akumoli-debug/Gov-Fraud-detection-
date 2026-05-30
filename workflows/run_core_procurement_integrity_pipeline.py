#!/usr/bin/env python3
"""Run the v1 DHS public-source procurement-integrity triage pipeline."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Iterable

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.reviewer.ardent_style_packets import score_candidates as score_ardent_candidates
from src.reviewer.award_history_features import award_history_features, default_raw_files, entity_key, iter_csv_rows
from src.reviewer.entity_representation_diff import build_entity_representation_diff
from src.reviewer.justification_claim_extractor import extract_claims
from src.reviewer.latent_case_packets import money
from src.reviewer.latent_signal_extractors import build_universe, clean_text, parse_amount
from src.reviewer.letter_contract_timeline import build_letter_contract_timeline
from src.reviewer.negative_evidence_ledger import NEGATIVE_LEDGER_FIELDS, build_negative_evidence_ledger
from src.reviewer.near_miss_false_positive_ledger import (
    NEAR_MISS_FIELDS,
    apply_near_miss_cap,
    build_near_miss_rows,
)
from src.reviewer.official_document_contradictions import find_official_document_contradictions
from src.reviewer.procurement_asymmetry import build_procurement_asymmetry_features
from src.reviewer.procurement_document_ingest import ingest_procurement_documents
from src.reviewer.regulated_capability_checks import run_regulated_capability_checks
from src.reviewer.route_normalization import FINAL_ROUTES, normalize_route
from src.reviewer.score_normalization import bounded_score_for_gate, normalize_score
from src.reviewer.signal_quality_audit import SIGNAL_QUALITY_FIELDS, build_signal_quality_audit
from src.reviewer.signature_integrity import check_signature_integrity
from src.reviewer.vendor_freshness import build_vendor_freshness_features, safe_filename, score_freshness_overlay


FINAL_FIELDS = [
    "candidate_id",
    "entity",
    "PIID",
    "amount_at_issue",
    "raw_signal_score",
    "final_score_0_100",
    "final_score",
    "final_route",
    "review_level",
    "gate_status",
    "route_explanation",
    "official_or_quasi_source_count",
    "hard_public_contradiction_count",
    "independent_factor_count",
    "primary_signals",
    "benign_explanation_summary",
    "agency_files_needed",
]

EVIDENCE_FIELDS = [
    "candidate_id",
    "entity",
    "PIID",
    "evidence_type",
    "source",
    "summary",
    "supports_final_route",
]


def project_path(path: Path) -> Path:
    return path if path.is_absolute() else PROJECT_ROOT / path


def csv_rows(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8-sig") as fh:
        return list(csv.DictReader(fh))


def jsonl_rows(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return rows


def write_csv(path: Path, rows: list[dict[str, Any]], fields: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def default_candidate_inputs() -> list[Path]:
    return [
        PROJECT_ROOT / "outputs" / "fraud_indicator_hunt" / "fraud_indicator_candidates_scored.csv",
        PROJECT_ROOT / "outputs" / "amount_reconciliation_checked_candidates.csv",
        PROJECT_ROOT / "outputs" / "master_candidates.csv",
    ]


def default_document_roots(raw_dir: Path) -> list[Path]:
    return [
        raw_dir,
        PROJECT_ROOT / "data" / "public_documents",
        PROJECT_ROOT / "data" / "procurement_documents",
        PROJECT_ROOT / "outputs" / "ardent_inputs",
    ]


def load_candidates(candidate_paths: list[Path], raw_dir: Path, min_amount: float) -> list[dict[str, Any]]:
    paths = [path for path in candidate_paths if path.exists()]
    rows = build_universe(paths, raw_dir, min_amount)
    if not rows:
        rows = build_universe([], raw_dir, min_amount)
    for row in rows:
        if not row.get("entity"):
            row["entity"] = row.get("recipient_or_prime") or row.get("subawardee") or ""
        if "_raw" in row:
            raw = row["_raw"]
            for key in (
                "fraud_indicator_route",
                "fraud_indicator_score",
                "benign_explanation_strength",
                "benign_explanation_summary",
                "negative_search_count",
                "typologies",
                "primary_typology",
                "score_reasons",
                "concern_factors_json",
            ):
                if key in raw and not row.get(key):
                    row[key] = raw.get(key, "")
    return rows


def load_raw_rows(raw_dir: Path, candidates: list[dict[str, Any]], extra_paths: list[Path]) -> list[dict[str, Any]]:
    candidate_entities = {entity_key(row) for row in candidates if entity_key(row)}
    rows: list[dict[str, Any]] = []
    for path in [*default_raw_files(raw_dir), *extra_paths]:
        for row in iter_csv_rows(path):
            if not candidate_entities or entity_key(row) in candidate_entities:
                rows.append(row)
    return rows


def load_evidence_rows(paths: Iterable[Path]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for path in paths:
        if path.suffix.lower() == ".jsonl":
            rows.extend(jsonl_rows(path))
        else:
            rows.extend(csv_rows(path))
    return rows


def group(rows: list[dict[str, Any]], key: str = "candidate_id") -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        grouped[clean_text(row.get(key))].append(row)
    return grouped


def combine_scores(
    candidates: list[dict[str, Any]],
    ardent_rows: list[dict[str, Any]],
    freshness_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    ardent = {row["candidate_id"]: row for row in ardent_rows}
    fresh = {row["candidate_id"]: row for row in freshness_rows}
    combined: list[dict[str, Any]] = []
    for candidate in candidates:
        cid = clean_text(candidate.get("candidate_id"))
        arow = ardent.get(cid, {})
        frow = fresh.get(cid, {})
        ardent_score = int(float(arow.get("ardent_overlay_score") or 0))
        freshness_score = int(float(frow.get("freshness_overlay_score") or 0))
        raw_score = max(ardent_score, freshness_score)
        official = max(
            _int(arow.get("official_or_quasi_contradiction_source_count")),
            _int(frow.get("official_or_quasi_source_count")),
        )
        hard = max(
            _int(arow.get("hard_official_contradiction_count")),
            _int(frow.get("hard_official_contradiction_count")),
        )
        factors = max(
            _int(arow.get("independent_concern_factor_count")),
            _int(frow.get("independent_factor_count")),
        )
        strong_benign = clean_text(arow.get("strong_benign_explanation")).lower() == "yes" or clean_text(candidate.get("benign_explanation_strength")).lower() == "strong"
        route_source = arow.get("ardent_style_route") or frow.get("freshness_route") or candidate.get("fraud_indicator_route")
        route = normalize_route(
            route_source,
            score=bounded_score_for_gate(raw_score),
            official_sources=official,
            hard_contradictions=hard,
            independent_factors=factors,
            strong_benign=strong_benign,
            known_public_case=clean_text(candidate.get("known_public_adverse_case_found")).lower() in {"yes", "true", "1"},
        )
        if route == "high_public_record_concern":
            review = "high"
        elif route == "elevated_public_record_concern":
            review = "elevated"
        elif route == "agency_file_needed_not_publicly_confirmable":
            review = "agency_file_needed"
        else:
            review = "none"
        normalized = normalize_score(
            raw_score,
            route=route,
            official_sources=official,
            hard_contradictions=hard,
            independent_factors=factors,
            strong_benign=strong_benign,
            known_public_case=clean_text(candidate.get("known_public_adverse_case_found")).lower() in {"yes", "true", "1"},
        )
        signals = "; ".join(piece for piece in (arow.get("score_reasons"), frow.get("score_reasons")) if clean_text(piece))
        row_out = {
                "candidate_id": cid,
                "entity": candidate.get("entity", ""),
                "PIID": candidate.get("piid", ""),
                "amount_at_issue": candidate.get("amount_at_issue", ""),
                "raw_signal_score": normalized.raw_signal_score,
                "final_score_0_100": normalized.final_score_0_100,
                "final_score": normalized.final_score_0_100,
                "final_route": route,
                "review_level": review,
                "gate_status": normalized.gate_status,
                "route_explanation": normalized.route_explanation,
                "official_or_quasi_source_count": official,
                "hard_public_contradiction_count": hard,
                "independent_factor_count": factors,
                "primary_signals": signals,
                "benign_explanation_summary": candidate.get("benign_explanation_summary", ""),
                "agency_files_needed": arow.get("agency_files_needed") or "J&A; market research; SAM snapshots; responsibility and subcontracting records",
            }
        combined.append(apply_near_miss_cap(candidate, row_out))
    combined.sort(key=lambda row: (-int(row["final_score_0_100"]), -int(row["raw_signal_score"]), row["final_route"], row["entity"], row["PIID"]))
    return combined


def build_evidence_ledger(
    final_rows: list[dict[str, Any]],
    contradictions: list[dict[str, Any]],
    capability: list[dict[str, Any]],
    entity_diff: list[dict[str, Any]],
    asymmetry: list[dict[str, Any]],
    history: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    final_by_id = {row["candidate_id"]: row for row in final_rows}
    out: list[dict[str, Any]] = []
    for row in final_rows:
        if row.get("primary_signals"):
            out.append(_evidence(row, "scoring_signal", "core overlay", row["primary_signals"], "context"))
    for row in contradictions:
        out.append(_evidence(final_by_id.get(row.get("candidate_id"), row), "official_document_contradiction", row.get("source_1", ""), f"{row.get('contradiction_type')}: {row.get('contrary_public_record')}", "yes"))
    for row in capability:
        if row.get("contradiction_flag") == "yes" or row.get("benign_capability_flag") == "yes":
            out.append(_evidence(final_by_id.get(row.get("candidate_id"), row), "regulated_capability_check", row.get("sources", ""), f"{row.get('service_category')}: found={row.get('markers_found')}; missing={row.get('markers_not_found')}", row.get("contradiction_flag", "no")))
    for row in entity_diff:
        flags = [key for key, value in row.items() if value == "yes"]
        if flags:
            out.append(_evidence(final_by_id.get(row.get("candidate_id"), row), "entity_representation_diff", row.get("sources", ""), "; ".join(flags), "yes"))
    for row in asymmetry:
        if row.get("no_bid_or_limited_competition_flag") == "yes":
            out.append(_evidence(final_by_id.get(row.get("candidate_id"), row), "procurement_asymmetry", "USAspending/FPDS metadata", "no-bid / limited competition / one-offer metadata", "only_with_other_factors"))
    for row in history:
        if row.get("is_first_federal_award") == "yes":
            out.append(_evidence(final_by_id.get(row.get("candidate_id"), row), "vendor_freshness", "USAspending/FPDS award history", "first federal award in loaded public history", "only_with_other_factors"))
    return out


def write_case_packets(
    out_dir: Path,
    final_rows: list[dict[str, Any]],
    claims: list[dict[str, Any]],
    contradictions: list[dict[str, Any]],
    negative: list[dict[str, Any]],
    evidence: list[dict[str, Any]],
    top_n: int,
) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("*.md"):
        old.unlink()
    grouped = {
        "claims": group(claims),
        "contradictions": group(contradictions),
        "negative": group(negative),
        "evidence": group(evidence),
    }
    candidates = [
        row
        for row in final_rows
        if row["final_route"]
        in {"high_public_record_concern", "elevated_public_record_concern", "agency_file_needed_not_publicly_confirmable"}
    ][:top_n]
    written: list[Path] = []
    for idx, row in enumerate(candidates, start=1):
        cid = row["candidate_id"]
        lines = [
            f"# Core Procurement-Integrity Packet: {row.get('entity')}",
            "",
            "Public-source DHS procurement-integrity triage only. This is not an allegation, adjudication, or finding.",
            "",
            "## Award Identity",
            f"- PIID: {row.get('PIID')}",
            f"- amount: {money(parse_amount(row.get('amount_at_issue')))}",
            f"- final route: {row.get('final_route')}",
            f"- bounded score: {row.get('final_score_0_100') or row.get('final_score')}",
            f"- raw signal score: {row.get('raw_signal_score')}",
            f"- gate status: {row.get('gate_status')}",
            "",
            "## Load-Bearing Public Claims",
            *(_items(grouped["claims"].get(cid), "claim_type", "claim_text") or ["- No parsed J&A or justification claim in loaded documents."]),
            "",
            "## Public-Record Contradictions",
            *(_items(grouped["contradictions"].get(cid), "contradiction_type", "contrary_public_record") or ["- None found in loaded public records."]),
            "",
            "## Evidence Ledger",
            *(_items(grouped["evidence"].get(cid), "evidence_type", "summary") or ["- No source-backed contradiction evidence beyond loaded metadata/context."]),
            "",
            "## Negative Evidence Ledger",
            *(_items(grouped["negative"].get(cid), "source_searched", "result") or ["- No meaningful negative-evidence row; missing evidence alone was not used as concern evidence."]),
            "",
            "## Benign Explanations Tested",
            f"- {row.get('benign_explanation_summary') or 'No source-backed benign explanation in loaded core inputs.'}",
            "",
            "## Agency Files Needed",
            *[f"- {piece.strip()}" for piece in clean_text(row.get("agency_files_needed")).split(";") if piece.strip()],
        ]
        path = out_dir / f"{idx:02d}_{safe_filename(row.get('entity', 'candidate'))}.md"
        path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
        written.append(path)
    return written


def write_comet_prompts(path: Path, final_rows: list[dict[str, Any]]) -> None:
    eligible_high = [row for row in final_rows if row["final_route"] in {"high_public_record_concern", "elevated_public_record_concern"}][:10]
    eligible_agency = [
        row
        for row in final_rows
        if row["final_route"] == "agency_file_needed_not_publicly_confirmable"
        and "price" not in clean_text(row.get("primary_signals")).lower()
        and clean_text(row.get("primary_signals"))
    ][:10]
    selected = eligible_high + eligible_agency
    lines = [
        "# Core Verification Comet Prompts",
        "",
        "Use these only after the core queue is generated. Look for official or quasi-official public records that confirm or resolve contradiction-shaped issues. Do not treat generic absence, price-only outliers, or missing websites as concern evidence.",
        "",
    ]
    if not selected:
        lines.append("No high/elevated or contradiction-potential agency-file-needed candidates were eligible for focused Comet verification.")
    for row in selected:
        lines.extend(
            [
                f"## {row.get('entity')} / {row.get('PIID')}",
                "",
                "- Confirm exact award identity, amount, recipient, PIID, and DHS component.",
                "- Find J&A, sole-source, limited-source, RFI, forecast, award notice, and amendment records tied to this award.",
                "- Extract load-bearing claims and test them against USAspending, FFATA, SAM.gov, forecasts, state records, and regulated registries.",
                "- Verify vendor freshness / first federal or first DHS status and no-bid / one-offer / sole-source context.",
                "- Check regulated capability evidence, state/SAM mismatch, pass-through or subcontracting evidence, benign explanations, and negative adverse searches.",
                f"- Loaded signals: {row.get('primary_signals') or 'none'}",
                "",
            ]
        )
    path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")


def write_summary(path: Path, final_rows: list[dict[str, Any]], docs: list[dict[str, Any]], claims: list[dict[str, Any]], contradictions: list[dict[str, Any]], capability: list[dict[str, Any]], entity_diff: list[dict[str, Any]], timeline: list[dict[str, Any]], signature: list[dict[str, Any]], near_misses: list[dict[str, Any]] | None = None) -> None:
    routes = defaultdict(int)
    for row in final_rows:
        routes[row["final_route"]] += 1
    high_or_elevated = [row for row in final_rows if row["final_route"] in {"high_public_record_concern", "elevated_public_record_concern"}]
    lines = [
        "# Core Procurement-Integrity Review Summary",
        "",
        "Public-source DHS procurement-integrity triage only. The v1 pipeline prioritizes contradiction-shaped review candidates, not generic anomalies.",
        "",
        f"- Candidates in final queue: {len(final_rows)}",
        f"- Parsed procurement documents: {len([doc for doc in docs if doc.get('parse_status') == 'parsed_text'])}",
        f"- Candidates with load-bearing claims: {len({row.get('candidate_id') for row in claims})}",
        f"- Candidates with official-document contradictions: {len({row.get('candidate_id') for row in contradictions})}",
        f"- Regulated capability contradictions: {len({row.get('candidate_id') for row in capability if row.get('contradiction_flag') == 'yes'})}",
        f"- Entity representation discrepancies: {len({row.get('candidate_id') for row in entity_diff})}",
        f"- Timeline issues: {len({row.get('candidate_id') for row in timeline if row.get('timeline_issue_flag') == 'yes'})}",
        f"- Signature / approval issues: {len({row.get('candidate_id') for row in signature if row.get('signature_issue_flag') == 'yes'})}",
        f"- Near-miss / false-positive suppressor rows: {len(near_misses or [])}",
        f"- Any high/elevated candidate: {'yes' if high_or_elevated else 'no'}",
        "",
        "## Route Counts",
        "",
    ]
    for route in sorted(FINAL_ROUTES):
        lines.append(f"- {route}: {routes[route]}")
    lines.extend(["", "## Top 10 Final Candidates", ""])
    review_rows = [
        row
        for row in final_rows
        if row["final_route"]
        in {"high_public_record_concern", "elevated_public_record_concern", "agency_file_needed_not_publicly_confirmable"}
    ]
    if not review_rows:
        lines.append("- No high, elevated, or agency-file-needed candidate was found in loaded public records.")
    for row in review_rows[:10]:
        lines.append(f"- {row.get('final_score_0_100') or row.get('final_score')} bounded / {row.get('raw_signal_score')} raw | {row.get('final_route')} | {row.get('entity')} / {row.get('PIID')} | {row.get('primary_signals') or 'no contradiction-shaped public evidence in loaded inputs'}")
    lines.extend(["", "## Top Public-Gap Context Rows", ""])
    for row in [r for r in final_rows if r["final_route"] == "public_gap_only"][:10]:
        lines.append(f"- {row.get('final_score_0_100') or row.get('final_score')} bounded / {row.get('raw_signal_score')} raw | {row.get('entity')} / {row.get('PIID')} | {row.get('route_explanation') or 'metadata/freshness context only'}")
    lines.extend(
        [
            "",
            "## Product Notes",
            "",
            "- Price-only outliers, generic thin footprint, and missing websites are not default promotion signals.",
            "- Known near-miss patterns are capped unless a public document supplies the Ardent-style claim-versus-record contradiction.",
            "- Missing evidence is recorded only when an affirmative public claim makes absence meaningful.",
            "- Agency files are still needed where public records suggest contradiction potential but do not publicly confirm it.",
        ]
    )
    path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")


def write_no_promotion_diagnostic(
    path: Path,
    candidates: list[dict[str, Any]],
    final_rows: list[dict[str, Any]],
    docs: list[dict[str, Any]],
    claims: list[dict[str, Any]],
    contradictions: list[dict[str, Any]],
    capability: list[dict[str, Any]],
    entity_diff: list[dict[str, Any]],
    asymmetry: list[dict[str, Any]],
    history: list[dict[str, Any]],
    ardent_scored: list[dict[str, Any]],
    freshness_scored: list[dict[str, Any]],
    timeline: list[dict[str, Any]],
    signature: list[dict[str, Any]],
) -> None:
    candidate_ids = {clean_text(row.get("candidate_id")) for row in candidates}
    final_by_id = {clean_text(row.get("candidate_id")): row for row in final_rows}
    parsed_doc_ids = _candidate_doc_ids(candidates, [doc for doc in docs if doc.get("parse_status") == "parsed_text"])
    justification_ids = _candidate_doc_ids(
        candidates,
        [
            doc
            for doc in docs
            if doc.get("parse_status") == "parsed_text"
            and doc.get("document_type") in {"justification", "limited_source_justification", "sole_source_notice", "urgency_justification"}
        ],
    )
    claim_ids = _ids(claims)
    contradiction_ids = _ids(contradictions)
    capability_ids = _ids(capability)
    capability_contradiction_ids = _ids([row for row in capability if row.get("contradiction_flag") == "yes"])
    entity_ids = _ids(entity_diff)
    timeline_ids = _ids([row for row in timeline if row.get("timeline_issue_flag") == "yes"])
    signature_ids = _ids([row for row in signature if row.get("signature_issue_flag") == "yes"])
    asymmetry_ids = _ids([row for row in asymmetry if row.get("no_bid_or_limited_competition_flag") == "yes"])
    freshness_ids = _ids(
        [
            row
            for row in history
            if row.get("is_first_federal_award") == "yes"
            or row.get("is_first_DHS_award") == "yes"
            or row.get("no_prior_subaward_records") == "yes"
        ]
    )
    scored_by_id = {clean_text(row.get("candidate_id")): row for row in [*ardent_scored, *freshness_scored]}
    public_gap_ids = {cid for cid, row in final_by_id.items() if row.get("final_route") == "public_gap_only"}

    no_ja = candidate_ids - justification_ids
    no_docs = candidate_ids - parsed_doc_ids
    only_metadata = {
        cid
        for cid in candidate_ids
        if cid not in parsed_doc_ids
        and cid not in claim_ids
        and cid not in contradiction_ids
        and cid not in capability_ids
        and cid not in entity_ids
    }
    freshness_no_contradiction = (freshness_ids | asymmetry_ids) - contradiction_ids
    capped_no_official = {
        cid
        for cid in public_gap_ids
        if _int(final_by_id.get(cid, {}).get("official_or_quasi_source_count")) == 0
        or "no official/quasi-official contradiction" in clean_text(scored_by_id.get(cid, {}).get("caps_applied")).lower()
    }
    capped_missing_only = {
        cid
        for cid in public_gap_ids
        if cid not in contradiction_ids
        and cid not in capability_contradiction_ids
        and cid not in entity_ids
        and cid not in timeline_ids
        and cid not in signature_ids
    }
    capped_benign = {cid for cid, row in final_by_id.items() if row.get("final_route") == "benign_explanation_confirmed"}

    gaps = [
        ("parsed J&A/justification documents", len(no_ja)),
        ("parsed procurement documents", len(no_docs)),
        ("state/SAM/entity evidence", len(candidate_ids - entity_ids)),
        ("regulated registry evidence", len(candidate_ids - capability_ids)),
        ("official/quasi-official contradiction source", len(capped_no_official)),
        ("load-bearing J&A claims", len(candidate_ids - claim_ids)),
        ("official-document contradiction rows", len(candidate_ids - contradiction_ids)),
        ("letter-contract/ratification timeline evidence", len(candidate_ids - timeline_ids)),
        ("signature/approval evidence", len(candidate_ids - signature_ids)),
        ("non-metadata source evidence", len(only_metadata)),
    ]
    gaps.sort(key=lambda item: (-item[1], item[0]))

    lines = [
        "# No-Promotion Diagnostic",
        "",
        "Public-source DHS procurement-integrity triage only. This diagnostic explains why candidates were not promoted; it does not make allegations, adjudications, or findings.",
        "",
        "## Promotion Outcome",
        "",
        f"- Candidates in final queue: {len(final_rows)}",
        f"- High/elevated candidates: {len([row for row in final_rows if row.get('final_route') in {'high_public_record_concern', 'elevated_public_record_concern'}])}",
        f"- Agency-file-needed candidates: {len([row for row in final_rows if row.get('final_route') == 'agency_file_needed_not_publicly_confirmable'])}",
        "",
        "## Blocking Evidence Gaps",
        "",
        f"- Lacked parsed J&A/justification documents: {len(no_ja)}",
        f"- Had no parsed procurement documents: {len(no_docs)}",
        f"- Had only USAspending/FPDS-style metadata in loaded core inputs: {len(only_metadata)}",
        f"- Had no state/SAM/entity evidence: {len(candidate_ids - entity_ids)}",
        f"- Had no regulated registry evidence: {len(candidate_ids - capability_ids)}",
        f"- Had freshness/no-bid context but no contradiction source: {len(freshness_no_contradiction)}",
        "",
        "## Caps Applied",
        "",
        f"- Capped by no official/quasi-official contradiction: {len(capped_no_official)}",
        f"- Capped by missing evidence alone: {len(capped_missing_only)}",
        f"- Capped by strong benign explanation: {len(capped_benign)}",
        "",
        "## Top Missing Evidence Types Needed To Promote Candidates",
        "",
    ]
    for label, count in gaps[:10]:
        lines.append(f"- {label}: {count}")
    lines.extend(
        [
            "",
            "## Interpretation",
            "",
            "- The default gate requires contradiction-shaped, source-backed evidence before promotion.",
            "- Freshness, no-bid, weak footprint, or missing-history context can explain why agency files may be useful, but does not by itself create a public-record concern route.",
            "- The highest-value next ingestion target is local SAM.gov opportunity/J&A/sole-source/forecast material tied to candidate PIIDs.",
        ]
    )
    path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw-dir", type=Path, default=PROJECT_ROOT / "data" / "raw")
    parser.add_argument("--output-dir", type=Path, default=PROJECT_ROOT / "outputs" / "core_review")
    parser.add_argument("--min-amount", type=float, default=1_000_000)
    parser.add_argument("--top-n", type=int, default=50)
    parser.add_argument("--candidates", action="append", type=Path, default=[])
    parser.add_argument("--document-root", action="append", type=Path, default=[])
    parser.add_argument("--raw-csv", action="append", type=Path, default=[])
    parser.add_argument("--evidence-jsonl", action="append", type=Path, default=[])
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    raw_dir = project_path(args.raw_dir)
    output_dir = project_path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    candidate_paths = [project_path(path) for path in (args.candidates or default_candidate_inputs())]
    candidates = load_candidates(candidate_paths, raw_dir, args.min_amount)
    if not candidates:
        raise SystemExit("No DHS over-$1M candidates found in loaded inputs.")

    raw_rows = load_raw_rows(raw_dir, candidates, [project_path(path) for path in args.raw_csv])
    evidence_rows = load_evidence_rows(project_path(path) for path in args.evidence_jsonl)
    doc_roots = [project_path(path) for path in (args.document_root or default_document_roots(raw_dir))]
    docs = ingest_procurement_documents(doc_roots, candidates)
    claims = extract_claims(docs, candidates)
    contradictions = find_official_document_contradictions(claims, candidates, docs, raw_rows)
    capability = run_regulated_capability_checks(candidates, docs, evidence_rows)
    entity_diff = build_entity_representation_diff(candidates, evidence_rows)
    timeline = build_letter_contract_timeline(candidates, docs)
    signature = check_signature_integrity(docs, candidates)
    negative = build_negative_evidence_ledger(claims, candidates, raw_rows)
    history = award_history_features(candidates, raw_rows)
    freshness = build_vendor_freshness_features(candidates, history)
    asymmetry = build_procurement_asymmetry_features(candidates)
    claims_by_id = group(claims)
    contradictions_by_id = group(contradictions)
    ardent_scored = score_ardent_candidates(candidates, claims, contradictions, capability, timeline, signature, entity_diff, negative)
    freshness_scored = score_freshness_overlay(candidates, freshness, history, asymmetry, claims_by_id, contradictions_by_id)
    final_rows = combine_scores(candidates, ardent_scored, freshness_scored)
    near_miss_rows = build_near_miss_rows(candidates, final_rows)
    evidence = build_evidence_ledger(final_rows, contradictions, capability, entity_diff, asymmetry, history)
    signal_audit = build_signal_quality_audit(candidates, ardent_scored + freshness_scored, contradictions, capability, entity_diff, asymmetry, history)

    write_csv(output_dir / "final_triage_queue.csv", final_rows, FINAL_FIELDS)
    write_csv(output_dir / "high_priority_review_candidates.csv", [row for row in final_rows if row["final_route"] in {"high_public_record_concern", "elevated_public_record_concern"}], FINAL_FIELDS)
    write_csv(output_dir / "agency_file_needed_candidates.csv", [row for row in final_rows if row["final_route"] == "agency_file_needed_not_publicly_confirmable"], FINAL_FIELDS)
    write_csv(output_dir / "benign_explanation_confirmed.csv", [row for row in final_rows if row["final_route"] == "benign_explanation_confirmed"], FINAL_FIELDS)
    write_csv(output_dir / "evidence_ledger.csv", evidence, EVIDENCE_FIELDS)
    write_csv(output_dir / "negative_evidence_ledger.csv", negative, NEGATIVE_LEDGER_FIELDS)
    write_csv(output_dir / "near_miss_false_positive_ledger.csv", near_miss_rows, NEAR_MISS_FIELDS)
    write_csv(output_dir / "signal_quality_audit.csv", signal_audit, SIGNAL_QUALITY_FIELDS)
    packets = write_case_packets(output_dir / "case_packets", final_rows, claims, contradictions, negative, evidence, args.top_n)
    write_comet_prompts(output_dir / "comet_core_verification_prompts.md", final_rows)
    write_summary(output_dir / "executive_summary.md", final_rows, docs, claims, contradictions, capability, entity_diff, timeline, signature, near_miss_rows)
    write_no_promotion_diagnostic(output_dir / "no_promotion_diagnostic.md", candidates, final_rows, docs, claims, contradictions, capability, entity_diff, asymmetry, history, ardent_scored, freshness_scored, timeline, signature)

    print(f"Candidates in final queue: {len(final_rows)}")
    for route in sorted(FINAL_ROUTES):
        print(f"{route}: {len([row for row in final_rows if row['final_route'] == route])}")
    print(f"Any high/elevated candidate: {'yes' if any(row['final_route'] in {'high_public_record_concern', 'elevated_public_record_concern'} for row in final_rows) else 'no'}")
    print("Top 10 final candidates:")
    for row in final_rows[:10]:
        print(f"- {row.get('final_score_0_100')} bounded / {row.get('raw_signal_score')} raw | {row.get('final_route')} | {row.get('entity')} / {row.get('PIID')} | {row.get('primary_signals') or 'no contradiction-shaped public evidence in loaded inputs'}")
    print("Files created:")
    for path in [
        output_dir / "final_triage_queue.csv",
        output_dir / "high_priority_review_candidates.csv",
        output_dir / "agency_file_needed_candidates.csv",
        output_dir / "benign_explanation_confirmed.csv",
        output_dir / "evidence_ledger.csv",
        output_dir / "negative_evidence_ledger.csv",
        output_dir / "near_miss_false_positive_ledger.csv",
        output_dir / "signal_quality_audit.csv",
        output_dir / "executive_summary.md",
        output_dir / "no_promotion_diagnostic.md",
        output_dir / "comet_core_verification_prompts.md",
        *packets[:3],
    ]:
        print(f"- {_display_path(path)}")
    return 0


def _evidence(row: dict[str, Any], evidence_type: str, source: Any, summary: Any, supports: str) -> dict[str, Any]:
    return {
        "candidate_id": row.get("candidate_id", ""),
        "entity": row.get("entity", ""),
        "PIID": row.get("PIID") or row.get("piid", ""),
        "evidence_type": evidence_type,
        "source": clean_text(source),
        "summary": clean_text(summary),
        "supports_final_route": supports,
    }


def _items(rows: list[dict[str, Any]] | None, left: str, right: str) -> list[str]:
    return [f"- {row.get(left)}: {row.get(right)}" for row in rows or [] if clean_text(row.get(left)) or clean_text(row.get(right))]


def _int(value: Any) -> int:
    try:
        return int(float(clean_text(value) or 0))
    except ValueError:
        return 0


def _ids(rows: list[dict[str, Any]]) -> set[str]:
    return {clean_text(row.get("candidate_id")) for row in rows if clean_text(row.get("candidate_id"))}


def _candidate_doc_ids(candidates: list[dict[str, Any]], docs: list[dict[str, Any]]) -> set[str]:
    out: set[str] = set()
    for doc in docs:
        doc_piid = clean_text(doc.get("PIID / notice_id / solicitation_id")).upper()
        doc_entity = clean_text(doc.get("entity")).upper()
        doc_text = clean_text(doc.get("_text")).upper()
        for candidate in candidates:
            cid = clean_text(candidate.get("candidate_id"))
            piid = clean_text(candidate.get("piid")).upper()
            entity = clean_text(candidate.get("entity") or candidate.get("recipient_or_prime") or candidate.get("subawardee")).upper()
            if (piid and piid == doc_piid) or (entity and (entity == doc_entity or entity in doc_text)):
                out.add(cid)
    return out


def _display_path(path: Path) -> str:
    try:
        return str(path.relative_to(PROJECT_ROOT))
    except ValueError:
        return str(path)


if __name__ == "__main__":
    raise SystemExit(main())
