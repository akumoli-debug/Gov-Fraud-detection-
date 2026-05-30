"""Contradiction-focused resolver for public-source indicator queues."""

from __future__ import annotations

import csv
import json
import re
from pathlib import Path
from typing import Any, Iterable

from src.reviewer.latent_case_packets import money
from src.reviewer.latent_signal_extractors import clean_text, parse_amount
from src.reviewer.source_quality_audit import SOURCE_QUALITY_FIELDS, audit_rows, parse_factors
from src.reviewer.typology_intersections import INTERSECTION_FIELDS, build_intersections, price_only


STATE_DEEP_FIELDS = [
    "candidate_id",
    "entity",
    "piid",
    "amount_at_issue",
    "award_date",
    "performance_period",
    "state_registry_source",
    "entity_status_date",
    "status_overlap_award_or_performance",
    "same_legal_entity_confirmed",
    "registration_issue_material",
    "benign_explanation_found",
    "resolver_assessment",
]

PASS_THROUGH_FIELDS = [
    "candidate_id",
    "prime",
    "subawardee",
    "piid",
    "subaward_amount",
    "same_award_prime_amount",
    "subaward_prime_ratio",
    "prime_capability_evidence",
    "sub_capability_evidence",
    "shared_address_officer_agent_phone_email_evidence",
    "workshare_mismatch_source_backed",
    "benign_integrator_or_teaming_explanation",
    "resolver_assessment",
]

PRIORITY_FIELDS = [
    *INTERSECTION_FIELDS,
    "audited_official_concern_source_count",
    "audited_hard_public_contradiction_count",
    "audited_procurement_metadata_only_count",
    "resolver_route",
]

PROMPT_TEMPLATE_FIELDS = [
    "candidate_id",
    "entity",
    "piid",
    "typologies",
    "question",
    "required_source_types",
    "loaded_context",
]


def csv_rows(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8-sig") as fh:
        return list(csv.DictReader(fh))


def write_csv(path: Path, rows: list[dict[str, Any]], fields: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def safe_filename(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", value.strip())[:90].strip("_") or "case"


def build_raw_index(paths: Iterable[Path]) -> dict[str, dict[str, Any]]:
    indexed: dict[str, dict[str, Any]] = {}
    for path in paths:
        for row in csv_rows(path):
            for key in (row.get("candidate_id"), row.get("amount_at_issue_piid"), row.get("matched_prime_piid"), row.get("piid"), row.get("prime_award_piid")):
                if key and key not in indexed:
                    indexed[str(key)] = row
    return indexed


def _audit_counts(audit: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    counts: dict[str, dict[str, int]] = {}
    for row in audit:
        cid = str(row.get("candidate_id", ""))
        counts.setdefault(cid, {"concern": 0, "hard": 0, "metadata": 0})
        if row.get("is_official_or_quasi_concern_source") == "True":
            counts[cid]["concern"] += 1
        if row.get("hard_public_contradiction_supported") == "True":
            counts[cid]["hard"] += 1
        if row.get("is_procurement_metadata_only") == "True":
            counts[cid]["metadata"] += 1
    return counts


def enrich_priority(intersections: list[dict[str, Any]], audit: list[dict[str, Any]]) -> list[dict[str, Any]]:
    counts = _audit_counts(audit)
    out: list[dict[str, Any]] = []
    for row in intersections:
        c = counts.get(str(row.get("candidate_id")), {"concern": 0, "hard": 0, "metadata": 0})
        route = "public_gap_only"
        if c["hard"] and c["concern"] >= 2 and int(row.get("typology_count") or 0) >= 3:
            route = "elevated_public_record_concern"
        if c["hard"] and c["concern"] >= 2 and int(row.get("typology_count") or 0) >= 4:
            route = "high_public_record_concern"
        out.append(
            {
                **row,
                "audited_official_concern_source_count": c["concern"],
                "audited_hard_public_contradiction_count": c["hard"],
                "audited_procurement_metadata_only_count": c["metadata"],
                "resolver_route": route,
            }
        )
    out.sort(key=lambda r: (-int(r["contradiction_priority_score"]), -int(r["audited_official_concern_source_count"]), r["entity"], r["piid"]))
    return out


def state_deep_dive(rows: list[dict[str, Any]], audit: list[dict[str, Any]]) -> list[dict[str, Any]]:
    audit_by_id: dict[str, list[dict[str, Any]]] = {}
    for row in audit:
        audit_by_id.setdefault(str(row.get("candidate_id", "")), []).append(row)
    out: list[dict[str, Any]] = []
    for row in rows:
        typologies = set(str(row.get("typologies", "")).split(";"))
        if "state_registration_contradiction" not in typologies:
            continue
        state_factors = [factor for factor in parse_factors(row) if factor.get("typology") == "state_registration_contradiction"]
        source = "; ".join(clean_text(f.get("source_reference")) for f in state_factors)
        audited = audit_by_id.get(str(row.get("candidate_id")), [])
        has_concern = any(a.get("is_official_or_quasi_concern_source") == "True" for a in audited)
        has_hard = any(a.get("hard_public_contradiction_supported") == "True" for a in audited)
        status_overlap = "not_confirmed"
        material = "not_confirmed"
        if has_hard:
            status_overlap = "source_indicates_possible_overlap_needs_date_confirmation"
            material = "potentially_material_if_same_legal_entity_and_overlap_confirmed"
        benign = "yes" if row.get("benign_explanation_strength") == "strong" or "benign" in row.get("fraud_indicator_route", "") else "not_confirmed"
        assessment = "metadata_or_no-match_gap_not_contradiction"
        if has_concern:
            assessment = "official_or_quasi_concern_source_needs_timing_and_entity_match_review"
        if benign == "yes" and not has_hard:
            assessment = "benign_or_gap_context_present_no_hard_public_contradiction"
        out.append(
            {
                "candidate_id": row.get("candidate_id", ""),
                "entity": row.get("entity", ""),
                "piid": row.get("piid", ""),
                "amount_at_issue": row.get("amount_at_issue", ""),
                "award_date": row.get("award_date", ""),
                "performance_period": "",
                "state_registry_source": source,
                "entity_status_date": "",
                "status_overlap_award_or_performance": status_overlap,
                "same_legal_entity_confirmed": "not_confirmed",
                "registration_issue_material": material,
                "benign_explanation_found": benign,
                "resolver_assessment": assessment,
            }
        )
    return out


def _raw_for(row: dict[str, Any], raw_index: dict[str, dict[str, Any]]) -> dict[str, Any]:
    return raw_index.get(row.get("candidate_id", "")) or raw_index.get(row.get("piid", "")) or {}


def _ratio(sub: float, prime: float) -> str:
    if not sub or not prime:
        return ""
    return f"{sub / prime:.2%}"


def pass_through_deep_dive(rows: list[dict[str, Any]], raw_index: dict[str, dict[str, Any]], limit: int = 25) -> list[dict[str, Any]]:
    matched = [row for row in rows if "pass_through_or_subcontracting_mismatch" in str(row.get("typologies", "")).split(";")]
    matched.sort(key=lambda r: (-int(r.get("fraud_indicator_score") or 0), r.get("entity", ""), r.get("piid", "")))
    out: list[dict[str, Any]] = []
    for row in matched[:limit]:
        raw = _raw_for(row, raw_index)
        sub_amount = parse_amount(row.get("subaward_amount") or row.get("amount_at_issue"))
        prime_amount = parse_amount(row.get("same_award_prime_total") or raw.get("prime_award_total_for_matched_key") or raw.get("best_available_prime_value"))
        prime = clean_text(raw.get("prime_awardee_name") or raw.get("prime_name") or row.get("recipient_or_prime"))
        sub = clean_text(raw.get("subawardee_name") or row.get("entity"))
        factor_text = " ".join(clean_text(f.get("factor")) for f in parse_factors(row))
        source_backed = "yes" if "large_subaward_or_workshare_mismatch" in factor_text else "not_confirmed"
        benign = row.get("benign_explanation_summary") or "No source-backed benign explanation found in loaded public evidence."
        if "No source-backed" in benign:
            benign_value = "not_confirmed"
        else:
            benign_value = benign
        out.append(
            {
                "candidate_id": row.get("candidate_id", ""),
                "prime": prime,
                "subawardee": sub,
                "piid": row.get("piid", ""),
                "subaward_amount": f"{sub_amount:.2f}" if sub_amount else "",
                "same_award_prime_amount": f"{prime_amount:.2f}" if prime_amount else "",
                "subaward_prime_ratio": _ratio(sub_amount, prime_amount),
                "prime_capability_evidence": clean_text(raw.get("prime_capability_evidence") or raw.get("claimed_client_partner_check")),
                "sub_capability_evidence": clean_text(raw.get("sub_capability_evidence") or raw.get("capability_questions")),
                "shared_address_officer_agent_phone_email_evidence": clean_text(raw.get("shared_address_evidence") or raw.get("same_address_flag") or raw.get("shared_control_evidence")),
                "workshare_mismatch_source_backed": source_backed,
                "benign_integrator_or_teaming_explanation": benign_value,
                "resolver_assessment": "public gap only until subcontracting plan, consent-to-subcontract, or shared-control source is supplied",
            }
        )
    return out


def render_packet(row: dict[str, Any], audit: list[dict[str, Any]]) -> str:
    rows = [a for a in audit if a.get("candidate_id") == row.get("candidate_id")]
    lines = [
        f"# Contradiction Review Candidate: {clean_text(row.get('entity'))}",
        "",
        "This packet is a public-source procurement-integrity review candidate only. It is not an allegation, adjudication, or finding.",
        "",
        "## Candidate",
        f"- entity: {clean_text(row.get('entity'))}",
        f"- PIID: {clean_text(row.get('piid'))}",
        f"- amount: {money(row.get('amount_at_issue'))}",
        f"- typologies: {clean_text(row.get('typologies'))}",
        "",
        "## Source-Quality Audit",
    ]
    if rows:
        for audit_row in rows:
            lines.append(
                f"- {audit_row.get('source_quality_category')}: {clean_text(audit_row.get('factor'))}; "
                f"concern source={audit_row.get('counts_as_concern_source')}; {clean_text(audit_row.get('audit_reason'))}"
            )
    else:
        lines.append("- No source rows available for this candidate.")
    lines.extend(
        [
            "",
            "## Resolver Assessment",
            "- Ordinary procurement metadata remains useful context, but it is not counted as concern-source evidence unless paired with a separate public-record contradiction.",
            "- Agency-file review would require source-selection, responsibility, subcontracting, pricing, and performance records.",
            "",
        ]
    )
    return "\n".join(lines)


def write_packets(rows: list[dict[str, Any]], audit: list[dict[str, Any]], out_dir: Path, limit: int) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("*.md"):
        old.unlink()
    written: list[Path] = []
    for idx, row in enumerate(rows[:limit], start=1):
        path = out_dir / f"{idx:02d}_{safe_filename(row.get('entity', 'case'))}.md"
        path.write_text(render_packet(row, audit), encoding="utf-8")
        written.append(path)
    return written


BENIGN_INTEGRATOR_TERMS = (
    "accenture",
    "aeyon",
    "amentum",
    "booz allen",
    "caci",
    "deloitte",
    "general dynamics",
    "gdit",
    "guidehouse",
    "ibm",
    "leidos",
    "lockheed",
    "northrop",
    "peraton",
    "saic",
)


def is_price_only_priority(row: dict[str, Any]) -> bool:
    return set(str(row.get("typologies_triggered", "")).split(";")) == {"price_or_quantity_outlier"}


def is_obvious_benign_pass_through(row: dict[str, Any]) -> bool:
    text = " ".join(
        clean_text(row.get(key)).lower()
        for key in ("prime", "subawardee", "benign_integrator_or_teaming_explanation", "resolver_assessment")
    )
    explanation = clean_text(row.get("benign_integrator_or_teaming_explanation")).lower()
    if explanation and explanation != "not_confirmed" and "no source-backed" not in explanation:
        return True
    return any(term in text for term in BENIGN_INTEGRATOR_TERMS)


def write_state_packets(rows: list[dict[str, Any]], out_dir: Path) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("*.md"):
        old.unlink()
    written = []
    for idx, row in enumerate(rows, start=1):
        path = out_dir / f"{idx:02d}_{safe_filename(row.get('entity', 'state'))}.md"
        path.write_text(
            "\n".join(
                [
                    f"# State Registration Deep Dive: {row.get('entity')}",
                    "",
                    "This is a public-source review note only, not an allegation or finding.",
                    "",
                    f"- PIID: {row.get('piid')}",
                    f"- award date: {row.get('award_date')}",
                    f"- state/SAM/registry source: {row.get('state_registry_source')}",
                    f"- status overlap: {row.get('status_overlap_award_or_performance')}",
                    f"- same legal entity confirmed: {row.get('same_legal_entity_confirmed')}",
                    f"- materiality: {row.get('registration_issue_material')}",
                    f"- benign explanation: {row.get('benign_explanation_found')}",
                    f"- assessment: {row.get('resolver_assessment')}",
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        written.append(path)
    return written


def write_pass_packets(rows: list[dict[str, Any]], out_dir: Path) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("*.md"):
        old.unlink()
    written = []
    for idx, row in enumerate(rows, start=1):
        path = out_dir / f"{idx:02d}_{safe_filename(row.get('subawardee') or row.get('prime') or 'pass')}.md"
        path.write_text(
            "\n".join(
                [
                    f"# Pass-Through Deep Dive: {row.get('subawardee')}",
                    "",
                    "This is a public-source review note only, not an allegation or finding.",
                    "",
                    f"- prime: {row.get('prime')}",
                    f"- subawardee: {row.get('subawardee')}",
                    f"- PIID: {row.get('piid')}",
                    f"- subaward amount: {row.get('subaward_amount')}",
                    f"- same-award prime amount: {row.get('same_award_prime_amount')}",
                    f"- ratio: {row.get('subaward_prime_ratio')}",
                    f"- workshare mismatch source-backed: {row.get('workshare_mismatch_source_backed')}",
                    f"- benign explanation: {row.get('benign_integrator_or_teaming_explanation')}",
                    f"- assessment: {row.get('resolver_assessment')}",
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        written.append(path)
    return written


def write_comet_prompts(path: Path, template_path: Path, state_rows: list[dict[str, Any]], pass_rows: list[dict[str, Any]], priority_rows: list[dict[str, Any]]) -> None:
    selected: dict[str, dict[str, Any]] = {}
    for row in state_rows:
        selected[row["candidate_id"]] = {"candidate_id": row["candidate_id"], "entity": row["entity"], "piid": row["piid"], "typologies": "state_registration_contradiction", "amount": row["amount_at_issue"]}
    prompt_pass_rows = [row for row in pass_rows if not is_obvious_benign_pass_through(row)]
    for row in prompt_pass_rows[:15]:
        selected[row["candidate_id"]] = {"candidate_id": row["candidate_id"], "entity": row["subawardee"], "piid": row["piid"], "typologies": "pass_through_or_subcontracting_mismatch", "amount": row["subaward_amount"]}
    multi_typology_rows = [row for row in priority_rows if int(row.get("typology_count") or 0) > 1 and not is_price_only_priority(row)]
    for row in multi_typology_rows[:10]:
        selected[row["candidate_id"]] = {"candidate_id": row["candidate_id"], "entity": row["entity"], "piid": row["piid"], "typologies": row["typologies_triggered"], "amount": row["amount"]}

    lines = [
        "# Comet Contradiction Research Prompts",
        "",
        "Find official or quasi-official public-record contradiction sources only. Do not supply generic company context unless it directly confirms or resolves a contradiction.",
        "",
    ]
    template_rows: list[dict[str, Any]] = []
    for item in selected.values():
        question = (
            "Find official/quasi-official sources showing whether the loaded typology is a real public-record contradiction, "
            "or whether it is only procurement metadata, no-match search, timing, name-change, parent/subsidiary, reinstatement, DBA, teaming, or capability context."
        )
        context = f"entity={item.get('entity')}; PIID={item.get('piid')}; amount={item.get('amount')}; typologies={item.get('typologies')}"
        lines.extend(
            [
                f"## {item.get('entity')} / {item.get('piid') or 'no PIID'}",
                "",
                question,
                "",
                "Required source families: state registry/SAM/SBA OHA/GAO/OIG/DOJ/Court/licensing body/official procurement file excerpts where public.",
                f"Loaded context: {context}",
                "",
            ]
        )
        template_rows.append(
            {
                "candidate_id": item.get("candidate_id", ""),
                "entity": item.get("entity", ""),
                "piid": item.get("piid", ""),
                "typologies": item.get("typologies", ""),
                "question": question,
                "required_source_types": "official; quasi_official",
                "loaded_context": context,
            }
        )
    path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    with template_path.open("w", encoding="utf-8") as fh:
        for row in template_rows:
            fh.write(json.dumps(row, sort_keys=True) + "\n")


def write_summary(path: Path, rows: list[dict[str, Any]], audit: list[dict[str, Any]], priority: list[dict[str, Any]], state_rows: list[dict[str, Any]], pass_rows: list[dict[str, Any]], files: list[Path]) -> None:
    official = [row for row in audit if row.get("is_official_or_quasi_concern_source") == "True"]
    metadata_only_candidates = {
        row.get("candidate_id")
        for row in audit
        if row.get("is_procurement_metadata_only") == "True"
    } - {row.get("candidate_id") for row in official}
    hard = [row for row in audit if row.get("hard_public_contradiction_supported") == "True"]
    elevated = [row for row in priority if row.get("resolver_route") in {"elevated_public_record_concern", "high_public_record_concern"}]
    lines = [
        "# Contradiction Resolver Summary",
        "",
        "This resolver separates procurement metadata anomalies from source-backed public-record contradictions. It does not make allegations, adjudications, or findings.",
        "",
        f"- Candidates reviewed: {len(rows)}",
        f"- Candidates with actual official/quasi-official concern sources after audit: {len({row.get('candidate_id') for row in official})}",
        f"- Candidates that are procurement-metadata-only after audit: {len(metadata_only_candidates)}",
        f"- Candidates with hard public contradiction support: {len({row.get('candidate_id') for row in hard})}",
        f"- Candidates deserving elevated/high routing after resolver: {len(elevated)}",
        "",
        "## Four State-Registration Candidates",
        "",
    ]
    for row in state_rows:
        lines.append(f"- {row.get('entity')} / {row.get('piid') or 'no PIID'} / {row.get('resolver_assessment')}")
    lines.extend(["", "## Top 15 Pass-Through Mismatch Candidates", ""])
    for row in pass_rows[:15]:
        lines.append(f"- {row.get('subawardee')} under {row.get('prime')} / {row.get('piid')} / ratio {row.get('subaward_prime_ratio') or 'not calculated'}")
    lines.extend(["", "## Top Multi-Typology Intersection Candidates", ""])
    for row in [r for r in priority if int(r.get("typology_count") or 0) > 1][:10]:
        lines.append(f"- {row.get('contradiction_priority_score')}: {row.get('entity')} / {row.get('piid')} / {row.get('typologies_triggered')}")
    lines.extend(["", "## 80+ / Elevated Status", ""])
    if elevated:
        lines.append("- At least one resolver candidate has enough audited contradiction support for elevated/high routing.")
    else:
        lines.append("- No candidate has enough audited contradiction support for elevated or high routing. The top outputs remain public-gap or benign-confirmed review candidates.")
    lines.extend(["", "## Files Created", ""])
    for file in files:
        lines.append(f"- `{file}`")
    path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")


def run_resolver(input_path: Path, output_dir: Path, raw_paths: list[Path], top_n: int) -> dict[str, Any]:
    rows = csv_rows(input_path)
    output_dir.mkdir(parents=True, exist_ok=True)
    audit = audit_rows(rows)
    intersections = build_intersections(rows, audit)
    priority = enrich_priority(intersections, audit)
    raw_index = build_raw_index(raw_paths)
    state_rows = state_deep_dive(rows, audit)
    pass_rows = pass_through_deep_dive(rows, raw_index, 25)
    price_rows = price_only(rows)

    write_csv(output_dir / "source_quality_audit.csv", audit, SOURCE_QUALITY_FIELDS)
    write_csv(output_dir / "typology_intersections.csv", intersections, INTERSECTION_FIELDS)
    write_csv(output_dir / "contradiction_priority_candidates.csv", priority[:top_n], PRIORITY_FIELDS)
    write_csv(output_dir / "price_outlier_only_candidates.csv", price_rows, list(rows[0].keys()) if rows else [])
    write_csv(output_dir / "state_registration_deep_dive.csv", state_rows, STATE_DEEP_FIELDS)
    write_csv(output_dir / "pass_through_deep_dive.csv", pass_rows, PASS_THROUGH_FIELDS)
    input_by_id = {str(row.get("candidate_id")): row for row in rows}
    packet_priority = [row for row in priority if not is_price_only_priority(row)]
    packet_rows = [input_by_id[row["candidate_id"]] for row in packet_priority[:top_n] if row.get("candidate_id") in input_by_id]
    packet_paths = write_packets(packet_rows, audit, output_dir / "case_packets", top_n)
    state_packet_paths = write_state_packets(state_rows, output_dir / "state_registration_packets")
    pass_packet_paths = write_pass_packets(pass_rows, output_dir / "pass_through_packets")
    write_comet_prompts(output_dir / "comet_contradiction_prompts.md", output_dir / "comet_contradiction_template.jsonl", state_rows, pass_rows, priority)
    files = [
        output_dir / "contradiction_resolver_summary.md",
        output_dir / "source_quality_audit.csv",
        output_dir / "typology_intersections.csv",
        output_dir / "contradiction_priority_candidates.csv",
        output_dir / "price_outlier_only_candidates.csv",
        output_dir / "state_registration_deep_dive.csv",
        output_dir / "pass_through_deep_dive.csv",
        output_dir / "comet_contradiction_prompts.md",
        output_dir / "comet_contradiction_template.jsonl",
        *packet_paths,
        *state_packet_paths,
        *pass_packet_paths,
    ]
    write_summary(output_dir / "contradiction_resolver_summary.md", rows, audit, priority, state_rows, pass_rows, files)
    return {
        "rows": rows,
        "audit": audit,
        "intersections": intersections,
        "priority": priority,
        "state_rows": state_rows,
        "pass_rows": pass_rows,
        "price_rows": price_rows,
        "files": files,
    }
