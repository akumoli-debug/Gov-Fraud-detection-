"""Plan public-document acquisition for v1 core evidence gaps."""

from __future__ import annotations

import csv
import re
from collections import Counter
from pathlib import Path
from typing import Any

from src.reviewer.award_history_features import default_raw_files, iter_csv_rows, row_piid
from src.reviewer.latent_signal_extractors import clean_text, parse_amount
from src.reviewer.procurement_forecast_ingest import FORECAST_TARGET_FIELDS, build_forecast_targets
from src.reviewer.regulated_registry_fetch_plan import REGULATED_REGISTRY_TARGET_FIELDS, build_regulated_registry_targets
from src.reviewer.sam_notice_fetcher import SAM_ATTACHMENT_FIELDS, SAM_NOTICE_FIELDS, build_sam_notice_targets
from src.reviewer.state_entity_fetch_plan import STATE_ENTITY_TARGET_FIELDS, build_state_entity_targets


DOCUMENT_ACQUISITION_FIELDS = [
    "candidate_id",
    "PIID",
    "entity",
    "amount",
    "priority",
    "acquisition_priority_score",
    "acquisition_priority_rank",
    "acquisition_priority_reasons",
    "deprioritization_reasons",
    "cluster_id",
    "regulated_category_confidence",
    "registry_check_required",
    "registry_check_reason",
    "suppressor_flags",
    "selected_for_manual_collection",
    "evidence_gap",
    "collection_goal",
    "recommended_download_path",
    "reason",
]

REQUIRED_PUBLIC_DOCUMENT_DIRS = [
    "data/public_documents/sam_notices/",
    "data/public_documents/justifications/",
    "data/public_documents/forecasts/",
    "data/public_documents/state_entities/",
    "data/public_documents/regulated_registries/",
    "data/public_documents/other/",
]


def run_acquisition_plan(
    core_queue: Path,
    output_dir: Path,
    *,
    raw_dir: Path | None = None,
    diagnostic_path: Path | None = None,
    top_n: int = 250,
    include_benign: bool = False,
) -> dict[str, Any]:
    queue_rows = read_csv(core_queue)
    diagnostic_text = diagnostic_path.read_text(encoding="utf-8") if diagnostic_path and diagnostic_path.exists() else ""
    raw_rows = load_raw_rows(raw_dir) if raw_dir else []
    scored_all = score_acquisition_candidates(enrich_candidates(queue_rows, raw_rows), include_benign=include_benign)
    candidates = select_candidates(scored_all, top_n)
    sam_rows, attachment_rows = build_sam_notice_targets(candidates)
    forecast_rows = build_forecast_targets(candidates)
    state_rows = build_state_entity_targets(candidates)
    registry_rows = build_regulated_registry_targets(candidates)
    plan_rows = build_document_acquisition_plan(candidates, registry_rows)
    output_dir.mkdir(parents=True, exist_ok=True)
    write_csv(output_dir / "document_acquisition_plan.csv", plan_rows, DOCUMENT_ACQUISITION_FIELDS)
    write_csv(output_dir / "sam_notice_candidates.csv", sam_rows, SAM_NOTICE_FIELDS)
    write_csv(output_dir / "sam_attachment_manifest.csv", attachment_rows, SAM_ATTACHMENT_FIELDS)
    write_csv(output_dir / "procurement_forecast_targets.csv", forecast_rows, FORECAST_TARGET_FIELDS)
    write_csv(output_dir / "state_entity_targets.csv", state_rows, STATE_ENTITY_TARGET_FIELDS)
    write_csv(output_dir / "regulated_registry_targets.csv", registry_rows, REGULATED_REGISTRY_TARGET_FIELDS)
    write_manual_tasks(output_dir / "manual_collection_tasks.md", candidates, registry_rows)
    summary = build_summary(candidates, plan_rows, forecast_rows, state_rows, registry_rows, diagnostic_text, scored_all)
    write_summary(output_dir / "acquisition_summary.md", summary)
    return summary


def read_csv(path: Path) -> list[dict[str, Any]]:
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


def load_raw_rows(raw_dir: Path | None) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if not raw_dir or not raw_dir.exists():
        return rows
    for path in default_raw_files(raw_dir):
        rows.extend(iter_csv_rows(path))
    return rows


def enrich_candidates(queue_rows: list[dict[str, Any]], raw_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    raw_by_piid = {clean_text(row_piid(row)).upper(): row for row in raw_rows if clean_text(row_piid(row))}
    enriched: list[dict[str, Any]] = []
    for row in queue_rows:
        piid = clean_text(row.get("PIID") or row.get("piid")).upper()
        merged = dict(raw_by_piid.get(piid, {}))
        merged.update({key: value for key, value in row.items() if clean_text(value)})
        if "piid" not in merged and row.get("PIID"):
            merged["piid"] = row.get("PIID")
        enriched.append(merged)
    return enriched


def score_acquisition_candidates(candidates: list[dict[str, Any]], *, include_benign: bool = False) -> list[dict[str, Any]]:
    scored = [annotate_candidate(row, include_benign=include_benign) for row in candidates]
    return sorted(scored, key=priority_sort_key)


def select_candidates(candidates: list[dict[str, Any]], top_n: int) -> list[dict[str, Any]]:
    eligible = [row for row in candidates if row.get("_excluded") != "yes"]
    deduped: list[dict[str, Any]] = []
    seen_clusters: set[str] = set()
    for row in eligible:
        cluster = clean_text(row.get("cluster_id"))
        if cluster in seen_clusters:
            continue
        seen_clusters.add(cluster)
        deduped.append(row)
    ranked = diversify_top_targets(deduped)
    selected = sorted(ranked[:top_n], key=priority_sort_key)
    for idx, row in enumerate(selected, start=1):
        row["acquisition_priority_rank"] = str(idx)
        row["selected_for_manual_collection"] = "yes"
    return selected


def priority_sort_key(row: dict[str, Any]) -> tuple[int, int, str]:
    return (-_int(row.get("acquisition_priority_score")), -_int(row.get("raw_signal_score")), clean_text(row.get("entity")))


def annotate_candidate(candidate: dict[str, Any], *, include_benign: bool = False) -> dict[str, Any]:
    row = dict(candidate)
    score, reasons, deprioritizers = acquisition_priority(candidate)
    registry_profile = regulated_registry_profile(candidate)
    suppressors = suppressor_flags(candidate)
    row["acquisition_priority_score"] = str(max(score, 0))
    row["acquisition_priority_reasons"] = "; ".join(reasons)
    row["deprioritization_reasons"] = "; ".join(deprioritizers)
    row["cluster_id"] = cluster_id(candidate)
    row["regulated_category_confidence"] = registry_profile["regulated_category_confidence"]
    row["registry_check_required"] = "yes" if registry_profile["registry_check_required"] else "no"
    row["registry_check_reason"] = registry_profile["registry_check_reason"]
    row["suppressor_flags"] = "; ".join(name for name, enabled in suppressors.items() if enabled)
    row["priority"] = priority_label_from_score(max(score, 0))
    row["acquisition_priority_rank"] = ""
    row["selected_for_manual_collection"] = "no"
    route = clean_text(candidate.get("final_route"))
    if route == "benign_explanation_confirmed" and not include_benign:
        row["_excluded"] = "yes"
        row["_excluded_reason"] = "benign_explanation_confirmed"
    elif is_price_only(candidate):
        row["_excluded"] = "yes"
        row["_excluded_reason"] = "price_only"
    else:
        row["_excluded"] = "no"
        row["_excluded_reason"] = ""
    return row


def acquisition_priority(candidate: dict[str, Any]) -> tuple[int, list[str], list[str]]:
    text = candidate_text(candidate)
    amount = parse_amount(candidate.get("amount_at_issue"))
    scope = award_history_scope(candidate)
    full_history_checked = scope == "full_usaspending_entity_history"
    registry_profile = regulated_registry_profile(candidate)
    suppressors = suppressor_flags(candidate)
    true_contradiction = has_true_contradiction_signal(candidate)
    score = 0
    reasons: list[str] = []
    deprioritizers: list[str] = []

    def add(points: int, label: str, condition: bool) -> None:
        nonlocal score
        if condition:
            score += points
            reasons.append(f"+{points} {label}")

    def subtract(points: int, label: str, condition: bool) -> None:
        nonlocal score
        if condition:
            score -= points
            deprioritizers.append(f"-{points} {label}")

    possible_first_federal = possible_first_federal_unverified(candidate, text)
    possible_first_dhs = possible_first_dhs_unverified(candidate, text)
    first_seen_loaded = first_seen_loaded_only(candidate, text)
    if full_history_checked:
        add(30, "confirmed first federal prime contract over $25M", amount >= 25_000_000 and confirmed_first_federal(candidate, text))
        add(25, "confirmed first federal prime contract over $10M", amount >= 10_000_000 and confirmed_first_federal(candidate, text))
        add(20, "confirmed first DHS award over $10M", amount >= 10_000_000 and confirmed_first_dhs(candidate, text))
    else:
        add(8, "possible first in loaded data over $10M; full federal history not checked", amount >= 10_000_000 and possible_first_federal)
        add(8, "possible first DHS in loaded data over $10M; full federal history not checked", amount >= 10_000_000 and possible_first_dhs)
        add(5, "first seen in loaded data only", first_seen_loaded)
        add(5, "no prior awards in loaded data only", no_prior_loaded_awards(candidate, text))
    add(15, "first award in NAICS/PSC over $10M", amount >= 10_000_000 and "first award in naics/psc" in text)
    add(15, "current award is 10x prior max", "10x prior max" in text)
    add(20, "current award is 100x prior max", "100x prior max" in text)
    add(15, "entity formed under 180 days before award", "formed under 180" in text or "under-180-day" in text)
    add(20, "entity formed under 90 days before award", "formed under 90" in text)

    add(25, "sole-source/no-bid/one-offer/other than full and open competition", any(term in text for term in ("sole-source", "sole source", "no-bid", "one-offer", "not competed", "only one source", "limited competition")))
    add(20, "limited competition plus high-value award", amount >= 10_000_000 and "limited competition" in text)
    add(20, "unusual and compelling urgency indicator", "unusual and compelling" in text or "urgency" in text or "emergency" in text)
    add(20, "letter contract indicator", "letter contract" in text or "letter-contract" in text or "undefinitized" in text)
    add(20, "ratification indicator", "ratification" in text)
    add(20, "modification growth over 2x", "modification growth" in text or "2x" in text)
    add(30, "modification growth over 5x", "5x" in text or "10x prior max" in text or "100x prior max" in text)

    add(30, "possible J&A/justification needed", clean_text(candidate.get("final_route")) != "benign_explanation_confirmed")
    add(25, "likely SAM notice or attachment exists", bool(clean_text(candidate.get("PIID") or candidate.get("piid"))))
    add(25, "forecast/RFI comparison likely useful", amount >= 10_000_000 or any(term in text for term in ("forecast", "rfi", "sources sought", "new requirement", "no incumbent", "sole-source", "no-bid")))
    add(25, "possible load-bearing prior-experience claim", any(term in text for term in ("j&a claims prior", "j&a prior", "prior experience", "prior-performance claim", "same-service performance claim", "load-bearing prior")))
    add(25, "possible incumbent/no-incumbent contradiction", any(term in text for term in ("incumbent", "new requirement", "no incumbent")))
    add(20, "possible alternate-source/RFI contradiction", any(term in text for term in ("alternate source", "rfi", "sources sought", "only one source")))

    regulated = registry_profile["service_category"]
    add(25, "regulated service where registry/license may matter", bool(regulated) and registry_profile["registry_check_required"])
    add(20, "high-complexity service with weak public capability evidence", "weak capability" in text or "unresolved registry" in text or "no source-backed benign explanation" in text)
    add(20, f"{regulated} category", bool(regulated) and registry_profile["regulated_category_confidence"] in {"high", "medium"})
    add(15, "missing regulated registry evidence", registry_profile["registry_check_required"] and "strong public capability marker" not in text)

    add(20, "missing state/SAM/entity evidence", "state/sam/entity evidence" in text or possible_first_federal or "sam registration" in text)
    add(20, "possible entity type mismatch", "sam/state" in text or "entity representation" in text or "type mismatch" in text)
    add(20, "possible inactive/revoked/new registration issue", any(term in text for term in ("inactive", "revoked", "new registration", "sam registration under")))
    add(15, "residential/CMRA/virtual address indicator", any(term in text for term in ("residential", "cmra", "virtual address", "mailbox")))

    add(25, "large subaward or workshare mismatch", any(term in text for term in ("large subaward", "workshare", "pass-through", "subcontracting mismatch")))
    add(20, "subaward amount high relative to prime", "subaward amount high" in text or "relative to prime" in text)
    add(20, "prime thin capability but subawardee appears core-capable", "prime thin capability" in text or "subawardee appears core-capable" in text)
    add(15, "shared address/officer/agent/phone/email potential", any(term in text for term in ("shared address", "shared officer", "shared agent", "shared phone", "shared email")))

    subtract(40, "strong benign explanation already confirmed", clean_text(candidate.get("final_route")) == "benign_explanation_confirmed" or "strong benign" in text)
    subtract(60, "obvious large integrator/incumbent without true contradiction source", suppressors["obvious_large_integrator_or_incumbent"] and not true_contradiction)
    subtract(60, "large health IT/federal-services incumbent without true contradiction source", suppressors["large_health_it_or_federal_services_incumbent"] and not true_contradiction)
    subtract(60, "major defense/federal contractor without true contradiction source", suppressors["major_defense_or_federal_contractor"] and not true_contradiction)
    subtract(70, "utility/public service provider without non-utility-scope contradiction", suppressors["utility_or_public_service_provider"] and not non_utility_scope_contradiction(candidate))
    subtract(50, "public authority/government-related entity without contradiction source", suppressors["public_authority_or_government_related_entity"] and not true_contradiction)
    subtract(50, "AbilityOne/source-provider style entity without statutory-source mismatch signal", suppressors["abilityone_or_sourceamerica_style_provider"] and "abilityone" not in text and "statutory-source mismatch" not in text)
    subtract(25, "JV/mentor-protege capability possible without missing or contradictory JV records", suppressors["JV_or_mentor_protege_capability_possible"] and not any(term in text for term in ("jv records missing", "joint venture records missing", "jv contradiction", "mentor-protege mismatch")))
    subtract(25, "parent or affiliate capability possible without contradiction source", suppressors["parent_or_affiliate_capability_possible"] and not true_contradiction)
    subtract(40, "many prior loaded awards in same scope", many_prior_loaded_awards_same_scope(candidate, text))
    subtract(60, "major incumbent name plus no contradiction source", suppressors["entity_name_indicates_major_incumbent"] and not true_contradiction)
    subtract(40, "obvious large incumbent with extensive similar federal history", "incumbent" in text and any(term in text for term in ("many prior", "prior dhs same-service", "extensive similar")))
    subtract(30, "public authority/utility/obvious public entity explanation", any(term in text for term in ("public authority", "utility", "state agency", "municipal")))
    subtract(30, "price-only outlier with no other factor", is_price_only(candidate))
    subtract(20, "company has many prior same-NAICS/PSC DHS awards", "many prior similar naics/psc" in text or "prior dhs same-service" in text)
    subtract(10, "only generic absence/no website/thin footprint", is_generic_absence_only(candidate))
    return score, reasons, deprioritizers


def award_history_scope(candidate: dict[str, Any]) -> str:
    return clean_text(candidate.get("award_history_scope")) or "loaded_dataset_only"


def confirmed_first_federal(candidate: dict[str, Any], text: str) -> bool:
    return (
        clean_text(candidate.get("first_federal_claim_confidence")) == "high"
        or clean_text(candidate.get("is_first_federal_award")).lower() == "yes"
        or clean_text(candidate.get("no_prior_awards_in_loaded_data")).lower() == "yes"
        or "first-ever federal prime" in text
    )


def confirmed_first_dhs(candidate: dict[str, Any], text: str) -> bool:
    return (
        clean_text(candidate.get("first_federal_claim_confidence")) == "high"
        or clean_text(candidate.get("is_first_DHS_award")).lower() == "yes"
        or clean_text(candidate.get("no_prior_DHS_awards_in_loaded_data")).lower() == "yes"
        or "first-ever dhs" in text
        or "first dhs" in text
    )


def possible_first_federal_unverified(candidate: dict[str, Any], text: str) -> bool:
    return (
        clean_text(candidate.get("possible_first_federal_award_unverified")).lower() == "yes"
        or clean_text(candidate.get("is_first_federal_award")).lower() == "yes"
        or clean_text(candidate.get("no_prior_awards_in_loaded_data")).lower() == "yes"
        or "first-ever federal prime" in text
    )


def possible_first_dhs_unverified(candidate: dict[str, Any], text: str) -> bool:
    return (
        clean_text(candidate.get("possible_first_DHS_award_unverified")).lower() == "yes"
        or clean_text(candidate.get("is_first_DHS_award")).lower() == "yes"
        or clean_text(candidate.get("no_prior_DHS_awards_in_loaded_data")).lower() == "yes"
        or "first-ever dhs" in text
        or "first dhs" in text
    )


def first_seen_loaded_only(candidate: dict[str, Any], text: str) -> bool:
    return clean_text(candidate.get("first_seen_in_loaded_data")).lower() == "yes" or "first seen in loaded data" in text


def no_prior_loaded_awards(candidate: dict[str, Any], text: str) -> bool:
    return clean_text(candidate.get("no_prior_awards_in_loaded_data")).lower() == "yes" or "no prior awards in loaded data" in text


def suppressor_flags(candidate: dict[str, Any]) -> dict[str, bool]:
    name = clean_text(candidate.get("entity") or candidate.get("recipient_or_prime")).upper()
    text = candidate_text(candidate).upper()
    combined = f"{name} {text}"
    large_integrators = (
        "ACCENTURE",
        "GENERAL DYNAMICS",
        "GDIT",
        "LEIDOS",
        "ACUITY",
        "AMENTUM",
        "BOOZ ALLEN",
        "CACI",
        "SAIC",
        "PERATON",
        "IBM",
        "PERSPECTA",
        "GOOGLE",
        "MICROSOFT",
        "AMAZON",
        "AWS",
        "ORACLE",
        "SALESFORCE",
        "PALANTIR",
    )
    utilities = ("POWER COMPANY", "GAS & ELECTRIC", "ELECTRIC COMPANY", "WATER AUTHORITY", "TRANSIT AUTHORITY")
    public_authorities = ("PUBLIC AUTHORITY", "PORT AUTHORITY", "AIRPORT AUTHORITY", "TRANSIT AUTHORITY", "WATER AUTHORITY", "STATE OF ", "CITY OF ", "COUNTY OF ")
    abilityone = (
        "PROFESSIONAL CONTRACT SERVICES",
        "SERVICESOURCE",
        "CW RESOURCES",
        "TRAINING REHABILITATION",
        "TRAINING, REHABILITATION",
        "ACHIEVE HUMAN SERVICES",
    )
    health_it_incumbents = ("ACCENTURE FEDERAL", "ACENTRA", "MAXIMUS", "CACI", "LEIDOS", "BOOZ ALLEN", "PERSPECTA")
    major_defense = ("GENERAL DYNAMICS", "NORTHROP", "LOCKHEED", "RAYTHEON", "RTX", "L3HARRIS", "BOEING", "BAE SYSTEMS", "SIKORSKY", "TEXTRON", "HUNTINGTON INGALLS", "GENERAL ATOMICS")
    jv_terms = (" JV", "J.V.", "JOINT VENTURE", "MENTOR-PROTEGE", "MENTOR PROTEGE")
    parent_terms = ("PARENT CAPABILITY", "AFFILIATE CAPABILITY", "SUBSIDIARY OF", "OWNED BY", "MEMBER COMPANY")
    incumbent = any(term in combined for term in large_integrators) or "INCUMBENT" in text
    return {
        "obvious_large_integrator_or_incumbent": incumbent,
        "utility_or_public_service_provider": any(term in combined for term in utilities),
        "public_authority_or_government_related_entity": any(term in combined for term in public_authorities),
        "abilityone_or_sourceamerica_style_provider": any(term in combined for term in abilityone) or "SOURCEAMERICA" in combined or "ABILITYONE" in combined,
        "large_health_it_or_federal_services_incumbent": any(term in combined for term in health_it_incumbents),
        "major_defense_or_federal_contractor": any(term in combined for term in major_defense),
        "JV_or_mentor_protege_capability_possible": any(term in combined for term in jv_terms),
        "parent_or_affiliate_capability_possible": any(term in combined for term in parent_terms),
        "entity_name_indicates_major_incumbent": any(term in combined for term in large_integrators + major_defense),
    }


def has_true_contradiction_signal(candidate: dict[str, Any]) -> bool:
    text = candidate_text(candidate)
    terms = (
        "official-document contradiction",
        "public-record contradiction",
        "contradiction row",
        "j&a claim contradicted",
        "j&a claims vendor previously performed",
        "forecast says new requirement",
        "no contract",
        "incumbent/no-incumbent contradiction",
        "alternate-source/rfi contradiction",
        "sam/state",
        "entity representation",
        "type mismatch",
        "regulated capability gap",
        "registry missing",
        "letter contract exceeds",
        "definitization deadline",
        "ratification overlap",
        "pass-through",
        "subcontracting mismatch",
        "workshare mismatch",
    )
    return any(term in text for term in terms)


def non_utility_scope_contradiction(candidate: dict[str, Any]) -> bool:
    text = candidate_text(candidate)
    if not has_true_contradiction_signal(candidate):
        return False
    return any(term in text for term in ("non-utility", "j&a", "forecast", "sam/state", "regulated", "pass-through", "letter contract", "ratification"))


def many_prior_loaded_awards_same_scope(candidate: dict[str, Any], text: str) -> bool:
    return (
        _int(candidate.get("prior_same_naics_count")) >= 5
        or _int(candidate.get("prior_same_psc_count")) >= 5
        or "many prior loaded awards same scope" in text
        or "many prior similar naics/psc" in text
        or "prior dhs same-service" in text
    )


def regulated_registry_profile(candidate: dict[str, Any]) -> dict[str, Any]:
    text = candidate_text(candidate)
    amount = parse_amount(candidate.get("amount_at_issue"))
    category = service_category_text(text)
    high_confidence_terms = {
        "health/medical/pharmacy/PBM": ("pharmacy benefit", "pbm", "medical staffing", "clinical", "physician", "nurse", "healthcare staffing"),
        "security/protective services": ("armed guard", "protective services", "security guard", "state security license"),
        "aviation": ("faa", "aviation", "aircraft", "flight operations"),
        "maritime": ("maritime", "vessel", "boat", "uscg"),
        "construction": ("contractor license", "bonding", "construction license", "licensed electrician", "licensed contractor"),
        "cyber/software": ("fedramp", "cmmc", "cyber", "cloud authorization"),
    }
    regulated_high_complexity = category in {"health/medical/pharmacy/PBM", "security/protective services", "aviation", "maritime"}
    explicit_marker = bool(category and any(term in text for term in high_confidence_terms.get(category, ())))
    construction_special = category == "construction" and (
        explicit_marker
        or ("protective" in text or "security" in text or "medical" in text or "pharmacy" in text)
        or (amount >= 10_000_000 and any(term in text for term in ("no-bid", "sole-source", "one-offer", "limited competition")) and possible_first_federal_unverified(candidate, text))
    )
    registry_required = bool(
        category
        and (
            regulated_high_complexity
            or explicit_marker
            or construction_special
            or "registry missing" in text
            or "license missing" in text
            or "unresolved registry" in text
        )
    )
    if not category:
        confidence = "low"
        reason = "No regulated-service category detected from available text."
    elif category == "construction" and not registry_required:
        confidence = "low"
        reason = "Construction-like text is present, but no license/registry marker or high-confidence regulated-service context is available."
    elif explicit_marker or regulated_high_complexity:
        confidence = "high"
        reason = f"{category} public license/registry markers may confirm capability context."
    else:
        confidence = "medium"
        reason = f"{category} registry check may be useful because high value/no-bid/freshness context is present."
    return {
        "service_category": category,
        "regulated_category_confidence": confidence,
        "registry_check_required": registry_required,
        "registry_check_reason": reason,
    }


def build_document_acquisition_plan(candidates: list[dict[str, Any]], registry_rows: list[dict[str, str]]) -> list[dict[str, str]]:
    registry_ids = {row["candidate_id"] for row in registry_rows}
    rows: list[dict[str, str]] = []
    for candidate in candidates:
        priority = priority_label(candidate)
        base = {
            "candidate_id": clean_text(candidate.get("candidate_id")),
            "PIID": clean_text(candidate.get("PIID") or candidate.get("piid")),
            "entity": clean_text(candidate.get("entity") or candidate.get("recipient_or_prime")),
            "amount": clean_text(candidate.get("amount_at_issue")),
            "priority": priority,
            "acquisition_priority_score": clean_text(candidate.get("acquisition_priority_score")),
            "acquisition_priority_rank": clean_text(candidate.get("acquisition_priority_rank")),
            "acquisition_priority_reasons": clean_text(candidate.get("acquisition_priority_reasons")),
            "deprioritization_reasons": clean_text(candidate.get("deprioritization_reasons")),
            "cluster_id": clean_text(candidate.get("cluster_id")),
            "regulated_category_confidence": clean_text(candidate.get("regulated_category_confidence")),
            "registry_check_required": clean_text(candidate.get("registry_check_required")),
            "registry_check_reason": clean_text(candidate.get("registry_check_reason")),
            "suppressor_flags": clean_text(candidate.get("suppressor_flags")),
            "selected_for_manual_collection": clean_text(candidate.get("selected_for_manual_collection")),
        }
        rows.extend(
            [
                {**base, "evidence_gap": "J&A/justification", "collection_goal": "Collect SAM notice page and J&A/justification attachment tied to PIID.", "recommended_download_path": "data/public_documents/justifications/", "reason": "Needed to extract load-bearing claims."},
                {**base, "evidence_gap": "procurement forecast", "collection_goal": "Collect DHS forecast/RFI/sources-sought records around award date.", "recommended_download_path": "data/public_documents/forecasts/", "reason": "Needed to test new requirement, incumbent, follow-on, and alternate-source claims."},
                {**base, "evidence_gap": "state/SAM/entity", "collection_goal": "Collect SAM entity profile and state registry page.", "recommended_download_path": "data/public_documents/state_entities/", "reason": "Needed to confirm entity type, formation, standing, and address context."},
            ]
        )
        if base["candidate_id"] in registry_ids:
            rows.append({**base, "evidence_gap": "regulated registry", "collection_goal": "Collect applicable public license/registry/capability page.", "recommended_download_path": "data/public_documents/regulated_registries/", "reason": "Needed to test regulated-service capability evidence."})
    return rows


def priority_label(candidate: dict[str, Any]) -> str:
    return clean_text(candidate.get("priority")) or priority_label_from_score(_int(candidate.get("acquisition_priority_score")))


def priority_label_from_score(score: int) -> str:
    if score >= 150:
        return "priority_1"
    if score >= 80:
        return "priority_2"
    return "priority_3"


def write_manual_tasks(path: Path, candidates: list[dict[str, Any]], registry_rows: list[dict[str, str]]) -> None:
    registry_by_id = {row["candidate_id"]: row for row in registry_rows}
    grouped: dict[str, list[dict[str, Any]]] = {"priority_1": [], "priority_2": [], "priority_3": []}
    for candidate in candidates:
        grouped[priority_label(candidate)].append(candidate)
    lines = [
        "# Manual Public-Document Collection Tasks",
        "",
        "Public-source procurement-integrity triage only. Collect source documents; do not treat missing evidence alone as concern evidence.",
        "",
        "Save collected files under `data/public_documents/` using the listed folders so the core pipeline auto-ingests them on the next run.",
    ]
    for priority, title in (("priority_1", "Priority 1"), ("priority_2", "Priority 2"), ("priority_3", "Priority 3")):
        lines.extend(["", f"## {title}", ""])
        if not grouped[priority]:
            lines.append("- No candidates in this priority band.")
            continue
        for candidate in sorted(grouped[priority], key=priority_sort_key)[:25]:
            cid = clean_text(candidate.get("candidate_id"))
            piid = clean_text(candidate.get("PIID") or candidate.get("piid"))
            entity = clean_text(candidate.get("entity") or candidate.get("recipient_or_prime"))
            registry = registry_by_id.get(cid, {})
            lines.extend(
                [
                    f"### Rank {candidate.get('acquisition_priority_rank')}: {entity} / {piid}",
                    f"- Acquisition priority score: {candidate.get('acquisition_priority_score')}",
                    f"- Why this is high value: {candidate.get('acquisition_priority_reasons') or 'No scored priority reason.'}",
                    f"- Deprioritizers: {candidate.get('deprioritization_reasons') or 'none'}",
                    f"- Collect SAM notice page and attachments/J&A PDF; save to `data/public_documents/sam_notices/` or `data/public_documents/justifications/`.",
                    "- Collect procurement forecast, RFI, sources-sought, award notice, and amendment pages; save to `data/public_documents/forecasts/`.",
                    "- Collect state registry page and SAM entity profile; save to `data/public_documents/state_entities/`.",
                    f"- Collect regulated registry page: {registry.get('registry_urls_or_manual_tasks') or 'only if service category requires it'}; save to `data/public_documents/regulated_registries/`.",
                    "- Record evidence URL in the filename or adjacent note file where possible.",
                    "",
                ]
            )
    path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")


def build_summary(
    candidates: list[dict[str, Any]],
    plan_rows: list[dict[str, str]],
    forecast_rows: list[dict[str, str]],
    state_rows: list[dict[str, str]],
    registry_rows: list[dict[str, str]],
    diagnostic_text: str = "",
    all_scored: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    priorities = Counter(priority_label(row) for row in candidates)
    top_targets = candidates[:25]
    all_rows = all_scored or candidates
    gap_counts = Counter(row["evidence_gap"] for row in plan_rows)
    best_gap = gap_counts.most_common(1)[0][0] if gap_counts else "J&A/justification"
    reason_counts = Counter(reason_label(piece) for row in candidates for piece in clean_text(row.get("acquisition_priority_reasons")).split("; ") if piece)
    scores = [_int(row.get("acquisition_priority_score")) for row in candidates]
    quality = top25_quality_counts(top_targets)
    return {
        "candidate_count": len(candidates),
        "ja_needed": gap_counts["J&A/justification"],
        "forecast_needed": len(forecast_rows),
        "state_needed": len(state_rows),
        "registry_needed": len(registry_rows),
        "priority_counts": dict(priorities),
        "top_targets": top_targets,
        "most_improving_evidence_type": best_gap,
        "diagnostic_excerpt": diagnostic_excerpt(diagnostic_text),
        "score_distribution": score_distribution(scores),
        "reason_counts": reason_counts,
        "excluded_benign_count": sum(1 for row in all_rows if row.get("_excluded_reason") == "benign_explanation_confirmed"),
        "excluded_price_only_count": sum(1 for row in all_rows if row.get("_excluded_reason") == "price_only"),
        "alphabetical_warning": appears_alphabetical(top_targets),
        "top25_quality": quality,
        "ranking_quality_warning": ranking_quality_warning(quality, len(top_targets)),
        "next_command": "python3 workflows/run_core_procurement_integrity_pipeline.py --raw-dir data/raw --output-dir outputs/core_review --min-amount 1000000 --top-n 50",
    }


def write_summary(path: Path, summary: dict[str, Any]) -> None:
    lines = [
        "# Public Document Acquisition Summary",
        "",
        "Public-source DHS procurement-integrity triage only. This plan fills evidence gaps; it does not promote candidates without source-backed contradictions.",
        "",
        f"- Candidates planned: {summary['candidate_count']}",
        f"- Need J&A/justification acquisition: {summary['ja_needed']}",
        f"- Need forecast acquisition: {summary['forecast_needed']}",
        f"- Need state/SAM/entity evidence: {summary['state_needed']}",
        f"- Need regulated registry evidence: {summary['registry_needed']}",
        f"- Evidence type likely to most improve promotion potential: {summary['most_improving_evidence_type']}",
        f"- Excluded as benign/source-backed explanation: {summary['excluded_benign_count']}",
        f"- Excluded as price-only without another high-signal factor: {summary['excluded_price_only_count']}",
        f"- Warning if top targets appear alphabetically sorted: {summary['alphabetical_warning']}",
        f"- Ranking quality warning: {summary['ranking_quality_warning']}",
        "",
        "## Score Distribution",
        "",
    ]
    lines.extend(f"- {key}: {value}" for key, value in summary["score_distribution"].items())
    lines.extend(
        [
            "",
            "## Count By Priority Reason",
            "",
        ]
    )
    for reason, count in summary["reason_counts"].most_common(20):
        lines.append(f"- {reason}: {count}")
    quality = summary["top25_quality"]
    lines.extend(
        [
            "",
            "## Top 25 Quality Checks",
            "",
            f"- Obvious incumbents/integrators in top 25: {quality['obvious_incumbents']}",
            f"- Utilities/public authorities in top 25: {quality['utilities_or_public_authorities']}",
            f"- Unverified first-federal/DHS claims in top 25: {quality['unverified_first_federal_claims']}",
            f"- Top 25 with no true contradiction potential: {quality['no_true_contradiction_potential']}",
            f"- Top 25 with actual J&A/forecast/registry/state/SAM acquisition value: {quality['actual_acquisition_value']}",
        ]
    )
    if summary["ranking_quality_warning"] != "no":
        lines.append("- WARNING: Acquisition ranking still over-prioritizes low-yield entities.")
    lines.extend(
        [
            "",
            "## Source Diagnostic",
            "",
            summary["diagnostic_excerpt"] or "No no-promotion diagnostic was supplied.",
            "",
            "## Local Re-Ingestion Path",
            "",
        ]
    )
    lines.extend(f"- `{path}`" for path in REQUIRED_PUBLIC_DOCUMENT_DIRS)
    lines.extend(["", "## Top 25 Manual Collection Targets", ""])
    for idx, row in enumerate(summary["top_targets"], start=1):
        lines.append(f"- {idx}. {clean_text(row.get('entity'))} / {clean_text(row.get('PIID') or row.get('piid'))} / score {row.get('acquisition_priority_score')} / {clean_text(row.get('acquisition_priority_reasons'))} / deprioritizers: {clean_text(row.get('deprioritization_reasons')) or 'none'}")
    lines.extend(["", "## Recommended Next Command", "", f"```bash\n{summary['next_command']}\n```"])
    path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")


def top25_quality_counts(rows: list[dict[str, Any]]) -> dict[str, int]:
    return {
        "obvious_incumbents": sum(
            1
            for row in rows
            if suppressor_flags(row)["obvious_large_integrator_or_incumbent"]
            or suppressor_flags(row)["large_health_it_or_federal_services_incumbent"]
            or suppressor_flags(row)["major_defense_or_federal_contractor"]
            or suppressor_flags(row)["entity_name_indicates_major_incumbent"]
        ),
        "utilities_or_public_authorities": sum(1 for row in rows if suppressor_flags(row)["utility_or_public_service_provider"] or suppressor_flags(row)["public_authority_or_government_related_entity"]),
        "unverified_first_federal_claims": sum(1 for row in rows if "full federal history not checked" in clean_text(row.get("acquisition_priority_reasons")).lower() or "loaded data only" in clean_text(row.get("acquisition_priority_reasons")).lower()),
        "no_true_contradiction_potential": sum(1 for row in rows if not has_true_contradiction_signal(row)),
        "actual_acquisition_value": sum(1 for row in rows if actual_acquisition_value(row)),
    }


def ranking_quality_warning(quality: dict[str, int], total: int) -> str:
    if not total:
        return "no"
    low_yield = quality["obvious_incumbents"] + quality["utilities_or_public_authorities"]
    return "WARNING: Acquisition ranking still over-prioritizes low-yield entities." if low_yield / total > 0.30 else "no"


def actual_acquisition_value(row: dict[str, Any]) -> bool:
    text = candidate_text(row)
    reasons = clean_text(row.get("acquisition_priority_reasons")).lower()
    return any(term in f"{text} {reasons}" for term in ("j&a", "justification", "forecast", "rfi", "registry", "state/sam", "sam/entity", "entity type", "letter contract", "ratification", "pass-through", "subcontract"))


def diagnostic_excerpt(text: str) -> str:
    if not text:
        return ""
    lines = [line for line in text.splitlines() if line.startswith("- ")]
    return "\n".join(lines[:12])


def diversify_top_targets(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    sorted_rows = sorted(rows, key=priority_sort_key)
    selected: list[dict[str, Any]] = []
    selected_ids: set[str] = set()
    for category in ("freshness_no_bid", "regulated_service", "pass_through", "state_entity", "letter_ratification", "ja_forecast"):
        match = next(
            (
                row
                for row in sorted_rows
                if category in category_tags(row)
                and clean_text(row.get("candidate_id")) not in selected_ids
                and not low_yield_suppressed_without_contradiction(row)
            ),
            None,
        )
        if match:
            selected.append(match)
            selected_ids.add(clean_text(match.get("candidate_id")))
    for row in sorted_rows:
        cid = clean_text(row.get("candidate_id"))
        if cid in selected_ids:
            continue
        selected.append(row)
        selected_ids.add(cid)
    return selected


def low_yield_suppressed_without_contradiction(row: dict[str, Any]) -> bool:
    flags = suppressor_flags(row)
    return (
        flags["obvious_large_integrator_or_incumbent"]
        or flags["large_health_it_or_federal_services_incumbent"]
        or flags["major_defense_or_federal_contractor"]
        or flags["utility_or_public_service_provider"]
        or flags["public_authority_or_government_related_entity"]
        or flags["abilityone_or_sourceamerica_style_provider"]
        or flags["entity_name_indicates_major_incumbent"]
    ) and not has_true_contradiction_signal(row)


def category_tags(row: dict[str, Any]) -> set[str]:
    text = candidate_text(row)
    tags: set[str] = set()
    if (possible_first_federal_unverified(row, text) or confirmed_first_federal(row, text)) and any(term in text for term in ("no-bid", "sole-source", "one-offer", "limited competition")):
        tags.add("freshness_no_bid")
    if regulated_registry_profile(row)["registry_check_required"]:
        tags.add("regulated_service")
    if "pass-through" in text or "subcontract" in text or "workshare" in text:
        tags.add("pass_through")
    if "sam/state" in text or "entity representation" in text or "state/sam/entity" in text or "sam registration" in text:
        tags.add("state_entity")
    if "letter contract" in text or "letter-contract" in text or "ratification" in text:
        tags.add("letter_ratification")
    if any(term in text for term in ("j&a", "forecast", "rfi", "sources sought", "only one source", "incumbent")):
        tags.add("ja_forecast")
    return tags


def cluster_id(candidate: dict[str, Any]) -> str:
    pieces = [
        normalize_cluster_piece(candidate.get("entity") or candidate.get("recipient_or_prime")),
        normalize_cluster_piece(candidate.get("dhs_component") or candidate.get("awarding_sub_agency_name") or candidate.get("awarding_agency_name")),
        normalize_cluster_piece(candidate.get("naics") or candidate.get("naics_code")),
        normalize_cluster_piece(candidate.get("psc") or candidate.get("product_or_service_code")),
        normalize_cluster_piece(first_typology(candidate)),
    ]
    return "|".join(piece for piece in pieces if piece) or normalize_cluster_piece(candidate.get("PIID") or candidate.get("piid"))


def first_typology(candidate: dict[str, Any]) -> str:
    text = clean_text(candidate.get("primary_typology") or candidate.get("typologies"))
    if text:
        return text.split(";")[0].split(",")[0]
    return next(iter(category_tags(candidate)), "")


def normalize_cluster_piece(value: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "_", clean_text(value).lower()).strip("_")


def is_price_only(candidate: dict[str, Any]) -> bool:
    text = candidate_text(candidate)
    price = "price" in text or "outlier" in text
    high_signal = any(
        term in text
        for term in (
            "first-ever",
            "no-bid",
            "sole-source",
            "one-offer",
            "j&a",
            "justification",
            "regulated",
            "sam/state",
            "letter contract",
            "ratification",
            "pass-through",
            "subcontract",
            "forecast",
            "rfi",
        )
    )
    return price and not high_signal


def is_generic_absence_only(candidate: dict[str, Any]) -> bool:
    text = candidate_text(candidate)
    generic = any(term in text for term in ("no website", "thin footprint", "web absence", "generic absence"))
    return generic and not any(term in text for term in ("first-ever", "no-bid", "j&a", "sam/state", "regulated", "letter contract", "pass-through"))


def service_category_text(text: str) -> str:
    categories = {
        "health/medical/pharmacy/PBM": ("health", "medical", "pharmacy", "pbm", "clinical", "nurse", "physician"),
        "security/protective services": ("security", "protective", "guard"),
        "aviation": ("aviation", "aircraft", "flight", "faa"),
        "maritime": ("maritime", "boat", "vessel", "ship"),
        "construction": ("construction", "renovation", "roof", "electrical", "contractor license"),
        "cyber/software": ("cyber", "software", "cloud", "fedramp", "information technology"),
    }
    for category, terms in categories.items():
        if any(term in text for term in terms):
            return category
    return ""


def candidate_text(candidate: dict[str, Any]) -> str:
    keys = (
        "entity",
        "recipient_or_prime",
        "primary_signals",
        "benign_explanation_summary",
        "award_description",
        "description",
        "solicitation_procedures",
        "extent_competed",
        "concern_factors_json",
        "typologies",
        "primary_typology",
        "route_explanation",
        "gate_status",
        "award_history_scope",
        "first_federal_claim_confidence",
        "registry_check_reason",
    )
    return " ".join(clean_text(candidate.get(key)).lower() for key in keys)


def reason_label(piece: str) -> str:
    return re.sub(r"^[+-]\d+\s+", "", clean_text(piece))


def score_distribution(scores: list[int]) -> dict[str, int]:
    return {
        "200_plus": sum(1 for score in scores if score >= 200),
        "150_to_199": sum(1 for score in scores if 150 <= score < 200),
        "100_to_149": sum(1 for score in scores if 100 <= score < 150),
        "50_to_99": sum(1 for score in scores if 50 <= score < 100),
        "under_50": sum(1 for score in scores if score < 50),
    }


def appears_alphabetical(rows: list[dict[str, Any]]) -> str:
    names = [clean_text(row.get("entity")) for row in rows[:10]]
    return "yes" if len(names) >= 5 and names == sorted(names) else "no"


def _int(value: Any) -> int:
    try:
        return int(float(clean_text(value) or 0))
    except ValueError:
        return 0
