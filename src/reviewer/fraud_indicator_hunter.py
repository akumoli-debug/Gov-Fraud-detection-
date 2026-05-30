"""Orchestration helpers for the typology-first DHS public-source hunt."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any, Iterable

from src.reviewer.benign_explanation_tests import test_benign_explanations
from src.reviewer.fraud_indicator_scoring import score_indicator_candidate
from src.reviewer.fraud_typology_queues import TYPOLOGIES, build_typology_queues
from src.reviewer.latent_signal_extractors import (
    adverse_match,
    build_universe,
    clean_text,
    evidence_for_candidate,
    load_comet_evidence,
    load_known_public_adverse_records,
    norm_name,
)


SCORED_FIELDS = [
    "candidate_id",
    "entity",
    "candidate_type",
    "primary_typology",
    "typologies",
    "piid",
    "contract_award_unique_key",
    "amount_at_issue",
    "amount_at_issue_source",
    "amount_reconciliation_status",
    "dhs_component",
    "award_description",
    "naics",
    "psc",
    "award_date",
    "extent_competed",
    "solicitation_procedures",
    "set_aside",
    "number_of_offers",
    "subaward_amount",
    "same_award_prime_total",
    "recipient_uei",
    "prime_uei",
    "subawardee",
    "subawardee_uei",
    "fraud_indicator_score",
    "fraud_indicator_route",
    "positive_concern_factor_count",
    "official_or_quasi_concern_factor_count",
    "hard_public_contradiction_found",
    "high_tier_requirements_met",
    "known_public_adverse_case_found",
    "negative_search_count",
    "benign_explanation_strength",
    "benign_explanation_summary",
    "score_reasons",
    "concern_factors_json",
    "source_file",
]

QUEUE_SUMMARY_FIELDS = [
    "typology",
    "candidate_count",
    "high_public_record_concern",
    "elevated_public_record_concern",
    "public_gap_only",
    "benign_explanation_confirmed",
    "top_candidate",
    "top_score",
]


def csv_rows(path: Path) -> Iterable[dict[str, Any]]:
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8-sig") as fh:
        yield from csv.DictReader(fh)


def jsonl_rows(path: Path) -> Iterable[dict[str, Any]]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                continue


def load_generic_evidence(paths: Iterable[Path]) -> dict[str, list[dict[str, Any]]]:
    evidence = load_comet_evidence(paths)
    for path in paths:
        for rec in jsonl_rows(path):
            candidate_id = clean_text(rec.get("candidate_id"))
            if candidate_id:
                evidence[candidate_id].append(rec)
    return evidence


def direct_public_adverse_match(candidate: dict[str, Any], known_records: list[dict[str, Any]]) -> dict[str, Any] | None:
    return adverse_match(candidate, known_records)


def candidate_entity(candidate: dict[str, Any]) -> str:
    return clean_text(candidate.get("subawardee") or candidate.get("recipient_or_prime"))


def scored_row(candidate: dict[str, Any], queue_hit: dict[str, Any], score: dict[str, Any]) -> dict[str, Any]:
    out = {
        "candidate_id": candidate.get("candidate_id", ""),
        "entity": candidate_entity(candidate),
        "candidate_type": candidate.get("candidate_type", ""),
        "primary_typology": queue_hit.get("primary_typology", ""),
        "typologies": ";".join(queue_hit.get("typologies") or []),
        "piid": candidate.get("piid", ""),
        "contract_award_unique_key": candidate.get("contract_award_unique_key", ""),
        "amount_at_issue": candidate.get("amount_at_issue", ""),
        "amount_at_issue_source": candidate.get("amount_at_issue_source", ""),
        "amount_reconciliation_status": candidate.get("amount_reconciliation_status", ""),
        "dhs_component": candidate.get("dhs_component", ""),
        "award_description": candidate.get("award_description", ""),
        "naics": candidate.get("naics", ""),
        "psc": candidate.get("psc", ""),
        "award_date": candidate.get("award_date", ""),
        "extent_competed": candidate.get("extent_competed", ""),
        "solicitation_procedures": candidate.get("solicitation_procedures", ""),
        "set_aside": candidate.get("set_aside", ""),
        "number_of_offers": candidate.get("number_of_offers", ""),
        "subaward_amount": candidate.get("subaward_amount", ""),
        "same_award_prime_total": candidate.get("same_award_prime_total", ""),
        "recipient_uei": candidate.get("recipient_uei", ""),
        "prime_uei": candidate.get("prime_uei", ""),
        "subawardee": candidate.get("subawardee", ""),
        "subawardee_uei": candidate.get("subawardee_uei", ""),
        "source_file": candidate.get("source_file", ""),
        "concern_factors_json": json.dumps(queue_hit.get("concern_factors") or [], sort_keys=True),
    }
    out.update(score)
    return out


def queue_summary(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    summary: list[dict[str, Any]] = []
    for typology in TYPOLOGIES:
        matched = [row for row in rows if typology in str(row.get("typologies", "")).split(";")]
        if not matched:
            summary.append(
                {
                    "typology": typology,
                    "candidate_count": 0,
                    "high_public_record_concern": 0,
                    "elevated_public_record_concern": 0,
                    "public_gap_only": 0,
                    "benign_explanation_confirmed": 0,
                    "top_candidate": "",
                    "top_score": "",
                }
            )
            continue
        top = sorted(matched, key=lambda row: (-int(row.get("fraud_indicator_score") or 0), norm_name(row.get("entity"))))[0]
        summary.append(
            {
                "typology": typology,
                "candidate_count": len(matched),
                "high_public_record_concern": sum(1 for row in matched if row.get("fraud_indicator_route") == "high_public_record_concern"),
                "elevated_public_record_concern": sum(1 for row in matched if row.get("fraud_indicator_route") == "elevated_public_record_concern"),
                "public_gap_only": sum(1 for row in matched if row.get("fraud_indicator_route") == "public_gap_only"),
                "benign_explanation_confirmed": sum(1 for row in matched if row.get("fraud_indicator_route") == "benign_explanation_confirmed"),
                "top_candidate": f"{top.get('entity')} / {top.get('piid')}",
                "top_score": top.get("fraud_indicator_score", ""),
            }
        )
    return summary


def run_hunt(
    input_paths: list[Path],
    raw_dir: Path,
    evidence_paths: list[Path],
    known_public_adverse_paths: list[Path],
    min_amount: float,
) -> dict[str, Any]:
    universe = build_universe(input_paths, raw_dir, min_amount)
    known_records = load_known_public_adverse_records(known_public_adverse_paths)
    evidence = load_generic_evidence(evidence_paths)

    remaining: list[dict[str, Any]] = []
    excluded: list[dict[str, Any]] = []
    for candidate in universe:
        match = direct_public_adverse_match(candidate, known_records)
        if match:
            excluded.append(candidate)
        else:
            remaining.append(candidate)

    evidence_by_candidate: dict[str, list[dict[str, Any]]] = {}
    for candidate in remaining:
        records = evidence_for_candidate(candidate, evidence)
        records.extend(evidence.get(candidate.get("candidate_id", ""), []))
        evidence_by_candidate[candidate.get("candidate_id", "")] = records

    queued = build_typology_queues(remaining, evidence_by_candidate, known_records)
    rows: list[dict[str, Any]] = []
    factor_map: dict[str, list[dict[str, Any]]] = {}
    for candidate in remaining:
        hit = queued.get(candidate.get("candidate_id", ""))
        if not hit:
            continue
        records = evidence_by_candidate.get(candidate.get("candidate_id", ""), [])
        benign = test_benign_explanations(candidate, records)
        score = score_indicator_candidate(candidate, hit, benign, records)
        row = scored_row(candidate, hit, score)
        rows.append(row)
        factor_map[row["candidate_id"]] = hit.get("concern_factors") or []

    rows.sort(
        key=lambda row: (
            str(row.get("primary_typology")),
            -int(row.get("fraud_indicator_score") or 0),
            norm_name(row.get("entity")),
            row.get("piid", ""),
        )
    )
    return {
        "universe": universe,
        "excluded_known_public_adverse": excluded,
        "scored": rows,
        "factor_map": factor_map,
        "queue_summary": queue_summary(rows),
    }
