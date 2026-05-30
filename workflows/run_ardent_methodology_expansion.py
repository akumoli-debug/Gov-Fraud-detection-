#!/usr/bin/env python3
"""Run the document-contradiction-driven Ardent methodology expansion."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import Any, Iterable

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.reviewer.ardent_style_packets import ARDENT_SCORE_FIELDS, score_candidates, write_case_packets, write_csv, write_summary
from src.reviewer.entity_representation_diff import build_entity_representation_diff, write_entity_diff
from src.reviewer.justification_claim_extractor import extract_claims, write_claims
from src.reviewer.letter_contract_timeline import build_letter_contract_timeline, write_timeline
from src.reviewer.negative_evidence_ledger import build_negative_evidence_ledger, write_negative_ledger
from src.reviewer.official_document_contradictions import find_official_document_contradictions, write_contradictions
from src.reviewer.procurement_document_ingest import ingest_procurement_documents, write_document_inventory
from src.reviewer.regulated_capability_checks import run_regulated_capability_checks, write_capability_checks
from src.reviewer.signature_integrity import check_signature_integrity, write_signature_flags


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
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return rows


def default_document_roots() -> list[Path]:
    return [
        PROJECT_ROOT / "data" / "raw",
        PROJECT_ROOT / "data" / "procurement_documents",
        PROJECT_ROOT / "outputs" / "ardent_inputs",
    ]


def default_raw_paths() -> list[Path]:
    return [
        PROJECT_ROOT / "outputs" / "amount_reconciliation_checked_candidates.csv",
        PROJECT_ROOT / "outputs" / "master_candidates.csv",
        PROJECT_ROOT / "outputs" / "fraud_indicator_hunt" / "fraud_indicator_candidates_scored.csv",
    ]


def default_evidence_paths() -> list[Path]:
    return []


def load_raw_rows(paths: Iterable[Path]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for path in paths:
        rows.extend(csv_rows(path))
    return rows


def load_evidence_rows(paths: Iterable[Path]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for path in paths:
        rows.extend(jsonl_rows(path))
    return rows


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fraud-indicator-candidates", type=Path, default=PROJECT_ROOT / "outputs" / "fraud_indicator_hunt" / "fraud_indicator_candidates_scored.csv")
    parser.add_argument("--contradiction-priority", type=Path, default=PROJECT_ROOT / "outputs" / "contradiction_resolver" / "contradiction_priority_candidates.csv")
    parser.add_argument("--output-dir", type=Path, default=PROJECT_ROOT / "outputs" / "ardent_methodology")
    parser.add_argument("--top-n", type=int, default=50)
    parser.add_argument("--document-root", action="append", type=Path, default=[])
    parser.add_argument("--raw-csv", action="append", type=Path, default=[])
    parser.add_argument("--evidence-jsonl", action="append", type=Path, default=[])
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    candidates = csv_rows(project_path(args.fraud_indicator_candidates))
    if not candidates:
        raise SystemExit(f"No fraud-indicator candidates found at {project_path(args.fraud_indicator_candidates)}")
    output_dir = project_path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    doc_roots = [project_path(path) for path in (args.document_root or default_document_roots())]
    raw_paths = [project_path(path) for path in (args.raw_csv or default_raw_paths())]
    evidence_paths = [project_path(path) for path in (args.evidence_jsonl or default_evidence_paths())]
    raw_rows = load_raw_rows(raw_paths)
    evidence_rows = load_evidence_rows(evidence_paths)

    docs = ingest_procurement_documents(doc_roots, candidates)
    claims = extract_claims(docs, candidates)
    contradictions = find_official_document_contradictions(claims, candidates, docs, raw_rows)
    capability = run_regulated_capability_checks(candidates, docs, evidence_rows)
    timeline = build_letter_contract_timeline(candidates, docs)
    signature = check_signature_integrity(docs, candidates)
    entity_diff = build_entity_representation_diff(candidates, evidence_rows)
    negative = build_negative_evidence_ledger(claims, candidates, raw_rows)
    scored = score_candidates(candidates, claims, contradictions, capability, timeline, signature, entity_diff, negative)

    write_document_inventory(output_dir / "document_inventory.csv", docs)
    write_claims(output_dir / "justification_claims.csv", claims)
    write_contradictions(output_dir / "official_document_contradictions.csv", contradictions)
    write_capability_checks(output_dir / "regulated_capability_checks.csv", capability)
    write_timeline(output_dir / "letter_contract_timeline.csv", timeline)
    write_signature_flags(output_dir / "signature_integrity_flags.csv", signature)
    write_entity_diff(output_dir / "entity_representation_diff.csv", entity_diff)
    write_negative_ledger(output_dir / "negative_evidence_ledger.csv", negative)
    write_csv(output_dir / "ardent_style_candidates_scored.csv", scored, ARDENT_SCORE_FIELDS)
    write_csv(output_dir / "ardent_style_high_concern.csv", [row for row in scored if row.get("review_level") == "high"], ARDENT_SCORE_FIELDS)
    write_csv(output_dir / "ardent_style_elevated_concern.csv", [row for row in scored if row.get("review_level") == "elevated"], ARDENT_SCORE_FIELDS)
    write_csv(output_dir / "ardent_style_agency_file_needed.csv", [row for row in scored if row.get("ardent_style_route") == "agency_file_needed"], ARDENT_SCORE_FIELDS)
    write_csv(output_dir / "ardent_style_benign_confirmed.csv", [row for row in scored if row.get("ardent_style_route") == "benign_explanation_confirmed"], ARDENT_SCORE_FIELDS)
    packet_paths = write_case_packets(output_dir / "case_packets", scored, claims, contradictions, capability, entity_diff, timeline, signature, negative, args.top_n)
    write_summary(output_dir / "ardent_methodology_summary.md", docs, claims, contradictions, capability, entity_diff, timeline, signature, scored)

    high = [row for row in scored if row.get("review_level") == "high"]
    print(f"Candidates scored: {len(scored)}")
    print(f"Parsed J&A / justification documents: {len([doc for doc in docs if doc.get('parse_status') == 'parsed_text' and doc.get('document_type') in {'justification', 'limited_source_justification', 'sole_source_notice', 'urgency_justification'}])}")
    print(f"Candidates with load-bearing claims extracted: {len({row.get('candidate_id') for row in claims})}")
    print(f"Candidates with official-document contradictions: {len({row.get('candidate_id') for row in contradictions})}")
    print(f"Candidates with regulated capability contradictions: {len({row.get('candidate_id') for row in capability if row.get('contradiction_flag') == 'yes'})}")
    print(f"Candidates with SAM-vs-state/entity representation discrepancies: {len({row.get('candidate_id') for row in entity_diff if any(value == 'yes' for value in row.values())})}")
    print(f"Candidates with letter-contract/ratification/timeline issues: {len({row.get('candidate_id') for row in timeline if row.get('timeline_issue_flag') == 'yes'})}")
    print(f"Candidates with signature/approval issues: {len({row.get('candidate_id') for row in signature if row.get('signature_issue_flag') == 'yes'})}")
    print(f"Any candidate crossing 80+: {'yes' if high else 'no'}")
    print("Top Ardent-style candidates:")
    for row in scored[:10]:
        print(f"- {row.get('ardent_overlay_score')} | {row.get('ardent_style_route')} | {row.get('entity')} | {row.get('PIID')} | {row.get('score_reasons') or 'no source-backed public-record contradiction in loaded documents'}")
    print("Files created:")
    for path in [
        output_dir / "document_inventory.csv",
        output_dir / "justification_claims.csv",
        output_dir / "official_document_contradictions.csv",
        output_dir / "regulated_capability_checks.csv",
        output_dir / "letter_contract_timeline.csv",
        output_dir / "signature_integrity_flags.csv",
        output_dir / "entity_representation_diff.csv",
        output_dir / "negative_evidence_ledger.csv",
        output_dir / "ardent_style_candidates_scored.csv",
        output_dir / "ardent_style_high_concern.csv",
        output_dir / "ardent_style_elevated_concern.csv",
        output_dir / "ardent_style_agency_file_needed.csv",
        output_dir / "ardent_style_benign_confirmed.csv",
        output_dir / "ardent_methodology_summary.md",
        *packet_paths,
    ]:
        try:
            print(f"- {path.relative_to(PROJECT_ROOT)}")
        except ValueError:
            print(f"- {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
