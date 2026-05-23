"""Deeper public-source research planning for unresolved review candidates."""

from __future__ import annotations

import re
from typing import Any

from .models import ReviewCandidate


BASE_SOURCES = [
    "USASpending award page and downloadable transactions",
    "FPDS award notice and modification history",
    "SAM.gov registration and exclusions",
    "DHS OIG",
    "Oversight.gov",
    "GAO bid protests",
    "CourtListener / RECAP",
    "state business registry",
    "company website and capabilities",
    "archived website / Wayback",
    "local news and adverse media",
]

SMALL_BUSINESS_SOURCES = [
    "SBA DSBS or small business profile if relevant",
]

PARENT_PUBLIC_SOURCES = [
    "SEC or parent company filings if relevant",
    "LinkedIn/company officers where appropriate",
]

PARTS_CONTEXT_SOURCES = [
    "import/export or aircraft/source-controlled part context if PSC/NAICS suggests parts",
]

RISK_TERMS: list[tuple[str, str]] = [
    ("pass", "possible pass-through / excessive subcontracting"),
    ("subcontract", "possible subcontracting-plan issue"),
    ("invoice", "possible invoice or delivery mismatch"),
    ("delivery", "possible invoice or delivery mismatch"),
    ("source-controlled", "possible source-controlled part / traceability issue"),
    ("traceability", "possible source-controlled part / traceability issue"),
    ("set_aside", "possible set-aside or certification issue"),
    ("set-aside", "possible set-aside or certification issue"),
    ("certification", "possible set-aside or certification issue"),
    ("affiliate", "possible affiliation/control issue"),
    ("same_uei", "possible affiliation/control issue"),
    ("same prime", "possible affiliation/control issue"),
    ("price", "possible pricing/value mismatch"),
    ("value", "possible pricing/value mismatch"),
    ("nonconforming", "possible nonconforming goods/services issue"),
    ("limited", "possible limited-competition justification issue"),
    ("sole source", "possible limited-competition justification issue"),
    ("not competed", "possible limited-competition justification issue"),
    ("urgent", "possible disaster-response urgency/oversight gap"),
    ("disaster", "possible disaster-response urgency/oversight gap"),
    ("data quality", "source-system validation needed before interpretation"),
    ("data_quality", "source-system validation needed before interpretation"),
]


def _clean(value: Any) -> str:
    return str(value or "").strip()


def _split_values(value: Any) -> list[str]:
    text = _clean(value)
    if not text:
        return []
    return [part.strip() for part in re.split(r"[;,]\s*", text) if part.strip()]


def _quoted(value: str) -> str:
    return f'"{value}"'


def _unique(values: list[str], limit: int | None = None) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        clean = re.sub(r"\s+", " ", _clean(value))
        if not clean or clean in seen:
            continue
        seen.add(clean)
        result.append(clean)
        if limit and len(result) >= limit:
            break
    return result


def _field_values(rc: ReviewCandidate, names: list[str]) -> list[str]:
    values: list[str] = []
    lower_map = {str(key).lower(): key for key in (rc.raw or {})}
    for name in names:
        value = getattr(rc, name, "")
        if value:
            values.append(str(value))
        actual = lower_map.get(name.lower())
        if actual is not None and rc.raw.get(actual):
            values.append(str(rc.raw.get(actual)))
    return _unique(values)


def award_ids(rc: ReviewCandidate) -> list[str]:
    values = []
    values.extend(_split_values((rc.raw or {}).get("candidate_award_identifiers_used")))
    values.extend(_field_values(rc, ["award_id", "prime_award_unique_key", "contract_award_unique_key", "parent_award_id", "parent_award_piid"]))
    for record in rc.evidence_records or []:
        values.extend(_split_values(record.get("raw_reference")))
        values.extend(_split_values(record.get("query")))
    return _unique([v for v in values if len(v) >= 6], limit=8)


def cage_codes(rc: ReviewCandidate) -> list[str]:
    return _field_values(rc, ["cage_code", "prime_cage_code", "subawardee_cage_code", "recipient_cage_code"])


def naics_psc(rc: ReviewCandidate) -> list[str]:
    return _field_values(
        rc,
        [
            "naics_code",
            "naics_description",
            "prime_award_naics_code",
            "prime_award_naics_description",
            "psc_code",
            "psc_description",
            "product_or_service_code",
        ],
    )


def research_subjects(rc: ReviewCandidate) -> tuple[str, str]:
    prime = rc.prime_entity_name
    sub = rc.subawardee_entity_name or rc.entity_name
    if not prime and "->" in rc.entity_name:
        left, right = rc.entity_name.split("->", 1)
        prime = left.strip()
        sub = right.strip()
    return prime, sub


def unseen_risk_indicators(rc: ReviewCandidate) -> list[str]:
    text = " ".join(
        [
            rc.flag_groups_hit,
            rc.flags_fired,
            rc.why_flagged_plain_english,
            rc.unresolved_questions,
            rc.possible_innocent_explanations,
            " ".join(str(record.get(field, "")) for record in rc.evidence_records for field in ["title", "snippet", "note", "notes"]),
        ]
    ).lower()
    indicators: list[str] = []
    for term, indicator in RISK_TERMS:
        if term in text:
            indicators.append(indicator)
    return _unique(indicators)


def has_failed_source_lookup(rc: ReviewCandidate) -> bool:
    for record in rc.evidence_records or []:
        status = str(record.get("status") or "").lower()
        if any(token in status for token in ["error", "timeout", "503", "429"]):
            return True
    return False


def _research_reasons(rc: ReviewCandidate) -> list[str]:
    reasons: list[str] = []
    high_anomaly = (rc.anomaly_score if rc.anomaly_score <= 1 else rc.anomaly_score / 100) >= 0.5
    if high_anomaly and not rc.public_corroboration_supports_theory:
        reasons.append("high anomaly score with weak public corroboration")
    if has_failed_source_lookup(rc):
        reasons.append("one or more source lookups failed or returned transient errors")
    flags = " ".join([rc.flag_groups_hit, rc.flags_fired, rc.why_flagged_plain_english]).lower()
    if any(term in flags for term in ["limited", "sole source", "not competed", "urgent", "disaster"]):
        reasons.append("competition, urgency, or disaster-response signal")
    if any(term in flags for term in ["set_aside", "set-aside", "certification", "subcontracting"]):
        reasons.append("set-aside, certification, or subcontracting-plan signal")
    if "missing public web-presence" in rc.possible_innocent_explanations.lower() or "small/private" in rc.possible_innocent_explanations.lower():
        reasons.append("limited public footprint may mask relevant context")
    if unseen_risk_indicators(rc):
        reasons.append("non-obvious procurement research angles remain unresolved")
    if "data_quality" in flags or "data quality" in flags:
        reasons.append("data-quality warning requires source-system validation")
    return _unique(reasons)


def unresolved_research_gaps(rc: ReviewCandidate) -> list[str]:
    gaps: list[str] = []
    if not rc.public_corroboration_supports_theory:
        gaps.append("public corroboration does not yet support the anomaly theory")
    if not rc.public_record_contradiction_found:
        gaps.append("no public-record contradiction has been identified")
    if not rc.vendor_capability_mismatch:
        gaps.append("no public capability mismatch has been documented")
    if not rc.negative_searches_documented:
        gaps.append("negative searches have not been documented as completed")
    if rc.benign_explanation_supported:
        gaps.append("possible benign explanation remains supported and unresolved")
    if rc.amount_at_issue < rc.materiality_threshold:
        gaps.append("amount at issue is below the materiality threshold")
    if not rc.is_dhs_linked:
        gaps.append("DHS linkage is unresolved")
    return _unique(gaps)


def _needs_unresolved_high_materiality_research(rc: ReviewCandidate) -> bool:
    if not (rc.is_dhs_linked and rc.amount_at_issue >= rc.materiality_threshold >= 1_000_000):
        return False
    signal = (
        rc.anomaly_score >= 70
        or rc.high_suspicion_score >= 40
        or rc.ardent_style_stack_score >= 40
    )
    if not signal:
        return False
    missing_evidence_reasons = {
        "public_corroboration_does_not_support_theory",
        "no_public_record_contradiction",
        "no_capability_mismatch",
        "no_negative_searches_documented",
        "ardent_style_stack_score_below_threshold",
    }
    failures = set(rc.high_priority_gate_failure_reasons or [])
    return bool(failures & missing_evidence_reasons)


def generate_queries(rc: ReviewCandidate) -> list[str]:
    prime, sub = research_subjects(rc)
    awards = award_ids(rc)
    cages = cage_codes(rc)
    component = rc.dhs_component or "DHS"
    queries: list[str] = []

    if prime and sub and awards:
        queries.append(f"{_quoted(prime)} {_quoted(sub)} {_quoted(awards[0])}")
    if sub:
        queries.extend(
            [
                f"{_quoted(sub)} {_quoted('False Claims Act')}",
                f"{_quoted(sub)} debarment OR exclusion",
                f"{_quoted(sub)} {_quoted('DHS')} OR {_quoted('FEMA')} OR {_quoted('Coast Guard')}",
                f"{_quoted(sub)} {_quoted('bid protest')}",
                f"{_quoted(sub)} audit",
                f"{_quoted(sub)} OIG",
                f"{_quoted(sub)} nonconforming",
                f"{_quoted(sub)} traceability",
                f"{_quoted(sub)} {_quoted('small business')}",
                f"{_quoted(sub)} {_quoted('set-aside')}",
            ]
        )
    for cage in cages[:2]:
        if sub:
            queries.append(f"{_quoted(sub)} {_quoted(cage)}")
    for award in awards[:4]:
        queries.append(f"{_quoted(award)} subcontract")
        if sub:
            queries.append(f"{_quoted(award)} {_quoted(sub)}")
    if prime and sub:
        queries.extend(
            [
                f"{_quoted(prime)} {_quoted(sub)} {_quoted('mentor protege')}",
                f"{_quoted(prime)} {_quoted(sub)} {_quoted('joint venture')}",
                f"{_quoted(prime)} {_quoted(sub)} affiliate",
            ]
        )
    if sub and component:
        queries.append(f"{_quoted(sub)} {_quoted(component)}")
    for value in naics_psc(rc)[:2]:
        if sub:
            queries.append(f"{_quoted(sub)} {_quoted(value)}")
    return _unique(queries, limit=24)


def sources_to_check(rc: ReviewCandidate) -> list[str]:
    sources = list(BASE_SOURCES)
    flags = " ".join([rc.flag_groups_hit, rc.flags_fired, rc.why_flagged_plain_english]).lower()
    if any(term in flags for term in ["set_aside", "set-aside", "small business", "certification"]):
        sources.extend(SMALL_BUSINESS_SOURCES)
    if rc.prime_entity_name or rc.subawardee_entity_name:
        sources.extend(PARENT_PUBLIC_SOURCES)
    if any(term in flags for term in ["part", "aircraft", "source-controlled", "traceability", "nonconforming"]):
        sources.extend(PARTS_CONTEXT_SOURCES)
    return _unique(sources)


def apply_deeper_research(rc: ReviewCandidate) -> ReviewCandidate:
    reasons = _research_reasons(rc)
    gaps = unresolved_research_gaps(rc)
    needs_near_miss_research = _needs_unresolved_high_materiality_research(rc)
    if needs_near_miss_research:
        reasons.append("DHS high dollar materiality near-miss needs public research for contradiction, capability, and negative-search evidence gaps")
    rc.unseen_risk_indicators = unseen_risk_indicators(rc)
    rc.deeper_research_sources_to_check = sources_to_check(rc)
    rc.deeper_research_queries = generate_queries(rc)
    rc.unresolved_research_gaps = gaps
    rc.deeper_research_needed = needs_near_miss_research
    rc.deeper_research_reason = "; ".join(reasons) if needs_near_miss_research else ""
    if needs_near_miss_research and not rc.high_confidence_public_record_case:
        rc.recommended_review_label = "deeper_research_needed"
        rc.confidence_band = "medium" if rc.ardent_style_stack_score >= 40 else rc.confidence_band
    if rc.deeper_research_needed and (rc.is_dhs_linked or rc.amount_at_issue >= rc.materiality_threshold >= 1_000_000):
        rc.public_research_depth = "deep"
    elif rc.deeper_research_needed:
        rc.public_research_depth = "standard"
    else:
        rc.public_research_depth = "shallow"
    if rc.deeper_research_needed:
        question = "Use the deeper public-source research plan to check for non-obvious procurement-integrity context before lowering priority."
        if question not in rc.agency_file_questions:
            rc.agency_file_questions.append(question)
        if question not in rc.missing_agency_file_questions:
            rc.missing_agency_file_questions.append(question)
    return rc
