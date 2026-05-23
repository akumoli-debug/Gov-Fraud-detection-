#!/usr/bin/env python3
"""Build latent DHS public-evidence procurement-integrity review leads."""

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

from src.reviewer.benign_explanation_tests import test_benign_explanations
from src.reviewer.latent_case_packets import write_case_packets, write_comet_prompts, write_csv
from src.reviewer.latent_case_scoring import score_latent_candidate
from src.reviewer.latent_signal_extractors import (
    UNIVERSE_FIELDS,
    adverse_match,
    build_network_counts,
    build_universe,
    clean_text,
    evidence_for_candidate,
    extract_latent_signals,
    load_comet_evidence,
    load_known_public_adverse_records,
    norm_name,
    parse_bool,
)


SCORED_FIELDS = [
    *UNIVERSE_FIELDS[:-1],
    "entity",
    "latent_public_record_concern_score",
    "latent_public_record_concern_tier",
    "positive_concern_factor_count",
    "official_or_quasi_concern_factor_count",
    "hard_public_contradiction_found",
    "high_tier_requirements_met",
    "known_public_adverse_case_found",
    "negative_search_count",
    "no_public_adverse_case_found_documented",
    "benign_explanation_strength",
    "benign_explanation_summary",
    "recommended_next_step",
    "award_scope_category",
    "score_reasons",
    "concern_factors_json",
]

EXCLUDED_FIELDS = [
    "candidate_id",
    "entity",
    "piid",
    "amount_at_issue",
    "matched_known_public_case_reason",
    "known_public_source_url",
    "known_public_source_type",
]

NEGATIVE_SEARCH_FIELDS = [
    "candidate_id",
    "entity",
    "piid",
    "doj_no_hit",
    "dhs_oig_no_hit",
    "oversight_no_hit",
    "gao_no_hit",
    "courtlistener_no_hit",
    "sam_exclusion_no_hit",
    "basis",
    "negative_search_limitation",
]


def default_input_paths() -> list[Path]:
    return [
        PROJECT_ROOT / "outputs" / "dhs_awards_over_1m.csv",
        PROJECT_ROOT / "outputs" / "adverse_hunt" / "dhs_awards_over_1m.csv",
        PROJECT_ROOT / "outputs" / "master_candidates.csv",
        PROJECT_ROOT / "outputs" / "amount_reconciliation_checked_candidates.csv",
        PROJECT_ROOT / "outputs" / "public_corroboration_worklist.csv",
        PROJECT_ROOT / "outputs" / "deep_near_miss_review" / "deep_review_candidates.csv",
        PROJECT_ROOT / "outputs" / "fluid_review" / "final_candidates.csv",
    ]


def default_comet_paths() -> list[Path]:
    return [
        PROJECT_ROOT / "outputs" / "fluid_review" / "comet_ingested_evidence.jsonl",
        PROJECT_ROOT / "outputs" / "fluid_review" / "comet_evidence_filled.jsonl",
    ]


def adverse_paths() -> list[Path]:
    return [
        PROJECT_ROOT / "outputs" / "adverse_hunt" / "high_confidence_public_cases.csv",
        PROJECT_ROOT / "outputs" / "adverse_hunt" / "adverse_source_hits.jsonl",
        PROJECT_ROOT / "outputs" / "adverse_hunt" / "manual_adverse_evidence_filled.jsonl",
    ]


def project_path(path: Path) -> Path:
    return path if path.is_absolute() else PROJECT_ROOT / path


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--min-amount", type=float, default=1_000_000)
    parser.add_argument("--output-dir", type=Path, default=PROJECT_ROOT / "outputs" / "latent_hunt")
    parser.add_argument("--raw-dir", type=Path, default=PROJECT_ROOT / "data" / "raw")
    parser.add_argument("--top-n", type=int, default=25)
    parser.add_argument("--input-csv", action="append", type=Path, default=[])
    parser.add_argument("--comet-evidence", action="append", type=Path, default=[])
    return parser.parse_args(argv)


def public_adverse_exclusion(candidate: dict[str, Any], known_records: list[dict[str, Any]]) -> dict[str, Any] | None:
    raw = candidate.get("_raw") or {}
    sam_exclusion = clean_text(raw.get("sam_exclusion_match")).lower()
    if sam_exclusion and sam_exclusion not in {"false", "0", "no", "none", "n/a"}:
        return {
            "match_reason": "local SAM/exclusion field tied candidate to exclusion evidence",
            "record": {"source_url": "", "adverse_source_type": "sam_exclusion", "source_type": "sam_exclusion"},
        }
    return adverse_match(candidate, known_records)


def negative_search_row(candidate: dict[str, Any], evidence_records: list[dict[str, Any]]) -> dict[str, Any]:
    text = " ".join(json.dumps(rec, sort_keys=True).lower() for rec in evidence_records)
    def hit(family: str) -> str:
        if family in text and "no_relevant_hits" in text:
            return "yes_comet_no_relevant_hits"
        return "yes_not_found_in_loaded_adverse_outputs"

    return {
        "candidate_id": candidate.get("candidate_id", ""),
        "entity": candidate.get("subawardee") or candidate.get("recipient_or_prime", ""),
        "piid": candidate.get("piid", ""),
        "doj_no_hit": hit("justice") if "justice" in text or "doj" in text else "yes_not_found_in_loaded_adverse_outputs",
        "dhs_oig_no_hit": hit("oig") if "oig" in text else "yes_not_found_in_loaded_adverse_outputs",
        "oversight_no_hit": hit("oversight") if "oversight" in text else "yes_not_found_in_loaded_adverse_outputs",
        "gao_no_hit": hit("gao") if "gao" in text else "yes_not_found_in_loaded_adverse_outputs",
        "courtlistener_no_hit": hit("courtlistener") if "courtlistener" in text else "yes_not_found_in_loaded_adverse_outputs",
        "sam_exclusion_no_hit": hit("exclusion") if "exclusion" in text or "sam" in text else "yes_not_found_in_loaded_adverse_outputs",
        "basis": "no public adverse case found in loaded adverse-source outputs for the candidate entity, PIID, or UEI. Any Comet no-hit rows are public-search no-hit evidence only.",
        "negative_search_limitation": "Negative searches document no public adverse case found; they do not resolve the underlying procurement questions.",
    }


def recommended_next_step(score: int, tier: str, benign_strength: str) -> str:
    if tier == "latent_tier1_high_public_record_concern":
        return "agency_file_review_candidate"
    if tier == "latent_tier2_elevated_public_record_concern":
        return "public_source_followup"
    if benign_strength in {"moderate", "strong"}:
        return "downgrade_if_benign_records_confirmed"
    if score >= 40:
        return "public_source_followup"
    return "downgrade_if_benign_records_confirmed"


def scored_row(candidate: dict[str, Any], signals: dict[str, Any], benign: dict[str, Any], score: dict[str, Any], next_step: str) -> dict[str, Any]:
    entity = candidate.get("subawardee") or candidate.get("recipient_or_prime", "")
    out = {field: candidate.get(field, "") for field in UNIVERSE_FIELDS}
    out.update(
        {
            "entity": entity,
            "latent_public_record_concern_score": score["latent_public_record_concern_score"],
            "latent_public_record_concern_tier": score["latent_public_record_concern_tier"],
            "positive_concern_factor_count": score["positive_concern_factor_count"],
            "official_or_quasi_concern_factor_count": score["official_or_quasi_concern_factor_count"],
            "hard_public_contradiction_found": score["hard_public_contradiction_found"],
            "high_tier_requirements_met": score["high_tier_requirements_met"],
            "known_public_adverse_case_found": score["known_public_adverse_case_found"],
            "negative_search_count": score["negative_search_count"],
            "no_public_adverse_case_found_documented": "yes",
            "benign_explanation_strength": benign.get("benign_explanation_strength", ""),
            "benign_explanation_summary": benign.get("benign_explanation_summary", ""),
            "recommended_next_step": next_step,
            "award_scope_category": signals.get("award_scope_category", ""),
            "score_reasons": score["score_reasons"],
            "concern_factors_json": json.dumps(signals.get("concern_factors") or [], sort_keys=True),
        }
    )
    return out


def case_for_packet(row: dict[str, Any], signals: dict[str, Any], benign: dict[str, Any]) -> dict[str, Any]:
    return {
        "entity": row.get("entity", ""),
        "dhs_component": row.get("dhs_component", ""),
        "piid": row.get("piid", ""),
        "amount_at_issue": row.get("amount_at_issue", ""),
        "candidate_type": row.get("candidate_type", ""),
        "award_description": row.get("award_description", ""),
        "concern_factors": signals.get("concern_factors") or [],
        "benign_test_rows": benign.get("rows") or [],
        "recommended_next_step": row.get("recommended_next_step", ""),
    }


def write_summary(path: Path, universe: list[dict[str, Any]], excluded: list[dict[str, Any]], scored: list[dict[str, Any]], files: list[Path]) -> None:
    tier1 = [r for r in scored if r.get("latent_public_record_concern_tier") == "latent_tier1_high_public_record_concern"]
    tier2 = [r for r in scored if r.get("latent_public_record_concern_tier") == "latent_tier2_elevated_public_record_concern"]
    lines = [
        "# Latent DHS Public-Evidence Case Hunt Summary",
        "",
        "This workflow produces latent public-evidence leads and procurement-integrity review candidates only. It does not make allegations or findings.",
        "",
        f"- DHS over-$1M universe size: {len(universe)}",
        f"- Known public adverse cases excluded: {len(excluded)}",
        f"- Candidates scored: {len(scored)}",
        f"- Latent tier 1 high public-record concern count: {len(tier1)}",
        f"- Latent tier 2 elevated public-record concern count: {len(tier2)}",
        "",
        "## Top 10 Latent Leads",
        "",
    ]
    if not scored:
        lines.append("- No latent leads were scored from available local evidence.")
    for row in scored[:10]:
        lines.append(
            f"- {row.get('latent_public_record_concern_score')} `{row.get('latent_public_record_concern_tier')}`: "
            f"{row.get('entity')} / {row.get('piid')} / {row.get('dhs_component')} / ${float(row.get('amount_at_issue') or 0):,.2f}"
        )
    lines.extend(["", "## 80+ Lead Status", ""])
    if tier1:
        lines.append("- At least one 80+ lead exists because scoring requirements were met: amount over $1M, clean amount linkage, no known public adverse case, at least four independent concern factors, at least two official/quasi-official concern factors, and no strong benign explanation.")
    else:
        lines.append("- No 80+ lead exists in this run. Candidates either lacked enough independent official/quasi-official concern factors, had strong/moderate benign explanations, or were capped by missing/thin-footprint evidence rules.")
    lines.extend(["", "## Files Created", ""])
    for file_path in files:
        lines.append(f"- `{file_path.relative_to(PROJECT_ROOT)}`")
    path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    out = project_path(args.output_dir)
    out.mkdir(parents=True, exist_ok=True)
    packet_dir = out / "latent_case_packets"

    input_paths = [project_path(p) for p in (args.input_csv or default_input_paths())]
    comet_paths = [project_path(p) for p in (args.comet_evidence or default_comet_paths())]
    raw_dir = project_path(args.raw_dir)

    universe = build_universe(input_paths, raw_dir, args.min_amount)
    write_csv(out / "dhs_awards_over_1m_universe.csv", [{k: v for k, v in row.items() if not k.startswith("_")} for row in universe], UNIVERSE_FIELDS)

    known_records = load_known_public_adverse_records(adverse_paths())
    excluded: list[dict[str, Any]] = []
    remaining: list[dict[str, Any]] = []
    for candidate in universe:
        match = public_adverse_exclusion(candidate, known_records)
        if match:
            record = match["record"]
            excluded.append(
                {
                    "candidate_id": candidate.get("candidate_id", ""),
                    "entity": candidate.get("subawardee") or candidate.get("recipient_or_prime", ""),
                    "piid": candidate.get("piid", ""),
                    "amount_at_issue": candidate.get("amount_at_issue", ""),
                    "matched_known_public_case_reason": match["match_reason"],
                    "known_public_source_url": record.get("source_url") or record.get("official_source_url") or "",
                    "known_public_source_type": record.get("adverse_source_type") or record.get("source_type") or "",
                }
            )
        else:
            remaining.append(candidate)
    write_csv(out / "excluded_known_public_cases.csv", excluded, EXCLUDED_FIELDS)

    comet_evidence = load_comet_evidence(comet_paths)
    network_counts = build_network_counts(remaining)
    scored: list[dict[str, Any]] = []
    packet_cases: list[dict[str, Any]] = []
    negative_rows: list[dict[str, Any]] = []
    benign_rows: list[dict[str, Any]] = []
    signal_cache: dict[str, dict[str, Any]] = {}
    benign_cache: dict[str, dict[str, Any]] = {}

    for candidate in remaining:
        evidence_records = evidence_for_candidate(candidate, comet_evidence)
        signals = extract_latent_signals(candidate, evidence_records, network_counts)
        benign = test_benign_explanations(candidate, evidence_records)
        score = score_latent_candidate(candidate, signals, benign)
        tier = score["latent_public_record_concern_tier"]
        next_step = recommended_next_step(score["latent_public_record_concern_score"], tier, benign["benign_explanation_strength"])
        row = scored_row(candidate, signals, benign, score, next_step)
        scored.append(row)
        signal_cache[row["candidate_id"]] = signals
        benign_cache[row["candidate_id"]] = benign
        negative_rows.append(negative_search_row(candidate, evidence_records))
        benign_rows.extend(benign["rows"])

    scored.sort(key=lambda r: (-int(r["latent_public_record_concern_score"]), norm_name(r.get("entity")), r.get("piid", "")))
    for row in scored[: args.top_n]:
        if int(row["latent_public_record_concern_score"]) >= 40:
            packet_cases.append(case_for_packet(row, signal_cache[row["candidate_id"]], benign_cache[row["candidate_id"]]))

    high = [r for r in scored if r["latent_public_record_concern_tier"] == "latent_tier1_high_public_record_concern"]
    elevated = [r for r in scored if r["latent_public_record_concern_tier"] == "latent_tier2_elevated_public_record_concern"]

    write_csv(out / "latent_candidates_scored.csv", scored, SCORED_FIELDS)
    write_csv(out / "high_public_record_concern_leads.csv", high, SCORED_FIELDS)
    write_csv(out / "elevated_public_record_concern_leads.csv", elevated, SCORED_FIELDS)
    write_csv(out / "negative_public_adverse_searches.csv", negative_rows, NEGATIVE_SEARCH_FIELDS)
    write_csv(out / "benign_explanation_tests.csv", benign_rows, ["candidate_id", "entity", "piid", "explanation", "support_found", "unresolved", "evidence"])
    packet_paths = write_case_packets(packet_cases, packet_dir)
    write_comet_prompts(out / "comet_latent_research_prompts.md", [case_for_packet(row, signal_cache[row["candidate_id"]], benign_cache[row["candidate_id"]]) for row in scored[: args.top_n]])

    files = [
        out / "dhs_awards_over_1m_universe.csv",
        out / "excluded_known_public_cases.csv",
        out / "latent_candidates_scored.csv",
        out / "high_public_record_concern_leads.csv",
        out / "elevated_public_record_concern_leads.csv",
        out / "latent_hunt_summary.md",
        out / "comet_latent_research_prompts.md",
        out / "negative_public_adverse_searches.csv",
        out / "benign_explanation_tests.csv",
        *packet_paths,
    ]
    write_summary(out / "latent_hunt_summary.md", universe, excluded, scored, files)

    print(f"DHS over-$1M universe size: {len(universe)}")
    print(f"Known public adverse cases excluded: {len(excluded)}")
    print(f"Candidates scored: {len(scored)}")
    print(f"Latent tier1 high public-record concern count: {len(high)}")
    print(f"Latent tier2 elevated public-record concern count: {len(elevated)}")
    print("Top 10 latent leads:")
    for row in scored[:10]:
        print(
            f"- {row['latent_public_record_concern_score']} {row['latent_public_record_concern_tier']} | "
            f"{row['entity']} | {row.get('piid', '')} | ${float(row.get('amount_at_issue') or 0):,.2f}"
        )
    if high:
        print("80+ lead exists: yes, at least one candidate met the high-tier rule set.")
    else:
        print("80+ lead exists: no, high-tier rule set was not met by remaining latent candidates.")
    print("Files created:")
    for file_path in files:
        print(f"- {file_path.relative_to(PROJECT_ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
