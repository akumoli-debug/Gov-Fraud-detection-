#!/usr/bin/env python3
"""Hunt for DHS public-corroborated procurement-integrity cases.

This workflow prioritizes official adverse public evidence, then links that
evidence back to DHS awards over the configured amount threshold. It does not
turn anomaly-only signals into high-confidence cases.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import zipfile
from pathlib import Path
from typing import Any, Iterable

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.reviewer.adverse_case_packets import write_case_packets, write_cases_markdown, write_csv, write_linkage_review_packets
from src.reviewer.adverse_entity_resolution import build_award_indexes, clean_text, normalize_id, resolve_adverse_hit
from src.reviewer.adverse_sources import (
    ADVERSE_QUERY_TERMS,
    load_comet_adverse_evidence,
    load_manual_adverse_evidence,
    load_seed_url_file,
    query_pack_records,
    write_manual_template,
)
from src.reviewer.high_confidence_case_scoring import score_public_record_case


DHS_COMPONENT_TERMS = {
    "department of homeland security",
    "u.s. customs and border protection",
    "customs and border protection",
    "federal emergency management agency",
    "u.s. citizenship and immigration services",
    "immigration and customs enforcement",
    "u.s. immigration and customs enforcement",
    "transportation security administration",
    "u.s. coast guard",
    "cybersecurity and infrastructure security agency",
    "u.s. secret service",
    "office of procurement operations",
}

AWARD_FIELDS = [
    "piid",
    "contract_award_unique_key",
    "recipient_name",
    "recipient_uei",
    "recipient_cage",
    "dhs_component",
    "amount",
    "award_date",
    "naics",
    "psc",
    "extent_competed",
    "solicitation_procedures",
    "set_aside",
    "award_description",
]

MATCH_FIELDS = [
    "entity_name",
    "piid",
    "contract_award_unique_key",
    "recipient_uei",
    "dhs_component",
    "amount",
    "source_name",
    "source_url",
    "source_date",
    "adverse_source_type",
    "adverse_summary",
    "official_status",
    "fetch_status",
    "match_type",
    "award_linkage_confidence",
    "manual_review_required",
    "match_basis",
    "public_record_concern_score",
    "public_record_concern_tier",
    "recommended_next_step",
    "score_reasons",
]


def _first(row: dict[str, Any], *keys: str) -> str:
    for key in keys:
        value = row.get(key)
        if clean_text(value):
            return clean_text(value)
    return ""


def _amount(row: dict[str, Any]) -> float:
    for key in (
        "corrected_amount",
        "amount_at_issue",
        "best_award_amount",
        "best_available_value",
        "current_total_value_of_award",
        "potential_total_value_of_award",
        "base_and_all_options_value",
        "base_and_exercised_options_value",
        "total_dollars_obligated",
        "total_federal_action_obligation",
    ):
        raw = clean_text(row.get(key)).replace(",", "").replace("$", "")
        if not raw:
            continue
        try:
            value = float(raw)
        except ValueError:
            continue
        if value:
            return abs(value)
    return 0.0


def _piid_from_key(key: str) -> str:
    parts = clean_text(key).split("_")
    if len(parts) >= 3 and parts[0] == "CONT" and parts[1] == "AWD":
        return parts[2]
    return ""


def _is_dhs(row: dict[str, Any]) -> bool:
    if clean_text(row.get("dhs_contract")).lower() in {"true", "1", "yes"}:
        return True
    if _first(row, "awarding_agency_code_first_non_empty", "awarding_agency_code") == "070":
        return True
    haystack = " ".join(
        _first(row, key)
        for key in (
            "awarding_agency_name_first_non_empty",
            "awarding_agency_name",
            "prime_award_awarding_agency_name",
            "funding_agency_name",
            "awarding_sub_agency_name_first_non_empty",
            "awarding_sub_agency_name",
            "prime_award_awarding_sub_agency_name",
            "dhs_component",
        )
    ).lower()
    return any(term in haystack for term in DHS_COMPONENT_TERMS)


def normalize_award(row: dict[str, Any]) -> dict[str, Any]:
    key = _first(row, "contract_award_unique_key", "prime_award_unique_key", "matched_prime_award_unique_key")
    piid = _first(row, "piid", "prime_award_piid", "matched_prime_piid", "amount_at_issue_piid")
    if not piid:
        piid = _piid_from_key(key)
    return {
        "piid": piid,
        "contract_award_unique_key": key,
        "recipient_name": _first(row, "recipient_name_first_non_empty", "recipient_name", "prime_awardee_name", "prime_name", "entity_name"),
        "recipient_uei": _first(row, "recipient_uei_first_non_empty", "recipient_uei", "prime_awardee_uei", "prime_uei", "entity_uei"),
        "recipient_cage": _first(row, "recipient_cage", "cage_code", "cage"),
        "dhs_component": _first(row, "awarding_sub_agency_name_first_non_empty", "awarding_sub_agency_name", "prime_award_awarding_sub_agency_name", "dhs_component", "awarding_sub_agency"),
        "amount": _amount(row),
        "award_date": _first(row, "first_action_date", "prime_first_action_date", "subaward_action_date", "award_date"),
        "naics": _first(row, "naics_code_first_non_empty", "naics_code"),
        "psc": _first(row, "product_or_service_code_first_non_empty", "product_or_service_code"),
        "extent_competed": _first(row, "extent_competed_first_non_empty", "extent_competed"),
        "solicitation_procedures": _first(row, "solicitation_procedures_first_non_empty", "solicitation_procedures"),
        "set_aside": _first(row, "type_of_set_aside_first_non_empty", "type_of_set_aside"),
        "award_description": _first(row, "prime_award_base_transaction_description", "award_description", "subaward_description"),
    }


def _csv_rows(path: Path) -> Iterable[dict[str, Any]]:
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8-sig") as fh:
        yield from csv.DictReader(fh)


def _raw_zip_rows(raw_dir: Path) -> Iterable[dict[str, Any]]:
    if not raw_dir.exists():
        return []
    for zip_path in sorted(raw_dir.glob("*.zip")):
        with zipfile.ZipFile(zip_path) as zf:
            for name in zf.namelist():
                if "PrimeTransactions" not in name or not name.endswith(".csv"):
                    continue
                with zf.open(name) as raw:
                    text = (line.decode("utf-8-sig", errors="replace") for line in raw)
                    yield from csv.DictReader(text)


def build_dhs_award_universe(input_paths: list[Path], raw_dir: Path, min_amount: float) -> list[dict[str, Any]]:
    awards_by_key: dict[str, dict[str, Any]] = {}
    for path in input_paths:
        for row in _csv_rows(path):
            if not _is_dhs(row):
                continue
            award = normalize_award(row)
            if award["amount"] < min_amount:
                continue
            key = award["contract_award_unique_key"] or award["piid"] or f"{award['recipient_name']}:{award['amount']}"
            current = awards_by_key.get(key)
            if not current or float(award["amount"]) > float(current.get("amount") or 0):
                awards_by_key[key] = award
    if not awards_by_key:
        for row in _raw_zip_rows(raw_dir):
            if not _is_dhs(row):
                continue
            award = normalize_award(row)
            if award["amount"] >= min_amount:
                key = award["contract_award_unique_key"] or award["piid"] or f"{award['recipient_name']}:{award['amount']}"
                awards_by_key[key] = award
    return sorted(awards_by_key.values(), key=lambda r: (-float(r.get("amount") or 0), r.get("recipient_name", "")))


def load_benign_counts(comet_paths: Iterable[Path]) -> dict[tuple[str, str], int]:
    counts: dict[tuple[str, str], int] = {}
    for path in comet_paths:
        if not path.exists():
            continue
        with path.open(encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    continue
                name = clean_text(record.get("prime_name"))
                piid = normalize_id(record.get("piid"))
                count = 0
                for item in record.get("evidence_items") or []:
                    if isinstance(item, dict) and item.get("supports_benign_explanation"):
                        count += 1
                if count:
                    counts[(name.lower(), piid)] = max(counts.get((name.lower(), piid), 0), count)
    return counts


def benign_count_for(case_hit: dict[str, Any], award: dict[str, Any], benign_counts: dict[tuple[str, str], int]) -> int:
    keys = [
        (clean_text(case_hit.get("entity_name")).lower(), normalize_id(case_hit.get("piid"))),
        (clean_text(case_hit.get("entity_name")).lower(), normalize_id(award.get("piid"))),
        (clean_text(award.get("recipient_name")).lower(), normalize_id(award.get("piid"))),
    ]
    return max((benign_counts.get(k, 0) for k in keys), default=0)


def build_case(hit: dict[str, Any], resolved: dict[str, Any], benign_counts: dict[tuple[str, str], int]) -> dict[str, Any]:
    award = resolved["award"]
    benign_count = benign_count_for(hit, award, benign_counts)
    scored = score_public_record_case(hit, resolved, benign_evidence_count=benign_count)
    recommended = (
        "agency-file review candidate"
        if scored["public_record_concern_score"] >= 80
        else "confirm linkage and review agency file"
        if scored["public_record_concern_score"] >= 60
        else "public-record gap follow-up"
    )
    return {
        **award,
        "entity_name": hit.get("entity_name") or award.get("recipient_name"),
        "source_name": hit.get("source_name", ""),
        "source_url": hit.get("source_url", ""),
        "source_date": hit.get("source_date", ""),
        "adverse_source_type": hit.get("adverse_source_type", ""),
        "adverse_summary": hit.get("summary", ""),
        "official_status": hit.get("official_status", ""),
        "fetch_status": hit.get("fetch_status", ""),
        "match_type": resolved.get("match_type", ""),
        "award_linkage_confidence": resolved.get("linkage_confidence", ""),
        "manual_review_required": resolved.get("manual_review_required", ""),
        "match_basis": resolved.get("match_basis", ""),
        "benign_explanations_tested": f"{benign_count} benign public-source signals considered" if benign_count else "None documented in local evidence",
        "missing_agency_file_records": "Contract file, responsibility determination, and source-selection/justification records as applicable",
        "recommended_next_step": recommended,
        **scored,
    }


def build_linkage_review_case(hit: dict[str, Any], resolved: dict[str, Any] | None = None) -> dict[str, Any]:
    award = (resolved or {}).get("award") or {}
    match_type = (resolved or {}).get("match_type", "not_matched_to_local_award")
    basis = (resolved or {}).get("match_basis", "No local DHS award over threshold matched by PIID, UEI/CAGE, exact name, alias, component, or description hints.")
    return {
        **award,
        "piid": award.get("piid", hit.get("piid", "")),
        "contract_award_unique_key": award.get("contract_award_unique_key", ""),
        "recipient_uei": award.get("recipient_uei", ""),
        "dhs_component": award.get("dhs_component", hit.get("dhs_component", "")),
        "amount": award.get("amount", ""),
        "award_date": award.get("award_date", ""),
        "naics": award.get("naics", ""),
        "psc": award.get("psc", ""),
        "extent_competed": award.get("extent_competed", ""),
        "solicitation_procedures": award.get("solicitation_procedures", ""),
        "set_aside": award.get("set_aside", ""),
        "award_description": award.get("award_description", hit.get("contract_name", "")),
        "entity_name": hit.get("entity_name") or award.get("recipient_name") or "Unknown entity",
        "source_name": hit.get("source_name", ""),
        "source_url": hit.get("source_url", ""),
        "source_date": hit.get("source_date", ""),
        "adverse_source_type": hit.get("adverse_source_type", ""),
        "adverse_summary": hit.get("summary", ""),
        "official_status": hit.get("official_status", ""),
        "fetch_status": hit.get("fetch_status", ""),
        "match_type": match_type,
        "award_linkage_confidence": (resolved or {}).get("linkage_confidence", 0),
        "manual_review_required": True,
        "match_basis": basis,
        "benign_explanations_tested": "Not completed; linkage review needed first",
        "missing_agency_file_records": "PIID/task-order lookup, contract file, and source-selection/justification records as applicable",
        "recommended_next_step": "linkage review needed",
        "public_record_concern_score": 0 if not resolved else 55,
        "public_record_concern_tier": "unresolved_needs_agency_file" if not resolved else "tier3_public_gap_only",
        "score_reasons": "official adverse public record requires award linkage confirmation",
    }


def write_jsonl(path: Path, rows: Iterable[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, sort_keys=True) + "\n")


def dedupe_hits(hits: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[tuple[str, str, str, str]] = set()
    out: list[dict[str, Any]] = []
    for hit in hits:
        if clean_text(hit.get("source_url")):
            key = (
                clean_text(hit.get("entity_name")).lower(),
                clean_text(hit.get("source_url")).lower(),
                clean_text(hit.get("adverse_source_type")).lower(),
                "",
            )
        else:
            key = (
                clean_text(hit.get("entity_name")).lower(),
                normalize_id(hit.get("piid")),
                clean_text(hit.get("adverse_source_type")).lower(),
                clean_text(hit.get("summary"))[:160].lower(),
            )
        if key in seen:
            continue
        seen.add(key)
        out.append(hit)
    return out


def write_comet_prompts(path: Path) -> None:
    lines = [
        "# Comet Adverse Evidence Hunt Prompts",
        "",
        "Use these prompts to fill `manual_adverse_evidence_template.jsonl`. Return one JSON object per official adverse public record. Do not infer adverse conclusions from anomaly-only signals.",
        "",
        "## Query Pack",
        "",
    ]
    for query in ADVERSE_QUERY_TERMS:
        lines.append(f"- {query}")
    lines.extend(
        [
            "",
            "## Required JSON Fields",
            "",
            "- entity_name",
            "- aliases",
            "- owners_or_executives",
            "- uei",
            "- cage",
            "- address",
            "- piid",
            "- dhs_component",
            "- source_name",
            "- source_type",
            "- source_quality",
            "- source_url",
            "- source_date",
            "- official_status",
            "- adverse_source_type",
            "- summary",
            "- is_adverse",
            "- official_public_contradiction",
        ]
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")


def default_input_paths() -> list[Path]:
    return [
        PROJECT_ROOT / "outputs" / "prime_awards_scored.csv",
        PROJECT_ROOT / "outputs" / "master_candidates.csv",
        PROJECT_ROOT / "outputs" / "amount_reconciliation_checked_candidates.csv",
        PROJECT_ROOT / "outputs" / "fluid_review" / "final_candidates.csv",
    ]


def default_comet_paths() -> list[Path]:
    return [
        PROJECT_ROOT / "outputs" / "fluid_review" / "comet_evidence_filled.jsonl",
        PROJECT_ROOT / "outputs" / "fluid_review" / "comet_evidence_validated.jsonl",
        PROJECT_ROOT / "outputs" / "fluid_review" / "comet_ingested_evidence.jsonl",
    ]


def project_path(path: Path | None) -> Path | None:
    if path is None:
        return None
    return path if path.is_absolute() else PROJECT_ROOT / path


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--min-amount", type=float, default=1_000_000)
    p.add_argument("--output-dir", type=Path, default=PROJECT_ROOT / "outputs" / "adverse_hunt")
    p.add_argument("--raw-dir", type=Path, default=PROJECT_ROOT / "data" / "raw")
    p.add_argument("--manual-adverse-evidence", type=Path, default=None)
    p.add_argument("--seed-url-file", type=Path, default=None)
    p.add_argument("--fetch-official-urls", action="store_true")
    p.add_argument("--emit-linkage-review-packets", action="store_true")
    p.add_argument("--input-csv", action="append", type=Path, default=[])
    p.add_argument("--comet-evidence", action="append", type=Path, default=[])
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    out = project_path(args.output_dir) or (PROJECT_ROOT / "outputs" / "adverse_hunt")
    out.mkdir(parents=True, exist_ok=True)

    input_paths = [project_path(p) or p for p in (args.input_csv or default_input_paths())]
    comet_paths = [project_path(p) or p for p in (args.comet_evidence or default_comet_paths())]
    raw_dir = project_path(args.raw_dir) or (PROJECT_ROOT / "data" / "raw")
    manual_path = project_path(args.manual_adverse_evidence)
    seed_url_path = project_path(args.seed_url_file)

    awards = build_dhs_award_universe(input_paths, raw_dir, args.min_amount)
    write_csv(out / "dhs_awards_over_1m.csv", awards, AWARD_FIELDS)

    seed_hits = load_seed_url_file(seed_url_path, fetch=args.fetch_official_urls)
    manual_hits = load_manual_adverse_evidence(manual_path)
    comet_hits = load_comet_adverse_evidence(comet_paths)
    hits = dedupe_hits(manual_hits + seed_hits + comet_hits)
    write_jsonl(out / "adverse_source_hits.jsonl", hits)

    write_jsonl(out / "official_source_query_urls.jsonl", query_pack_records())
    write_comet_prompts(out / "comet_adverse_hunt_prompts.md")
    write_manual_template(out / "manual_adverse_evidence_template.jsonl")

    indexes = build_award_indexes(awards)
    benign_counts = load_benign_counts(comet_paths)
    cases: list[dict[str, Any]] = []
    linkage_review_cases: list[dict[str, Any]] = []
    unmatched_hits: list[dict[str, Any]] = []
    for hit in hits:
        resolved = resolve_adverse_hit(hit, indexes)
        if not resolved:
            unmatched_hits.append(hit)
            if args.emit_linkage_review_packets:
                linkage_review_cases.append(build_linkage_review_case(hit))
            continue
        case = build_case(hit, resolved, benign_counts)
        cases.append(case)
        if args.emit_linkage_review_packets and (
            case.get("manual_review_required")
            or int(case.get("public_record_concern_score") or 0) < 80
            or not clean_text(case.get("piid"))
            or not clean_text(case.get("contract_award_unique_key"))
        ):
            linkage_review_cases.append(build_linkage_review_case(hit, resolved))

    cases = sorted(cases, key=lambda r: (-int(r.get("public_record_concern_score") or 0), r.get("entity_name", "")))
    high_cases = [c for c in cases if int(c.get("public_record_concern_score") or 0) >= 60]

    write_csv(out / "adverse_entity_award_matches.csv", cases, MATCH_FIELDS)
    write_csv(out / "high_confidence_public_cases.csv", high_cases, MATCH_FIELDS)
    write_cases_markdown(high_cases, out / "high_confidence_public_cases.md")
    packet_paths = write_case_packets(high_cases, out / "case_packets")
    linkage_packet_paths = (
        write_linkage_review_packets(linkage_review_cases, out / "linkage_review_packets")
        if args.emit_linkage_review_packets
        else []
    )

    tier1 = [c for c in high_cases if c.get("public_record_concern_tier") == "tier1_official_adverse_public_record"]
    tier2 = [c for c in high_cases if c.get("public_record_concern_tier") == "tier2_high_public_record_concern"]
    fetched_count = len([h for h in seed_hits if str(h.get("fetch_status", "")).startswith("checked")])
    summary_path = out / "adverse_hunt_summary.md"
    write_summary(summary_path, awards, seed_hits, hits, cases, high_cases, tier1, tier2, linkage_packet_paths, unmatched_hits)

    print(f"Official adverse seed records loaded: {len(seed_hits)}")
    print(f"Official records parsed/fetched: {fetched_count}/{len(seed_hits)} fetched; {len(seed_hits)} parsed from seed hints")
    print(f"DHS awards over ${args.min_amount:,.0f} scanned: {len(awards)}")
    print(f"Official adverse records found: {len([h for h in hits if h.get('is_adverse')])}")
    print(f"Matched DHS award cases: {len(cases)}")
    print(f"Tier1 cases: {len(tier1)}")
    print(f"Tier2 cases: {len(tier2)}")
    print(f"Linkage-review packets emitted: {len(linkage_packet_paths)}")
    print("Top public-corroborated cases:")
    for case in cases[:10]:
        print(
            "- {score} {tier} | {entity} | {piid} | {source}".format(
                score=case.get("public_record_concern_score", ""),
                tier=case.get("public_record_concern_tier", ""),
                entity=case.get("entity_name", ""),
                piid=case.get("piid", ""),
                source=case.get("source_name", ""),
            )
        )
    if unmatched_hits:
        print("Cases not found in local USASpending data and why:")
        for hit in unmatched_hits[:10]:
            print(f"- {hit.get('entity_name', '')}: no local over-$1M DHS award match by PIID, UEI/CAGE, alias/name, component, or description hints")
    print("Files created:")
    for path in [
        out / "dhs_awards_over_1m.csv",
        out / "adverse_source_hits.jsonl",
        out / "adverse_entity_award_matches.csv",
        out / "high_confidence_public_cases.csv",
        out / "high_confidence_public_cases.md",
        out / "comet_adverse_hunt_prompts.md",
        out / "manual_adverse_evidence_template.jsonl",
        out / "official_source_query_urls.jsonl",
        summary_path,
        *packet_paths,
        *linkage_packet_paths,
    ]:
        print(f"- {path.relative_to(PROJECT_ROOT)}")
    return 0


def write_summary(
    path: Path,
    awards: list[dict[str, Any]],
    seed_hits: list[dict[str, Any]],
    hits: list[dict[str, Any]],
    cases: list[dict[str, Any]],
    high_cases: list[dict[str, Any]],
    tier1: list[dict[str, Any]],
    tier2: list[dict[str, Any]],
    linkage_packet_paths: list[Path],
    unmatched_hits: list[dict[str, Any]],
) -> None:
    lines = [
        "# DHS Adverse Evidence Hunt Summary",
        "",
        "This workflow produces public-corroborated procurement-integrity case packets and agency-file review candidates. It does not make independent fraud findings.",
        "",
        f"- DHS awards over $1M scanned: {len(awards)}",
        f"- Official adverse seed records loaded: {len(seed_hits)}",
        f"- Official adverse records available after merge: {len(hits)}",
        f"- Matched DHS award cases: {len(cases)}",
        f"- High-confidence public cases: {len(high_cases)}",
        f"- Tier 1 official-adverse public-record cases: {len(tier1)}",
        f"- Tier 2 high-public-record-concern cases: {len(tier2)}",
        f"- Linkage-review packets emitted: {len(linkage_packet_paths)}",
        "",
        "## Top Public-Corroborated Cases",
        "",
    ]
    if not cases:
        lines.append("- No matched local DHS award cases were found.")
    for case in cases[:10]:
        lines.append(
            f"- {case.get('public_record_concern_score')} `{case.get('public_record_concern_tier')}`: "
            f"{case.get('entity_name')} / {case.get('piid')} / {case.get('source_name')}"
        )
    lines.extend(["", "## Not Found In Local Award Data", ""])
    if not unmatched_hits:
        lines.append("- No unmatched official adverse seed records.")
    for hit in unmatched_hits:
        lines.append(
            f"- {hit.get('entity_name')}: no local over-$1M DHS award match by PIID, UEI/CAGE, alias/name, component, or description hints."
        )
    path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main())
