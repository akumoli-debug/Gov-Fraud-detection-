"""Create regulated-service registry acquisition targets."""

from __future__ import annotations

from typing import Any

from src.reviewer.latent_signal_extractors import clean_text, parse_amount
from src.reviewer.regulated_capability_checks import CATEGORY_RULES, service_category


REGULATED_REGISTRY_TARGET_FIELDS = [
    "candidate_id",
    "PIID",
    "entity",
    "service_category",
    "required_public_markers",
    "registry_urls_or_manual_tasks",
    "reason_this_registry_matters",
    "priority",
]

REGISTRY_TASKS = {
    "PBM / pharmacy benefit manager": "Check NCPDP listing, state PBM registry, BIN/PCN evidence, pharmacy network evidence.",
    "aviation": "Check FAA registry/certificate records and aviation past-performance evidence.",
    "maritime/boats": "Check OEM/manufacturer evidence and USCG/CBP award-history records.",
    "medical/health staffing": "Check state healthcare staffing licenses, NPI/CMS where applicable, and health staffing past performance.",
    "security guard/protective services": "Check state security/protective-services license records.",
    "construction": "Check state contractor license, bonding, and state registration records where applicable.",
    "IT/cyber/software": "Check FedRAMP/CMMC, contract vehicle, product, and public implementation evidence where applicable.",
}


def build_regulated_registry_targets(candidates: list[dict[str, Any]]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for candidate in candidates:
        if clean_text(candidate.get("registry_check_required")) and clean_text(candidate.get("registry_check_required")).lower() != "yes":
            continue
        category, markers = service_category(candidate)
        if category == "unclassified":
            category, markers = infer_from_text(candidate)
        annotated_reason = clean_text(candidate.get("registry_check_reason"))
        annotated_confidence = clean_text(candidate.get("regulated_category_confidence"))
        if category == "construction" and annotated_confidence == "low":
            continue
        if category == "unclassified":
            continue
        rows.append(
            {
                "candidate_id": clean_text(candidate.get("candidate_id")),
                "PIID": clean_text(candidate.get("PIID") or candidate.get("piid")),
                "entity": clean_text(candidate.get("entity") or candidate.get("recipient_or_prime")),
                "service_category": category,
                "required_public_markers": "; ".join(markers),
                "registry_urls_or_manual_tasks": REGISTRY_TASKS.get(category, "Manual regulated-service evidence lookup required."),
                "reason_this_registry_matters": annotated_reason or "Regulated/specialized service claims need source-backed capability evidence; absence alone is not concern evidence.",
                "priority": priority(candidate, category),
            }
        )
    return rows


def infer_from_text(candidate: dict[str, Any]) -> tuple[str, tuple[str, ...]]:
    text = " ".join(clean_text(candidate.get(key)).lower() for key in ("primary_signals", "award_description", "naics", "psc"))
    for category, terms, markers in CATEGORY_RULES:
        if any(term in text for term in terms):
            return category, markers
    return "unclassified", ()


def priority(candidate: dict[str, Any], category: str) -> str:
    amount = parse_amount(candidate.get("amount_at_issue"))
    text = clean_text(candidate.get("primary_signals")).lower()
    if amount >= 10_000_000 and ("first-ever" in text or "no-bid" in text or category != "IT/cyber/software"):
        return "priority_1"
    return "priority_2"
