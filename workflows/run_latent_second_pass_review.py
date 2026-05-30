#!/usr/bin/env python3
"""Diversify latent DHS leads and resolve benign incumbent explanations."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.reviewer.benign_incumbent_resolver import (
    apply_second_pass_score,
    build_entity_history,
    resolve_benign_incumbent,
)
from src.reviewer.latent_case_packets import clean_output, money, safe_filename
from src.reviewer.latent_lead_diversification import (
    cluster_leads,
    diversify_leads,
    has_clean_award_linkage,
    load_csv,
    parse_concern_factors,
    write_csv,
)
from src.reviewer.latent_signal_extractors import clean_text, norm_name


CLUSTER_FIELDS = [
    "cluster_id",
    "cluster_key",
    "normalized_entity_cluster",
    "cluster_size",
    "cluster_total_amount",
    "cluster_material_profile_count",
    "piid_family",
    "repeated_award_family_flag",
    "material_profile",
    "candidate_id",
    "candidate_type",
    "entity",
    "recipient_or_prime",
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
    "latent_public_record_concern_score",
    "latent_public_record_concern_tier",
    "positive_concern_factor_count",
    "official_or_quasi_concern_factor_count",
    "benign_explanation_summary",
    "benign_incumbent_score",
    "benign_incumbent_strength",
    "benign_incumbent_reasons",
    "second_pass_public_record_concern_score",
    "second_pass_tier",
    "second_pass_route",
    "diversified_rank",
]


def project_path(path: Path) -> Path:
    return path if path.is_absolute() else PROJECT_ROOT / path


def display_path(path: Path) -> str:
    try:
        return str(path.relative_to(PROJECT_ROOT))
    except ValueError:
        return str(path)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=PROJECT_ROOT / "outputs" / "latent_hunt" / "latent_candidates_scored.csv")
    parser.add_argument("--elevated", type=Path, default=PROJECT_ROOT / "outputs" / "latent_hunt" / "elevated_public_record_concern_leads.csv")
    parser.add_argument("--benign-tests", type=Path, default=PROJECT_ROOT / "outputs" / "latent_hunt" / "benign_explanation_tests.csv")
    parser.add_argument("--negative-searches", type=Path, default=PROJECT_ROOT / "outputs" / "latent_hunt" / "negative_public_adverse_searches.csv")
    parser.add_argument("--output-dir", type=Path, default=PROJECT_ROOT / "outputs" / "latent_hunt" / "second_pass")
    parser.add_argument("--top-n", type=int, default=25)
    return parser.parse_args(argv)


def benign_rows_by_candidate(rows: list[dict[str, str]]) -> dict[str, list[dict[str, str]]]:
    out: dict[str, list[dict[str, str]]] = {}
    for row in rows:
        out.setdefault(clean_text(row.get("candidate_id")), []).append(row)
    return out


def negative_by_candidate(rows: list[dict[str, str]]) -> dict[str, dict[str, str]]:
    return {clean_text(row.get("candidate_id")): row for row in rows}


def add_second_pass_fields(
    elevated_rows: list[dict[str, str]],
    all_rows: list[dict[str, str]],
    benign_rows: list[dict[str, str]],
) -> list[dict[str, Any]]:
    history = build_entity_history(all_rows)
    benign_map = benign_rows_by_candidate(benign_rows)
    out: list[dict[str, Any]] = []
    for row in elevated_rows:
        enriched: dict[str, Any] = dict(row)
        resolver = resolve_benign_incumbent(row, history, benign_map.get(clean_text(row.get("candidate_id")), []))
        score = apply_second_pass_score(row, resolver)
        if not has_clean_award_linkage(row):
            score["second_pass_public_record_concern_score"] = min(int(score["second_pass_public_record_concern_score"]), 59)
            score["second_pass_tier"] = "agency_file_linkage_needed"
            score["second_pass_route"] = "agency_file_linkage_needed"
            resolver["benign_incumbent_reasons"] = (
                clean_text(resolver.get("benign_incumbent_reasons"))
                + "; second-pass diversified lead list requires a specific PIID or contract award key, not entity-aggregate exposure"
            ).strip("; ")
        enriched.update(resolver)
        enriched.update(score)
        out.append(enriched)
    return out


def official_factor_lines(row: dict[str, Any]) -> list[str]:
    factors = [factor for factor in parse_concern_factors(row) if factor.get("official_or_quasi")]
    if not factors:
        return ["- No official/quasi-official concern factor remained after parsing the first-pass factor stack."]
    return [
        f"- {clean_output(factor.get('factor'))}: {clean_output(factor.get('evidence'))} ({clean_output(factor.get('source_family'))}; {clean_output(factor.get('source_reference'))})"
        for factor in factors
    ]


def concern_factor_lines(row: dict[str, Any]) -> list[str]:
    factors = parse_concern_factors(row)
    if not factors:
        return ["- No first-pass public concern factors were available for this row."]
    return [
        f"- {clean_output(factor.get('factor'))}: {clean_output(factor.get('evidence'))}; confidence={clean_output(factor.get('confidence'))}; official/quasi={'yes' if factor.get('official_or_quasi') else 'no'}"
        for factor in factors
    ]


def benign_test_lines(candidate_id: str, benign_rows: list[dict[str, str]]) -> list[str]:
    rows = [row for row in benign_rows if clean_text(row.get("candidate_id")) == candidate_id]
    if not rows:
        return ["- No benign explanation test rows were loaded for this candidate."]
    return [
        f"- {clean_output(row.get('explanation'))}: support found={clean_output(row.get('support_found'))}; unresolved={clean_output(row.get('unresolved'))}; {clean_output(row.get('evidence'))}"
        for row in rows
    ]


def render_packet(row: dict[str, Any], benign_rows: list[dict[str, str]], negative_row: dict[str, str] | None) -> str:
    no_hit_basis = clean_output((negative_row or {}).get("basis")) or "No public adverse case found in loaded first-pass adverse-source outputs for this candidate."
    lines = [
        f"# Latent Second-Pass Lead: {clean_output(row.get('entity'))}",
        "",
        "Public-source triage only, not a fraud finding. This packet is not an allegation, adjudication, or legal finding.",
        "",
        "## Candidate identity",
        f"- entity: {clean_output(row.get('entity'))}",
        f"- DHS component: {clean_output(row.get('dhs_component'))}",
        f"- PIID: {clean_output(row.get('piid'))}",
        f"- candidate type: {clean_output(row.get('candidate_type'))}",
        f"- award description: {clean_output(row.get('award_description'))}",
        "",
        "## Amount and award linkage",
        f"- amount at issue: {money(row.get('amount_at_issue'))}",
        f"- contract award unique key: {clean_output(row.get('contract_award_unique_key'))}",
        f"- amount reconciliation status: {clean_output(row.get('amount_reconciliation_status'))}",
        f"- cluster size: {clean_output(row.get('cluster_size'))}",
        f"- repeated award family flag: {clean_output(row.get('repeated_award_family_flag'))}",
        "",
        "## Why this is unpublished/latent",
        f"- {no_hit_basis}",
        "- Negative searches document no loaded public adverse case found; they do not resolve the underlying procurement questions.",
        "",
        "## Public concern factors",
        *concern_factor_lines(row),
        "",
        "## Official/quasi-official factors",
        *official_factor_lines(row),
        "",
        "## Benign explanations tested",
        *benign_test_lines(clean_text(row.get("candidate_id")), benign_rows),
        "",
        "## Benign incumbent/capability resolver result",
        f"- benign incumbent score: {clean_output(row.get('benign_incumbent_score'))}",
        f"- benign incumbent strength: {clean_output(row.get('benign_incumbent_strength'))}",
        f"- route: {clean_output(row.get('second_pass_route'))}",
        f"- reasons: {clean_output(row.get('benign_incumbent_reasons'))}",
        "",
        "## What agency files would decide it",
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
        f"- {clean_output(row.get('second_pass_route'))}",
        "",
    ]
    return "\n".join(lines)


def write_packets(out_dir: Path, rows: list[dict[str, Any]], benign_rows: list[dict[str, str]], negative_rows: dict[str, dict[str, str]]) -> list[Path]:
    packet_dir = out_dir / "latent_case_packets"
    packet_dir.mkdir(parents=True, exist_ok=True)
    for old in packet_dir.glob("*.md"):
        old.unlink()
    written: list[Path] = []
    for row in rows:
        rank = int(row.get("diversified_rank") or len(written) + 1)
        path = packet_dir / f"{rank:02d}_{safe_filename(clean_text(row.get('entity')))}.md"
        path.write_text(render_packet(row, benign_rows, negative_rows.get(clean_text(row.get("candidate_id")))), encoding="utf-8")
        written.append(path)
    return written


def write_comet_prompts(path: Path, rows: list[dict[str, Any]]) -> None:
    lines = [
        "# Comet Diversified Latent DHS Verification Prompts",
        "",
        "Verify only public/source-cited facts. Treat each item as a procurement-integrity review candidate, not an allegation or finding.",
        "",
    ]
    for row in rows:
        lines.extend(
            [
                f"## Rank {row.get('diversified_rank')}: {clean_output(row.get('entity'))} / {clean_output(row.get('piid')) or 'no PIID'}",
                "",
                "Verify and cite URLs for:",
                "- exact award / PIID / amount / DHS component",
                "- entity capability match",
                "- SAM/UEI status if publicly available",
                "- state registration status if available",
                "- required licenses/certifications if relevant",
                "- public office/address footprint",
                "- public past performance / contract history",
                "- adverse-source negative search across DOJ, DHS OIG, GAO, CourtListener, and SAM exclusions",
                "- strongest benign explanation",
                "- strongest unresolved public-record concern",
                "- all URLs/sources used",
                "",
                f"Loaded context: amount={money(row.get('amount_at_issue'))}; DHS component={clean_output(row.get('dhs_component'))}; NAICS={clean_output(row.get('naics'))}; PSC={clean_output(row.get('psc'))}; description={clean_output(row.get('award_description'))}.",
                "",
            ]
        )
    path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")


def write_evidence_template(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for row in rows:
            template = {
                "candidate_id": row.get("candidate_id", ""),
                "entity": row.get("entity", ""),
                "piid": row.get("piid", ""),
                "diversified_rank": row.get("diversified_rank", ""),
                "verification_status": "not_started",
                "award_verification": {},
                "capability_match": {},
                "sam_uei_cage": {},
                "state_registration": {},
                "licenses_or_certifications": {},
                "operating_footprint": {},
                "public_past_performance": [],
                "negative_adverse_searches": [],
                "strongest_benign_explanation": "",
                "strongest_unresolved_public_record_concern": "",
                "source_urls": [],
                "analyst_notes": "",
            }
            fh.write(json.dumps(template, sort_keys=True) + "\n")


def write_summary(path: Path, elevated_count: int, clustered: list[dict[str, Any]], diversified: list[dict[str, Any]], files: list[Path]) -> None:
    clusters = {row.get("cluster_id") for row in clustered}
    benign_explained = [row for row in clustered if row.get("second_pass_route") == "benign_incumbent_or_capability_explained"]
    remaining_elevated = [row for row in diversified if row.get("second_pass_route") not in {"benign_incumbent_or_capability_explained", "agency_file_linkage_needed"}]
    tier1 = [
        row for row in diversified
        if int(float(row.get("second_pass_public_record_concern_score") or 0)) >= 80
        and row.get("second_pass_tier") == "latent_tier1_high_public_record_concern"
    ]
    lines = [
        "# Latent DHS Second-Pass Review Summary",
        "",
        "This second pass diversifies elevated latent public-evidence leads and downgrades candidates with locally supported benign incumbent or capability explanations. It does not loosen the high-tier gate.",
        "",
        f"- Input elevated leads count: {elevated_count}",
        f"- Clusters found: {len(clusters)}",
        f"- Diversified top leads count: {len(diversified)}",
        f"- Benign incumbent/capability explained count: {len(benign_explained)}",
        f"- Remaining diversified elevated leads: {len(remaining_elevated)}",
        f"- Any 80+ leads after second pass: {'yes' if tier1 else 'no'}",
        "",
        "## Top 25 Diversified Leads",
        "",
        "| rank | score | tier/route | entity | DHS component | PIID | amount | cluster size | benign incumbent score |",
        "| --- | ---: | --- | --- | --- | --- | ---: | ---: | ---: |",
    ]
    for row in diversified[:25]:
        lines.append(
            "| {rank} | {score} | {tier} | {entity} | {component} | {piid} | {amount} | {cluster_size} | {benign_score} |".format(
                rank=row.get("diversified_rank"),
                score=row.get("second_pass_public_record_concern_score"),
                tier=clean_output(row.get("second_pass_route") or row.get("second_pass_tier")),
                entity=clean_output(row.get("entity")),
                component=clean_output(row.get("dhs_component")),
                piid=clean_output(row.get("piid")),
                amount=money(row.get("amount_at_issue")),
                cluster_size=row.get("cluster_size"),
                benign_score=row.get("benign_incumbent_score"),
            )
        )
    lines.extend(["", "## Files Created", ""])
    for file_path in files:
        lines.append(f"- `{display_path(file_path)}`")
    path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    input_path = project_path(args.input)
    elevated_path = project_path(args.elevated)
    benign_path = project_path(args.benign_tests)
    negative_path = project_path(args.negative_searches)
    out_dir = project_path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    all_rows = load_csv(input_path)
    elevated_rows = load_csv(elevated_path)
    if not elevated_rows:
        elevated_rows = [row for row in all_rows if clean_text(row.get("latent_public_record_concern_tier")) == "latent_tier2_elevated_public_record_concern"]
    benign_rows = load_csv(benign_path)
    negative_rows = negative_by_candidate(load_csv(negative_path))

    second_pass_rows = add_second_pass_fields(elevated_rows, all_rows, benign_rows)
    clustered = cluster_leads(second_pass_rows)
    diversified = diversify_leads(clustered, args.top_n)

    cluster_path = out_dir / "latent_lead_clusters.csv"
    diversified_path = out_dir / "diversified_elevated_leads.csv"
    prompts_path = out_dir / "comet_diversified_latent_prompts.md"
    template_path = out_dir / "comet_diversified_evidence_template.jsonl"
    summary_path = out_dir / "latent_second_pass_summary.md"

    write_csv(cluster_path, clustered, CLUSTER_FIELDS)
    write_csv(diversified_path, diversified, CLUSTER_FIELDS)
    write_comet_prompts(prompts_path, diversified[: args.top_n])
    write_evidence_template(template_path, diversified[: args.top_n])
    packet_paths = write_packets(out_dir, diversified[: args.top_n], benign_rows, negative_rows)
    files = [cluster_path, diversified_path, prompts_path, template_path, summary_path, *packet_paths]
    write_summary(summary_path, len(elevated_rows), clustered, diversified[: args.top_n], files)

    benign_count = sum(1 for row in clustered if row.get("second_pass_route") == "benign_incumbent_or_capability_explained")
    remaining_elevated_count = sum(1 for row in diversified[: args.top_n] if row.get("second_pass_route") not in {"benign_incumbent_or_capability_explained", "agency_file_linkage_needed"})
    tier1_count = sum(
        1
        for row in diversified
        if int(float(row.get("second_pass_public_record_concern_score") or 0)) >= 80
        and row.get("second_pass_tier") == "latent_tier1_high_public_record_concern"
    )

    print(f"Input elevated leads count: {len(elevated_rows)}")
    print(f"Clusters found: {len({row.get('cluster_id') for row in clustered})}")
    print(f"Diversified top leads count: {len(diversified[: args.top_n])}")
    print(f"Benign incumbent/capability explained count: {benign_count}")
    print(f"Remaining diversified elevated leads: {remaining_elevated_count}")
    print(f"Any 80+ leads after second pass: {'yes' if tier1_count else 'no'}")
    print("Top 25 diversified leads:")
    for row in diversified[: args.top_n]:
        print(
            f"- {row.get('diversified_rank')}. {row.get('second_pass_public_record_concern_score')} "
            f"{row.get('second_pass_route')} | {row.get('entity')} | {row.get('dhs_component')} | "
            f"{row.get('piid')} | {money(row.get('amount_at_issue'))} | cluster_size={row.get('cluster_size')} | "
            f"benign_incumbent_score={row.get('benign_incumbent_score')}"
        )
    print("Files created:")
    for file_path in files:
        print(f"- {display_path(file_path)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
