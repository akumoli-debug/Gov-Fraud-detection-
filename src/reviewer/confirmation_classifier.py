"""Final confirmation-status classifier for the fluid review pipeline."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from src.amount_reconciliation import normalize_key, normalize_piid, parse_amount


AUTO_LABELS = {
    "public_record_contradiction_review_needed",
    "public_record_gap_agency_file_needed",
    "unresolved_public_evidence_deeper_review_needed",
    "public_records_support_basic_relationship",
    "downgrade_public_records_support_benign_explanation",
    "downgraded_public_records_support_benign_explanation",
    "amount_or_award_linkage_data_quality_issue",
}

FINAL_STATUSES = [
    "confirmed_public_record_contradiction",
    "confirmed_public_record_gap",
    "confirmed_benign_explanation",
    "confirmed_data_quality_issue",
    "confirmed_basic_relationship",
    "source_incomplete_hold",
    "agency_file_needed_not_publicly_confirmable",
    "insufficient_public_evidence",
    "ardent_grade_case_candidate",
    "reporter_grade_case_candidate",
]

QUEUE_LABELS = FINAL_STATUSES

DISCLAIMER = (
    "These are public-source anomaly triage and procurement-integrity review candidates only. "
    "They are not fraud findings or conclusions of wrongdoing."
)

FORBIDDEN_CONCLUSION_TERMS = [
    "confirmed fraud",
    "criminal",
    "illegal conduct",
    "guilty",
    "proved wrongdoing",
]

BENIGN_EXPLANATIONS = [
    "normal subcontract/vendor relationship",
    "reseller/pass-through relationship",
    "parent/subsidiary/affiliate/DBA name issue",
    "public footprint limited but private capacity plausible",
    "government/state/university entity relationship is legitimate",
    "FFATA reporting lag or reporting exception",
    "data-source timing lag",
    "same-award context explains the issue",
]

AGENCY_FILE_QUESTIONS = [
    "What source-selection record supports the award and subcontract relationship?",
    "What market-research record was prepared before award?",
    "Was a J&A or supporting memorandum prepared, and what facts did it rely on?",
    "What contracting-officer determination addressed responsibility and capability?",
    "What responsibility determination was made for the prime and relevant subcontractor?",
    "What subcontracting plan applied to the award?",
    "Was consent to subcontract requested or granted?",
    "What invoices support the work and amounts at issue?",
    "What deliverables were accepted under the relevant award scope?",
    "What COR acceptance records document performance?",
    "What payment records tie to the prime and subcontractor work?",
    "What communications with the prime or subawardee explain the relationship?",
    "Was competition-advocate review required or performed?",
]


@dataclass
class ClassificationResult:
    candidate_id: str
    automated_review_label: str
    confirmation_status: str
    final_queue: str
    final_fluid_score: float
    source_coverage_complete: bool
    amount_provenance_clean: bool
    materiality_threshold_met: bool
    confirmed_public_records_count: int
    source_families_count: int
    benign_explanations_tested_count: int
    final_promotion_gate_result: str
    recommended_conservative_next_step: str
    gate_failures: list[str] = field(default_factory=list)
    benign_explanations: list[dict[str, str]] = field(default_factory=list)
    hypotheses_requiring_verification: list[str] = field(default_factory=list)
    public_record_gaps: list[str] = field(default_factory=list)
    public_record_contradictions: list[str] = field(default_factory=list)
    agency_file_questions: list[str] = field(default_factory=lambda: list(AGENCY_FILE_QUESTIONS))

    def to_row(self, candidate: dict[str, Any] | None = None, auto_row: dict[str, Any] | None = None) -> dict[str, Any]:
        candidate = candidate or {}
        auto_row = auto_row or {}
        row = {
            "candidate_id": self.candidate_id,
            "candidate_type": _first(candidate, "candidate_type") or _first(auto_row, "candidate_type"),
            "source_pipeline": _first(candidate, "source_pipeline") or _first(auto_row, "source_pipeline") or "fluid_relationship",
            "prime_name": _first(candidate, "prime_name", "prime_awardee_name", "recipient_name") or _first(auto_row, "prime_name"),
            "subawardee_name": _first(candidate, "subawardee_name", "subawardee_entity_name") or _first(auto_row, "subawardee_name"),
            "matched_prime_piid": _first(candidate, "matched_prime_piid", "prime_award_piid", "piid") or _first(auto_row, "matched_prime_piid"),
            "awarding_sub_agency": _first(candidate, "awarding_sub_agency", "dhs_component", "awarding_sub_agency_name", "subagency_name"),
            "amount_at_issue": _amount(candidate.get("amount_at_issue", auto_row.get("amount_at_issue", 0))),
            "amount_at_issue_source": _first(candidate, "amount_at_issue_source") or _first(auto_row, "amount_at_issue_source"),
            "amount_reconciliation_status": _first(candidate, "amount_reconciliation_status") or _first(auto_row, "amount_reconciliation_status"),
            "automated_review_label": self.automated_review_label,
            "confirmation_status": self.confirmation_status,
            "final_queue": self.final_queue,
            "final_fluid_score": self.final_fluid_score,
            "source_coverage_complete": self.source_coverage_complete,
            "amount_provenance_clean": self.amount_provenance_clean,
            "materiality_threshold_met": self.materiality_threshold_met,
            "confirmed_public_records_count": self.confirmed_public_records_count,
            "source_families_count": self.source_families_count,
            "benign_explanations_tested_count": self.benign_explanations_tested_count,
            "final_promotion_gate_result": self.final_promotion_gate_result,
            "recommended_conservative_next_step": self.recommended_conservative_next_step,
            "gate_failures": "; ".join(self.gate_failures),
        }
        return row


def classify_candidate(
    candidate: dict[str, Any],
    auto_row: dict[str, Any],
    evidence_records: list[dict[str, Any]],
    coverage: dict[str, Any],
    negative_rows: list[dict[str, Any]],
    *,
    allow_partial_source_coverage: bool = False,
) -> ClassificationResult:
    candidate_id = _first(candidate, "candidate_id") or _first(auto_row, "candidate_id")
    label = normalize_auto_label(_first(auto_row, "automated_review_label"))
    amount = _amount(candidate.get("amount_at_issue", auto_row.get("amount_at_issue", 0)))
    source_complete = source_coverage_complete(coverage, allow_partial=allow_partial_source_coverage)
    amount_clean, amount_failures = amount_provenance_clean(candidate)
    benign = build_benign_explanations(candidate, auto_row, evidence_records)
    benign_supported = benign_support_sufficient(candidate, evidence_records, amount)

    confirmed_records = [
        r for r in evidence_records
        if str(r.get("evidence_type", "")).startswith("confirmed_")
        and str(r.get("confidence", "none")).lower() not in {"none", ""}
    ]
    confirmed_count = len(confirmed_records)
    families = {
        str(r.get("source_family", ""))
        for r in confirmed_records
        if str(r.get("source_family", "")).strip()
    }
    family_count = len(families)
    direct_contradiction = has_direct_government_record_contradiction(evidence_records, auto_row)
    material_gap = has_material_gap(evidence_records, auto_row)
    load_bearing_issue = has_load_bearing_issue(evidence_records, auto_row)
    weak_footprint_only = only_weak_footprint_evidence(evidence_records, auto_row)
    large_normal_relationship = _bool(candidate, "large_established_contractor_relationship") or _bool(auto_row, "large_established_contractor_relationship")
    materiality_met = amount >= 10_000_000 or direct_contradiction
    reporter_materiality_met = amount >= 1_000_000
    score = final_fluid_score(
        auto_row=auto_row,
        amount=amount,
        evidence_records=evidence_records,
        coverage_complete=source_complete,
        amount_clean=amount_clean,
        benign_supported=benign_supported,
        weak_footprint_only=weak_footprint_only,
        large_normal_relationship=large_normal_relationship,
        negative_rows=negative_rows,
    )

    failures: list[str] = []
    if not source_complete:
        failures.append("required source coverage incomplete")
    if not amount_clean:
        failures.extend(amount_failures or ["amount provenance unresolved"])
    if not materiality_met:
        failures.append("Ardent materiality threshold not met")
    if confirmed_count < 3 or family_count < 3:
        failures.append("fewer than 3 confirmed public-record findings across 3 source families")
    if not load_bearing_issue:
        failures.append("no load-bearing public-record issue documented")
    if benign_supported:
        failures.append("benign explanation supported")
    if not negative_rows:
        failures.append("negative searches not documented")
    if len(benign) < 3:
        failures.append("fewer than 3 benign explanations tested")

    ardent_gates = (
        source_complete
        and amount_clean
        and materiality_met
        and confirmed_count >= 3
        and family_count >= 3
        and load_bearing_issue
        and not benign_supported
        and bool(negative_rows)
        and len(benign) >= 3
    )
    reporter_gates = (
        source_complete
        and amount_clean
        and reporter_materiality_met
        and confirmed_count >= 2
        and family_count >= 2
        and (material_gap or direct_contradiction or load_bearing_issue)
        and not benign_supported
        and not weak_footprint_only
        and not (large_normal_relationship and not direct_contradiction)
    )

    if not source_complete:
        status = "source_incomplete_hold"
        next_step = "public-record follow-up"
    elif not amount_clean:
        status = "confirmed_data_quality_issue"
        next_step = "data-quality correction"
    elif benign_supported:
        status = "confirmed_benign_explanation"
        next_step = "downgrade / benign explanation supported"
    elif score >= 80 and ardent_gates:
        status = "ardent_grade_case_candidate"
        next_step = "agency file review"
    elif score >= 60 and reporter_gates:
        status = "reporter_grade_case_candidate"
        next_step = "agency file review"
    elif direct_contradiction:
        status = "confirmed_public_record_contradiction"
        next_step = "agency file review"
    elif material_gap and reporter_materiality_met and not enough_public_evidence_for_packet(confirmed_count, family_count):
        status = "agency_file_needed_not_publicly_confirmable"
        next_step = "agency file review"
    elif material_gap:
        status = "confirmed_public_record_gap"
        next_step = "public-record follow-up"
    elif label == "public_records_support_basic_relationship" or has_basic_relationship(evidence_records):
        status = "confirmed_basic_relationship"
        next_step = "do not promote"
    else:
        status = "insufficient_public_evidence"
        next_step = "do not promote"

    promotion_gate = "passed" if status in {"ardent_grade_case_candidate", "reporter_grade_case_candidate"} else "not passed"
    return ClassificationResult(
        candidate_id=candidate_id,
        automated_review_label=label,
        confirmation_status=status,
        final_queue=status,
        final_fluid_score=score,
        source_coverage_complete=source_complete,
        amount_provenance_clean=amount_clean,
        materiality_threshold_met=materiality_met,
        confirmed_public_records_count=confirmed_count,
        source_families_count=family_count,
        benign_explanations_tested_count=len(benign),
        final_promotion_gate_result=promotion_gate,
        recommended_conservative_next_step=next_step,
        gate_failures=failures,
        benign_explanations=benign,
        hypotheses_requiring_verification=build_hypotheses(auto_row, evidence_records),
        public_record_gaps=record_summaries(evidence_records, "supports_gap"),
        public_record_contradictions=record_summaries(evidence_records, "supports_contradiction"),
    )


def final_fluid_score(
    *,
    auto_row: dict[str, Any],
    amount: float,
    evidence_records: list[dict[str, Any]],
    coverage_complete: bool,
    amount_clean: bool,
    benign_supported: bool,
    weak_footprint_only: bool,
    large_normal_relationship: bool,
    negative_rows: list[dict[str, Any]],
) -> float:
    label = normalize_auto_label(_first(auto_row, "automated_review_label"))
    score = 0.0
    if label == "public_record_contradiction_review_needed":
        score += 30
    elif label == "public_record_gap_agency_file_needed":
        score += 15
    elif label == "unresolved_public_evidence_deeper_review_needed":
        score += 5
    elif label == "downgrade_public_records_support_benign_explanation":
        score -= 50
    elif label == "amount_or_award_linkage_data_quality_issue":
        score -= 60

    if amount >= 1_000_000:
        score += 10
    if amount >= 10_000_000:
        score += 10
    if amount >= 25_000_000:
        score += 10

    if has_direct_government_record_contradiction(evidence_records, auto_row):
        score += 15
    if has_unsupported_load_bearing_claim(evidence_records, auto_row):
        score += 15
    if has_operational_footprint_gap(evidence_records, auto_row):
        score += 10
    if has_registration_mismatch(evidence_records, auto_row):
        score += 10
    if has_competition_issue(evidence_records, auto_row):
        score += 10
    if has_sam_inconsistency(evidence_records, auto_row):
        score += 8
    if len(negative_rows) >= 3:
        score += 8
    if _text_has(auto_row, "related award timeline anomaly", "related_award_timeline_anomaly"):
        score += 8
    if _text_has(auto_row, "credible public reporting", "oversight context"):
        score += 5

    if not coverage_complete:
        score -= 40
    if not amount_clean:
        score -= 30
    if _first(auto_row, "amount_at_issue_source") == "entity_aggregate":
        score -= 30
    if benign_supported:
        score -= 25
    if weak_footprint_only:
        score -= 20
    if large_normal_relationship:
        score -= 20
    if evidence_is_stale_ambiguous_or_duplicate(evidence_records):
        score -= 15
    return round(score, 2)


def source_coverage_complete(coverage: dict[str, Any], *, allow_partial: bool = False) -> bool:
    if bool(coverage.get("required_source_coverage_complete")):
        return True
    sam_ok = bool(coverage.get("sam_api_attempted")) and bool(coverage.get("sam_api_success"))
    usaspending_ok = bool(coverage.get("usaspending_attempted")) and bool(coverage.get("usaspending_success"))
    amount_ok = bool(coverage.get("amount_reconciliation_attempted", True)) and bool(coverage.get("amount_reconciliation_success", True))
    web_ok = bool(coverage.get("live_web_provider_success")) or (
        bool(coverage.get("serpapi_attempted")) and bool(coverage.get("serpapi_success"))
    )
    if allow_partial:
        web_ok = web_ok or bool(coverage.get("google_cse_success"))
    return sam_ok and usaspending_ok and amount_ok and web_ok


def amount_provenance_clean(candidate: dict[str, Any]) -> tuple[bool, list[str]]:
    failures: list[str] = []
    source = _first(candidate, "amount_at_issue_source")
    ctype = _first(candidate, "candidate_type").lower()
    warning = _first(candidate, "amount_reconciliation_warning")
    status = _first(candidate, "amount_reconciliation_status").lower()
    # prime_award_profile candidates (Ardent scanner output) are prime-only;
    # the relationship-only "amount source must be subaward_amount" / entity-
    # aggregate / award-key cross-check guards do not apply to them. They use
    # the new amount_at_issue_source = "prime_award_value" label.
    if ctype == "prime_award_profile":
        if source and source not in {"prime_award_value", "prime_award_total/current/potential"}:
            failures.append("prime award profile amount source is not prime_award_value")
        if warning or status in {"mismatch", "unresolved"}:
            failures.append("unresolved amount warning")
        return not failures, failures
    if source == "entity_aggregate" and ctype in {"relationship", "subaward_relationship"}:
        failures.append("relationship amount comes from entity aggregate")
    if ctype in {"relationship", "subaward_relationship", ""} and source and source != "subaward_amount":
        failures.append("relationship amount source is not subaward_amount")
    if warning or status in {"mismatch", "unresolved"}:
        failures.append("unresolved amount warning")

    award_key = _first(candidate, "amount_at_issue_award_key")
    matched_key = _first(candidate, "matched_prime_award_unique_key", "prime_award_unique_key", "contract_award_unique_key")
    piid = _first(candidate, "amount_at_issue_piid")
    matched_piid = _first(candidate, "matched_prime_piid", "prime_award_piid", "piid")
    if award_key and matched_key and normalize_key(award_key) != normalize_key(matched_key):
        failures.append("amount award key does not match relationship award key")
    if piid and matched_piid and normalize_piid(piid) != normalize_piid(matched_piid):
        failures.append("amount PIID does not match relationship PIID")
    return not failures, failures


def benign_support_sufficient(candidate: dict[str, Any], evidence_records: list[dict[str, Any]], amount: float | None = None) -> bool:
    """Require affirmative benign public evidence, not merely absence of bad evidence."""
    amount = _amount(candidate.get("amount_at_issue", 0)) if amount is None else amount
    relationship_records = relationship_specific_benign_records(evidence_records)
    specific_support = specific_benign_support_records(evidence_records)
    generic_support = generic_benign_support_records(evidence_records)

    if amount >= 10_000_000:
        corroborating_specific = [record for record in specific_support if record not in relationship_records]
        return bool(relationship_records) and bool(corroborating_specific)
    if relationship_records:
        return True
    return bool(specific_support) and not _only_generic_support(specific_support, generic_support)


def relationship_specific_benign_records(evidence_records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for record in evidence_records:
        if _is_source_unavailable(record) or bool(record.get("supports_contradiction")) or bool(record.get("supports_gap")):
            continue
        evidence_type = str(record.get("evidence_type", ""))
        if evidence_type in {"confirmed_subaward_record", "confirmed_award_record", "confirmed_prime_subaward_relationship"}:
            if _record_is_matched(record) and _confidence_present(record):
                records.append(record)
    return records


def specific_benign_support_records(evidence_records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    records = relationship_specific_benign_records(evidence_records)
    for record in evidence_records:
        if _is_source_unavailable(record) or bool(record.get("supports_contradiction")) or bool(record.get("supports_gap")):
            continue
        if not _record_is_matched(record) or not _confidence_present(record):
            continue
        if record in records:
            continue
        evidence_type = str(record.get("evidence_type", ""))
        text = _blob(record).lower()
        if evidence_type in {"confirmed_capability_record", "confirmed_reseller_record", "confirmed_affiliate_record", "confirmed_public_entity_record"}:
            records.append(record)
        elif evidence_type == "confirmed_prior_work" and any(term in text for term in ["scope", "capability", "past performance", "contract", "subcontract"]):
            records.append(record)
        elif any(term in text for term in ["reseller", "channel partner", "authorized partner", "affiliate", "subsidiary", "commodity", "public entity", "state agency", "university"]):
            records.append(record)
    return records


def generic_benign_support_records(evidence_records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    generic_types = {"confirmed_sam_entity", "confirmed_prior_work", "confirmed_company_website", "confirmed_public_profile"}
    records: list[dict[str, Any]] = []
    for record in evidence_records:
        if _is_source_unavailable(record) or bool(record.get("supports_contradiction")) or bool(record.get("supports_gap")):
            continue
        if not _record_is_matched(record) or not _confidence_present(record):
            continue
        evidence_type = str(record.get("evidence_type", ""))
        source_family = str(record.get("source_family", ""))
        if evidence_type in generic_types or source_family in {"general_web", "entity_operational_footprint"}:
            records.append(record)
    return records


def build_benign_explanations(candidate: dict[str, Any], auto_row: dict[str, Any], evidence_records: list[dict[str, Any]]) -> list[dict[str, str]]:
    relationship_records = relationship_specific_benign_records(evidence_records)
    specific_records = specific_benign_support_records(evidence_records)
    generic_records = generic_benign_support_records(evidence_records)
    evidence_text = _blob(*evidence_records).lower()
    rows: list[dict[str, str]] = []
    for explanation in BENIGN_EXPLANATIONS:
        evidence_for = ""
        if explanation == "normal subcontract/vendor relationship" and relationship_records:
            evidence_for = "Public spending or award records affirmatively link the prime and subawardee."
        elif explanation == "reseller/pass-through relationship" and any(term in evidence_text for term in ["reseller", "pass-through", "channel partner", "authorized partner"]):
            evidence_for = "Public evidence indicates a reseller, channel, or pass-through relationship."
        elif explanation == "parent/subsidiary/affiliate/DBA name issue" and any(term in evidence_text for term in ["affiliate", "subsidiary", "dba", "doing business as"]):
            evidence_for = "Public evidence indicates an affiliate, subsidiary, or DBA relationship."
        elif explanation == "government/state/university entity relationship is legitimate" and any(term in evidence_text for term in ["state agency", "department of", "university", "public entity"]):
            evidence_for = "Public evidence indicates a state, university, or other public-entity relationship."
        elif explanation == "same-award context explains the issue" and relationship_records:
            evidence_for = "Public spending records place the prime and subawardee in the same award context."
        elif explanation == "public footprint limited but private capacity plausible" and specific_records and generic_records:
            evidence_for = "Specific public capability or past-performance evidence supports capacity beyond a generic footprint."
        evidence_against = "Material public-record gap or contradiction remains unresolved." if not evidence_for else ""
        result = "supported" if evidence_for else "unresolved" if explanation in BENIGN_EXPLANATIONS[:3] else "not supported"
        rows.append({
            "explanation": explanation,
            "evidence_for": evidence_for,
            "evidence_against": evidence_against,
            "result": result,
        })
    return rows


def _only_generic_support(specific_support: list[dict[str, Any]], generic_support: list[dict[str, Any]]) -> bool:
    if not specific_support:
        return bool(generic_support)
    return all(record in generic_support for record in specific_support)


def _is_source_unavailable(record: dict[str, Any]) -> bool:
    return str(record.get("evidence_type", "")) == "source_unavailable" or str(record.get("status", "")).startswith("not_checked")


def _record_is_matched(record: dict[str, Any]) -> bool:
    return str(record.get("matched", "")).strip().lower() in {"true", "1", "yes", "y"}


def _confidence_present(record: dict[str, Any]) -> bool:
    return str(record.get("confidence", "")).strip().lower() not in {"", "none", "nan", "null"}


def normalize_auto_label(label: str) -> str:
    text = (label or "").strip()
    if text == "downgraded_public_records_support_benign_explanation":
        return "downgrade_public_records_support_benign_explanation"
    return text if text in AUTO_LABELS else "unresolved_public_evidence_deeper_review_needed"


def has_direct_government_record_contradiction(evidence_records: list[dict[str, Any]], auto_row: dict[str, Any]) -> bool:
    if _text_has(auto_row, "direct government-record contradiction", "government record contradiction"):
        return True
    return any(
        bool(r.get("supports_contradiction"))
        and str(r.get("source_family", "")) in {"core_federal_spending_procurement", "dhs_component", "legal_public_proceedings"}
        for r in evidence_records
    )


def has_material_gap(evidence_records: list[dict[str, Any]], auto_row: dict[str, Any]) -> bool:
    return _text_has(auto_row, "gap", "agency file") or any(bool(r.get("supports_gap")) for r in evidence_records)


def has_load_bearing_issue(evidence_records: list[dict[str, Any]], auto_row: dict[str, Any]) -> bool:
    return any([
        has_direct_government_record_contradiction(evidence_records, auto_row),
        has_unsupported_load_bearing_claim(evidence_records, auto_row),
        has_competition_issue(evidence_records, auto_row),
        has_operational_footprint_gap(evidence_records, auto_row),
        has_registration_mismatch(evidence_records, auto_row),
        has_material_gap(evidence_records, auto_row),
    ])


def has_unsupported_load_bearing_claim(evidence_records: list[dict[str, Any]], auto_row: dict[str, Any]) -> bool:
    return _text_has(auto_row, "unsupported load-bearing procurement claim", "load-bearing")


def has_operational_footprint_gap(evidence_records: list[dict[str, Any]], auto_row: dict[str, Any]) -> bool:
    return _text_has(auto_row, "operational footprint gap", "public footprint appears thin") or any(
        r.get("evidence_type") == "public_record_gap" and "footprint" in _blob(r).lower()
        for r in evidence_records
    )


def has_registration_mismatch(evidence_records: list[dict[str, Any]], auto_row: dict[str, Any]) -> bool:
    return _text_has(auto_row, "registration mismatch", "entity representation") or any(
        "registration" in _blob(r).lower() and bool(r.get("supports_contradiction"))
        for r in evidence_records
    )


def has_competition_issue(evidence_records: list[dict[str, Any]], auto_row: dict[str, Any]) -> bool:
    if _text_has(auto_row, "sole-source", "j&a", "competition issue", "limited competition"):
        return True
    return any(str(r.get("evidence_type")) == "confirmed_j_and_a_or_notice" for r in evidence_records)


def has_sam_inconsistency(evidence_records: list[dict[str, Any]], auto_row: dict[str, Any]) -> bool:
    return _text_has(auto_row, "SAM", "entity representation inconsistency") or any(
        str(r.get("source_name")) == "SAM.gov" and bool(r.get("supports_contradiction"))
        for r in evidence_records
    )


def only_weak_footprint_evidence(evidence_records: list[dict[str, Any]], auto_row: dict[str, Any]) -> bool:
    if has_direct_government_record_contradiction(evidence_records, auto_row) or has_competition_issue(evidence_records, auto_row):
        return False
    meaningful = [
        r for r in evidence_records
        if str(r.get("evidence_type")) not in {"negative_search", "source_unavailable"}
    ]
    return bool(meaningful) and all(
        "footprint" in _blob(r).lower() or "linkedin" in _blob(r).lower() or "website" in _blob(r).lower()
        for r in meaningful
    )


def evidence_is_stale_ambiguous_or_duplicate(evidence_records: list[dict[str, Any]]) -> bool:
    blob = _blob(*evidence_records).lower()
    return any(term in blob for term in ["stale", "ambiguous", "duplicate"])


def has_basic_relationship(evidence_records: list[dict[str, Any]]) -> bool:
    return any(str(r.get("evidence_type")) in {"confirmed_award_record", "confirmed_subaward_record", "confirmed_prior_work"} for r in evidence_records)


def enough_public_evidence_for_packet(confirmed_count: int, family_count: int) -> bool:
    return confirmed_count >= 2 and family_count >= 2


def build_hypotheses(auto_row: dict[str, Any], evidence_records: list[dict[str, Any]]) -> list[str]:
    hypotheses = []
    strongest_gap = _first(auto_row, "strongest_public_gap")
    strongest_contradiction = _first(auto_row, "strongest_public_contradiction")
    if strongest_contradiction:
        hypotheses.append(f"Public-record contradiction hypothesis requiring agency-file verification: {strongest_contradiction}")
    if strongest_gap:
        hypotheses.append(f"Public-record gap hypothesis requiring agency-file verification: {strongest_gap}")
    for record in evidence_records:
        if record.get("supports_gap"):
            summary = _record_summary(record)
            if summary and summary not in hypotheses:
                hypotheses.append(f"Public-record gap hypothesis requiring verification: {summary}")
    return hypotheses[:8]


def record_summaries(evidence_records: list[dict[str, Any]], flag: str) -> list[str]:
    rows = []
    for record in evidence_records:
        if bool(record.get(flag)):
            summary = _record_summary(record)
            if summary:
                rows.append(summary)
    return rows[:12]


def markdown_contains_forbidden_conclusion_language(text: str) -> list[str]:
    lower = text.lower()
    return [term for term in FORBIDDEN_CONCLUSION_TERMS if term in lower]


def _record_summary(record: dict[str, Any]) -> str:
    title = _first(record, "title")
    source = _first(record, "source_name")
    url = _first(record, "url")
    snippet = _first(record, "snippet", "limitation")
    pieces = [source, title or snippet]
    if url:
        pieces.append(url)
    return " - ".join([p for p in pieces if p])


def _amount(value: Any) -> float:
    parsed = parse_amount(value)
    if parsed is not None:
        return parsed
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def _bool(row: dict[str, Any], key: str) -> bool:
    return str(row.get(key, "")).strip().lower() in {"true", "1", "yes", "y"}


def _first(row: dict[str, Any], *keys: str) -> str:
    lower = {str(k).lower(): k for k in row.keys()}
    for key in keys:
        actual = lower.get(key.lower())
        if actual is not None:
            value = str(row.get(actual, "") or "").strip()
            if value and value.lower() not in {"nan", "none", "null", "<na>"}:
                return value
    return ""


def _blob(*rows: dict[str, Any]) -> str:
    parts: list[str] = []
    for row in rows:
        for value in row.values():
            if isinstance(value, (str, int, float, bool)):
                parts.append(str(value))
    return " ".join(parts)


def _text_has(row: dict[str, Any], *terms: str) -> bool:
    blob = _blob(row).lower()
    return any(term.lower() in blob for term in terms)
