"""Ardent-style public-record methodology for reviewer candidates.

This layer keeps public-record facts, hypotheses, negative searches, and
agency-file questions separate. It produces a public-source review candidate,
not a finding.
"""

from __future__ import annotations

import re
from typing import Any

from .models import ReviewCandidate

ALLOWED_SOURCE_TYPES = [
    "usaspending_prime_awards",
    "usaspending_idv_awards",
    "usaspending_subawards_ffata",
    "sam_entity",
    "sam_contract_opportunity",
    "sam_justification_attachment",
    "state_sos",
    "state_license_or_registry",
    "industry_registry",
    "company_website",
    "linkedin_company",
    "job_postings",
    "address_property_or_cmra_check",
    "courtlistener",
    "gao_bid_protests",
    "agency_oig",
    "press_or_congressional_reports",
]

DEFAULT_DOCUMENTS_TO_REQUEST = [
    "Solicitation, amendments, and acquisition plan.",
    "Justification and approval, limited-source justification, or urgency memorandum.",
    "Proposals, quotes, technical evaluation records, and past-performance evaluation records.",
    "Representations/certifications, responsibility determinations, and SAM snapshots.",
    "Contracting officer notes, source-selection records, emails, and approval signatures.",
    "Invoices, payment records, deliverables, acceptance records, and modifications.",
    "Subcontracting plans, FFATA reporting records, and subcontractor consent/approval records.",
]

SAFE_CONCLUSION = (
    "Based on public records only, this candidate presents a high-confidence "
    "procurement-integrity concern and should be treated as an agency-file review "
    "candidate. This is not a fraud finding. Confirmation would require non-public "
    "contract-file materials, including proposals, representations/certifications, "
    "contracting officer notes, invoices, deliverables, subcontracting records, and communications."
)


def _truthy(value: Any) -> bool:
    return str(value or "").strip().lower() in {"true", "1", "yes", "y"}


def _clean(value: Any) -> str:
    text = str(value or "").strip()
    return "" if text.lower() in {"", "nan", "none", "<na>"} else text


def _text(*values: Any) -> str:
    return " ".join(_clean(value) for value in values if _clean(value))


def _number(value: Any) -> float:
    text = _clean(value).replace("$", "").replace(",", "")
    if not text:
        return 0.0
    try:
        return float(text)
    except ValueError:
        return 0.0


def _int(value: Any) -> int:
    return int(_number(value))


def _split_values(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    text = _clean(value)
    if not text:
        return []
    return [part.strip() for part in re.split(r"[;|]\s*", text) if part.strip()]


def _append_unique(values: list[str], item: str) -> None:
    item = _clean(item)
    if item and item not in values:
        values.append(item)


def _source(record: dict[str, Any]) -> str:
    return _clean(record.get("source_name") or record.get("source")).lower()


def _source_label(record: dict[str, Any]) -> str:
    return _clean(record.get("source_name") or record.get("source")) or "Public source"


def _record_note(record: dict[str, Any]) -> str:
    return _clean(record.get("note") or record.get("notes") or record.get("snippet") or record.get("title"))


def _record_reference(record: dict[str, Any]) -> str:
    return _clean(record.get("url") or record.get("raw_reference") or record.get("official_source_id"))


def _is_checked(record: dict[str, Any]) -> bool:
    if _clean(record.get("evidence_origin")) == "external_checked_source":
        return True
    status = _clean(record.get("status")).lower()
    return status.startswith("checked") or status in {"matched", "no_match", "checked_no_match", "source_error"}


def _is_matched(record: dict[str, Any]) -> bool:
    return _truthy(record.get("matched"))


def _is_negative(record: dict[str, Any]) -> bool:
    if not _is_checked(record) or _is_matched(record):
        return False
    status = _clean(record.get("status")).lower()
    etype = _clean(record.get("evidence_type")).lower()
    note = _record_note(record).lower()
    if status in {"source_error", "network_error", "ssl_error", "timeout", "not_checked_missing_api_key"}:
        return False
    return (
        "no_match" in status
        or etype in {"no_match", "missing_required_registration", "no_prior_prime_awards", "no_ffata_subawards"}
        or "no match" in note
        or "not found" in note
        or "none found" in note
    )


def _source_type(record: dict[str, Any]) -> str:
    explicit = _clean(record.get("source_type") or record.get("ardent_source_type")).lower()
    if explicit in ALLOWED_SOURCE_TYPES:
        return explicit
    source = _source(record)
    etype = _clean(record.get("evidence_type")).lower()
    query = _clean(record.get("query")).lower()
    note = _record_note(record).lower()
    if "usaspending" in source:
        if "subaward" in etype or "ffata" in query or "subaward" in note:
            return "usaspending_subawards_ffata"
        if "idv" in etype or "idv" in note:
            return "usaspending_idv_awards"
        return "usaspending_prime_awards"
    if "sam" in source:
        if "opportun" in etype or "contract opportun" in note:
            return "sam_contract_opportunity"
        if "justification" in etype or "j&a" in note or "j and a" in note:
            return "sam_justification_attachment"
        return "sam_entity"
    if "opencorporates" in source or "state sos" in source or "corporate" in etype:
        return "state_sos"
    if "license" in source or "license" in etype or "registry" in etype:
        return "state_license_or_registry"
    if "industry" in source:
        return "industry_registry"
    if "linkedin" in source:
        return "linkedin_company"
    if "job" in source or "career" in source:
        return "job_postings"
    if "address" in source:
        return "address_property_or_cmra_check"
    if "courtlistener" in source:
        return "courtlistener"
    if "gao" in source:
        return "gao_bid_protests"
    if "oversight" in source or "oig" in source:
        return "agency_oig"
    if "web search" in source and "adverse" in etype:
        return "press_or_congressional_reports"
    if "web" in source or etype in {"web_presence", "archived_web_presence"}:
        return "company_website"
    return ""


def _row_text(rc: ReviewCandidate) -> str:
    raw_keys = [
        "flags_fired",
        "flag_groups_hit",
        "why_flagged_plain_english",
        "scoring_feature_names",
        "prime_award_base_transaction_description",
        "subaward_description",
        "extent_competed",
        "extent_competed_first_non_empty",
        "type_of_set_aside",
        "type_of_set_aside_first_non_empty",
        "operating_reality_flags",
        "operating_reality_summary",
        "public_records_confirm",
        "public_records_do_not_confirm",
        "unresolved_questions",
        "possible_innocent_explanations",
        "innocent_explanations_to_test",
    ]
    return _text(
        rc.flags_fired,
        rc.flag_groups_hit,
        rc.why_flagged_plain_english,
        rc.unresolved_questions,
        *(rc.raw.get(key, "") for key in raw_keys),
    ).lower()


def _claim_type_from_text(text: str) -> str:
    if any(term in text for term in ["incumbent", "prior exact", "prior performance", "same services", "previously performed"]):
        return "incumbent_or_prior_performance_claim"
    if any(term in text for term in ["unique capability", "only source", "only vendor", "specialized", "proprietary"]):
        return "unique_capability_claim"
    if any(term in text for term in ["urgency", "urgent", "lack of planning", "emergency"]):
        return "urgency_claim"
    if any(term in text for term in ["sole source", "sole-source", "limited source", "not competed", "one offer"]):
        return "sole_source_justification_claim"
    if any(term in text for term in ["set-aside", "set aside", "8a", "small business", "eligibility"]):
        return "set_aside_or_eligibility_claim"
    if any(term in text for term in ["subcontract", "subaward", "pass-through", "pass through", "workshare"]):
        return "subcontracting_or_pass_through_claim"
    if any(term in text for term in ["pricing", "scope", "ratification"]):
        return "pricing_or_scope_claim"
    return ""


def _derive_load_bearing_claim(rc: ReviewCandidate, text: str) -> None:
    if rc.load_bearing_claim_identified:
        return
    claim_type = _claim_type_from_text(text)
    if not claim_type:
        return
    rc.load_bearing_claim_identified = True
    rc.load_bearing_claim_type = rc.load_bearing_claim_type or claim_type
    rc.load_bearing_claim_source = rc.load_bearing_claim_source or "candidate contract-data fields / public-source notes"
    if not rc.load_bearing_claim_text:
        if claim_type == "incumbent_or_prior_performance_claim":
            rc.load_bearing_claim_text = "Public-source review should test the asserted incumbent, prior exact-services, or past-performance rationale."
        elif claim_type == "sole_source_justification_claim":
            rc.load_bearing_claim_text = "Public-source review should test the asserted sole-source or limited-competition rationale."
        elif claim_type == "unique_capability_claim":
            rc.load_bearing_claim_text = "Public-source review should test the asserted unique vendor capability."
        else:
            rc.load_bearing_claim_text = "Public-source review should test the procurement claim that appears load-bearing for review priority."


def _populate_sources_and_negative_searches(rc: ReviewCandidate) -> set[str]:
    completed: set[str] = set(_split_values(rc.source_checklist_completed))
    negatives: list[str] = list(rc.not_found_despite_searching)
    negative_sources: list[str] = list(rc.negative_search_sources)
    for record in rc.evidence_records:
        source_type = _source_type(record)
        if source_type and _is_checked(record):
            completed.add(source_type)
        if not source_type or not _is_negative(record):
            continue
        label = _source_label(record)
        note = _record_note(record) or "Checked source returned no matching public record."
        _append_unique(negatives, f"{source_type}: {label} - {note}")
        _append_unique(negative_sources, source_type)

    for source_type in _split_values(rc.raw.get("negative_search_sources")):
        _append_unique(negative_sources, source_type)
    for item in _split_values(rc.raw.get("not_found_despite_searching")):
        _append_unique(negatives, item)

    rc.source_checklist_completed = sorted(source for source in completed if source in ALLOWED_SOURCE_TYPES)
    rc.source_checklist_missing = [source for source in ALLOWED_SOURCE_TYPES if source not in completed]
    rc.not_found_despite_searching = negatives
    rc.negative_search_sources = sorted(set(source for source in negative_sources if source in ALLOWED_SOURCE_TYPES))
    rc.negative_searches_documented = rc.negative_searches_documented or len(rc.negative_search_sources) >= 3
    if len(rc.source_checklist_completed) >= 8:
        rc.source_check_depth = "full"
    elif len(rc.source_checklist_completed) >= 4:
        rc.source_check_depth = "multi_source"
    elif rc.source_checklist_completed:
        rc.source_check_depth = "limited"
    else:
        rc.source_check_depth = "none"
    return completed


def _populate_fact_sections(rc: ReviewCandidate) -> None:
    facts = list(rc.confirmed_public_record_facts)
    hypotheses = list(rc.hypothesis_only_items)
    for record in rc.evidence_records:
        note = _record_note(record)
        source = _source_label(record)
        ref = _record_reference(record)
        if not note:
            continue
        if _is_matched(record) and (_clean(record.get("evidence_origin")) == "external_checked_source" or _source(record) == "local candidate context"):
            suffix = f" ({source}{'; ' + ref if ref else ''})"
            _append_unique(facts, note + suffix)
    if rc.amount_at_issue:
        basis = rc.amount_at_issue_basis or rc.amount_at_issue_source or "loaded award/subaward data"
        _append_unique(facts, f"Amount at issue from scoped public data ({basis}): ${rc.amount_at_issue:,.2f}.")
        if rc.amount_reconciliation_warning:
            _append_unique(hypothesis, f"Amount provenance warning requires source-file reconciliation: {rc.amount_reconciliation_warning}.")
    if rc.is_dhs_linked:
        _append_unique(facts, f"DHS-linked candidate: {rc.dhs_component or rc.dhs_link_reason or 'DHS component unresolved'}.")
    if rc.load_bearing_claim_identified and rc.load_bearing_claim_corrob_status in {"uncorroborated", "contradicted", "not_testable_publicly"}:
        _append_unique(hypotheses, "Whether the load-bearing procurement claim is accurate requires agency-file verification.")
    _append_unique(hypotheses, "Actual delivery status, invoice accuracy, certifications, intent, and internal agency communications require non-public agency files.")
    rc.confirmed_public_record_facts = facts
    rc.hypothesis_only_items = hypotheses
    if rc.confirmed_public_record_facts:
        rc.public_record_confidence_score = max(rc.public_record_confidence_score, min(100.0, 35.0 + len(rc.confirmed_public_record_facts) * 8.0 + len(rc.negative_search_sources) * 4.0))


def _populate_contradiction(rc: ReviewCandidate, text: str) -> None:
    if rc.public_record_contradiction_found:
        return
    contradiction_records = []
    for record in rc.evidence_records:
        etype = _clean(record.get("evidence_type")).lower()
        note = _record_note(record).lower()
        if "contradiction" in etype or "contradict" in note:
            contradiction_records.append(record)
    if contradiction_records:
        first = contradiction_records[0]
        rc.public_record_contradiction_found = True
        rc.public_record_contradiction_type = _clean(first.get("contradiction_type")) or "public_record_contradiction"
        rc.public_record_contradiction_summary = _record_note(first)
        rc.contradiction_sources = sorted({_source_label(record) for record in contradiction_records if _source_label(record)})
        return
    if "forecast" in text and any(term in text for term in ["incumbent", "prior exact", "contradict"]):
        rc.public_record_contradiction_found = True
        rc.public_record_contradiction_type = "agency_forecast_vs_justification"
        rc.public_record_contradiction_summary = "Loaded public-source notes indicate an agency forecast or planning record conflicts with an asserted incumbent/prior-services rationale."
        rc.contradiction_sources = rc.contradiction_sources or ["candidate public-source notes"]


def _populate_vendor_capability(rc: ReviewCandidate, text: str) -> None:
    raw = rc.raw
    if not rc.public_footprint_score:
        rc.public_footprint_score = _number(raw.get("public_footprint_score"))
    capability_alignment_score = _number(raw.get("capability_alignment_score"))
    operating_reality_score = _number(raw.get("operating_reality_score"))
    flags = " ".join(_split_values(raw.get("operating_reality_flags"))).lower()
    website_status = _clean(raw.get("website_signal_status") or raw.get("website_status_override") or raw.get("website_status")).lower()
    careers_status = _clean(raw.get("careers_signal_status") or raw.get("job_listing_status")).lower()
    office_status = _clean(raw.get("office_signal_status") or raw.get("address_signal_status") or raw.get("address_property_type")).lower()

    rc.linkedin_headcount_observed = rc.linkedin_headcount_observed or _clean(raw.get("linkedin_manual_headcount_observed"))
    rc.linkedin_company_found = rc.linkedin_company_found or bool(rc.linkedin_headcount_observed)
    rc.website_found = rc.website_found or website_status in {"credible_capability_match", "matched", "active", "website_found"} or any(_source_type(r) == "company_website" and _is_matched(r) for r in rc.evidence_records)
    rc.job_listings_found = rc.job_listings_found or careers_status == "active_relevant_jobs"
    rc.physical_office_signal = rc.physical_office_signal or office_status in {"physical_office", "office_match", "commercial_office"}
    rc.cmra_or_home_address_signal = rc.cmra_or_home_address_signal or any(term in office_status or term in flags for term in ["cmra", "residential", "home", "shared_office", "registered_agent"])
    rc.industry_registration_found = rc.industry_registration_found or any(_source_type(r) in {"industry_registry", "state_license_or_registry"} and _is_matched(r) for r in rc.evidence_records)
    rc.required_license_or_registry_checked = rc.required_license_or_registry_checked or any(_source_type(r) in {"industry_registry", "state_license_or_registry"} for r in rc.evidence_records)
    rc.required_license_or_registry_found = rc.required_license_or_registry_found or any(_source_type(r) in {"industry_registry", "state_license_or_registry"} and _is_matched(r) for r in rc.evidence_records)
    rc.prior_prime_contracts_count = rc.prior_prime_contracts_count or _int(raw.get("prior_prime_contracts_count") or raw.get("usaspending_exact_match_count"))
    rc.prior_subaward_records_count = rc.prior_subaward_records_count or _int(raw.get("prior_subaward_records_count"))
    rc.prior_relevant_past_performance_found = rc.prior_relevant_past_performance_found or _clean(raw.get("past_performance_signal_status")).lower() in {"strong_match", "credible_capability_match"}

    if "no_relevant_public_capability_found" in flags or "capability_mismatch" in text:
        _append_unique(rc.capability_gap_reasons, "No relevant public capability footprint was found for the loaded scope.")
    if website_status in {"thin_website", "no_website_found", "generic_website"}:
        _append_unique(rc.observed_operational_footprint, f"Company website signal: {website_status}.")
        _append_unique(rc.capability_gap_reasons, "Website/public capability signal is missing, thin, or generic.")
    if rc.linkedin_headcount_observed:
        _append_unique(rc.observed_operational_footprint, f"LinkedIn/manual headcount observation: {rc.linkedin_headcount_observed}.")
    if "1-5" in rc.linkedin_headcount_observed or "under 5" in rc.linkedin_headcount_observed.lower():
        _append_unique(rc.capability_gap_reasons, "Public headcount observation is very small for the loaded scope.")
    if careers_status == "no_active_jobs_found":
        _append_unique(rc.observed_operational_footprint, "No active relevant job listings found in configured public checks.")
    if rc.required_license_or_registry_checked and not rc.required_license_or_registry_found:
        _append_unique(rc.capability_gap_reasons, "Required license, registry, or industry identifier was checked but not found.")

    scope_large_or_complex = rc.amount_at_issue >= 5_000_000 or any(term in text for term in ["security", "cyber", "it ", "information technology", "disaster", "logistics", "engineering", "sensitive", "health", "large", "complex"])
    if not rc.expected_operational_capabilities and scope_large_or_complex:
        _append_unique(rc.expected_operational_capabilities, "Public footprint, past performance, staffing, registrations, or office signals consistent with the loaded award scope.")
    computed_gap = max(0.0, operating_reality_score)
    if capability_alignment_score:
        computed_gap = max(computed_gap, max(0.0, 100.0 - capability_alignment_score))
    if rc.capability_gap_reasons and scope_large_or_complex:
        computed_gap = max(computed_gap, 55.0 + min(35.0, len(rc.capability_gap_reasons) * 10.0))
    rc.capability_gap_score = max(rc.capability_gap_score, min(100.0, computed_gap))
    rc.vendor_capability_mismatch = rc.vendor_capability_mismatch or (scope_large_or_complex and rc.capability_gap_score >= 50.0 and bool(rc.capability_gap_reasons))


def _populate_procurement_process(rc: ReviewCandidate, text: str) -> None:
    flags = rc.procurement_process_red_flags
    def mark(attr: str, code: str, condition: bool) -> None:
        if condition:
            setattr(rc, attr, True)
            _append_unique(flags, code)

    mark("sole_source_or_limited_competition_signal", "sole_source_or_limited_competition", any(term in text for term in ["sole source", "sole-source", "limited competition", "limited source", "not competed", "one offer", "sole_source", "no_bid"]))
    mark("urgency_or_lack_of_planning_signal", "urgency_or_lack_of_planning", any(term in text for term in ["urgency", "urgent", "lack of planning", "after prior planning", "emergency"]))
    mark("alternate_source_acknowledged_signal", "alternate_source_acknowledged", any(term in text for term in ["alternate source", "alternative source", "rfi respondent", "multiple respondents", "other source"]))
    mark("competition_advocate_or_signature_signal", "competition_advocate_or_signature", any(term in text for term in ["competition advocate", "signature mismatch", "unsigned", "missing signature"]))
    mark("letter_contract_definitization_signal", "letter_contract_definitization", any(term in text for term in ["letter contract", "definitization", "undefinitized"]))
    mark("ratification_overlap_signal", "ratification_overlap", any(term in text for term in ["ratification", "scope overlap", "overlap"]))
    mark("sam_posting_deficiency_signal", "sam_posting_deficiency", any(term in text for term in ["sam posting", "posting deficiency", "award value vs public posting", "not posted"]))
    mark("subcontracting_plan_reporting_signal", "subcontracting_plan_reporting", any(term in text for term in ["subcontracting plan", "ffata", "subaward reporting", "reporting deficiency"]))

    defect_count = sum(
        bool(getattr(rc, attr))
        for attr in [
            "competition_advocate_or_signature_signal",
            "letter_contract_definitization_signal",
            "ratification_overlap_signal",
            "sam_posting_deficiency_signal",
            "subcontracting_plan_reporting_signal",
        ]
    )
    rc.process_defect_score = max(rc.process_defect_score, min(15.0, defect_count * 5.0))


def _populate_claim_status(rc: ReviewCandidate) -> None:
    if not rc.load_bearing_claim_identified:
        rc.load_bearing_claim_corrob_status = "not_testable_publicly"
        return
    if rc.public_record_contradiction_found:
        rc.load_bearing_claim_corrob_status = "contradicted"
        rc.load_bearing_claim_failure_reason = rc.load_bearing_claim_failure_reason or rc.public_record_contradiction_summary
        return
    if (
        "prior" in rc.load_bearing_claim_type
        and rc.prior_prime_contracts_count == 0
        and rc.prior_subaward_records_count == 0
        and {"usaspending_prime_awards", "usaspending_subawards_ffata"} & set(rc.negative_search_sources)
    ):
        rc.load_bearing_claim_corrob_status = "uncorroborated"
        rc.load_bearing_claim_failure_reason = "Public USASpending/FFATA checks did not locate prior federal prime or subaward history for the claimed prior role."
        return
    if rc.required_license_or_registry_checked and not rc.required_license_or_registry_found:
        rc.load_bearing_claim_corrob_status = "uncorroborated"
        rc.load_bearing_claim_failure_reason = "A required public license, registry, or industry identifier was checked but not found."
        return
    if rc.negative_searches_documented:
        rc.load_bearing_claim_corrob_status = "uncorroborated"
        rc.load_bearing_claim_failure_reason = "Relevant public-source searches were documented without corroborating the load-bearing claim."
        return
    if rc.public_corroboration_supports_theory and rc.tier2_eligible_evidence_count:
        rc.load_bearing_claim_corrob_status = "corroborated"
        return
    rc.load_bearing_claim_corrob_status = rc.load_bearing_claim_corrob_status or "not_testable_publicly"


def _reason_codes(rc: ReviewCandidate) -> list[str]:
    codes: list[str] = list(rc.ardent_style_reason_codes)
    if rc.load_bearing_claim_corrob_status in {"uncorroborated", "contradicted"}:
        _append_unique(codes, "UNSUPPORTED_LOAD_BEARING_CLAIM")
    if rc.public_record_contradiction_found:
        _append_unique(codes, "PUBLIC_RECORD_CONTRADICTION")
    if rc.vendor_capability_mismatch:
        _append_unique(codes, "CAPABILITY_SCOPE_MISMATCH")
    if rc.required_license_or_registry_checked and not rc.required_license_or_registry_found:
        _append_unique(codes, "REQUIRED_REGISTRATION_ABSENT")
    if "prior" in rc.load_bearing_claim_type and rc.prior_prime_contracts_count == 0 and rc.prior_subaward_records_count == 0:
        _append_unique(codes, "NO_PRIOR_FEDERAL_HISTORY_FOR_CLAIMED_PRIOR_ROLE")
    if rc.sole_source_or_limited_competition_signal and rc.alternate_source_acknowledged_signal:
        _append_unique(codes, "SOLE_SOURCE_WITH_ALTERNATE_SOURCE_SIGNAL")
    if rc.urgency_or_lack_of_planning_signal:
        _append_unique(codes, "URGENCY_AFTER_PRIOR_PLANNING_SIGNAL")
    if rc.letter_contract_definitization_signal:
        _append_unique(codes, "LETTER_CONTRACT_DEFINITIZATION_RISK")
    if rc.ratification_overlap_signal:
        _append_unique(codes, "RATIFICATION_SCOPE_OVERLAP")
    if rc.public_record_contradiction_type == "sam_vs_state_entity_type":
        _append_unique(codes, "SAM_ENTITY_TYPE_DISCREPANCY")
    if rc.sam_posting_deficiency_signal:
        _append_unique(codes, "SAM_POSTING_DEFICIENCY")
    if rc.cmra_or_home_address_signal and rc.amount_at_issue >= 1_000_000:
        _append_unique(codes, "CMRA_OR_RESIDENTIAL_ADDRESS_FOR_HIGH_SCOPE_CONTRACT")
    if rc.negative_searches_documented:
        _append_unique(codes, "NEGATIVE_SEARCH_STACK_DOCUMENTED")
    if rc.benign_explanation_strength == "weak" or (not rc.benign_explanation_supported and rc.benign_explanations_tested):
        _append_unique(codes, "BENIGN_EXPLANATION_WEAK")
    return codes


def _score(rc: ReviewCandidate) -> float:
    score = 0.0
    if rc.is_dhs_linked:
        score += 10
    if rc.amount_at_issue >= 10_000_000:
        score += 15
    elif rc.amount_at_issue >= 5_000_000:
        score += 10
    elif rc.amount_at_issue >= 1_000_000:
        score += 5
    if rc.load_bearing_claim_identified:
        score += 10
    if rc.load_bearing_claim_corrob_status == "uncorroborated":
        score += 10
    if rc.load_bearing_claim_corrob_status == "contradicted":
        score += 20
    if rc.vendor_capability_mismatch:
        score += 15
    if rc.required_license_or_registry_checked and not rc.required_license_or_registry_found:
        score += 10
    if "NO_PRIOR_FEDERAL_HISTORY_FOR_CLAIMED_PRIOR_ROLE" in rc.ardent_style_reason_codes:
        score += 10
    if rc.sole_source_or_limited_competition_signal or rc.urgency_or_lack_of_planning_signal:
        score += 8
    if rc.alternate_source_acknowledged_signal:
        score += 8
    score += min(15.0, rc.process_defect_score)
    if len(rc.negative_search_sources) >= 3:
        score += 8
    strength = str(rc.benign_explanation_strength or "").lower()
    if rc.benign_explanation_supported or strength == "strong":
        score -= 25
    elif strength == "moderate":
        score -= 10
    return max(0.0, min(100.0, round(score, 2)))


def _generic_web_presence_only(rc: ReviewCandidate) -> bool:
    matched_types = {_source_type(record) for record in rc.evidence_records if _is_matched(record)}
    matched_types.discard("")
    generic_types = {"company_website", "sam_entity", "state_sos"}
    return bool(matched_types) and matched_types <= generic_types and not (
        rc.public_record_contradiction_found
        or rc.vendor_capability_mismatch
        or len(rc.procurement_process_red_flags) >= 2
        or rc.negative_searches_documented
    )


def _high_confidence_gate(rc: ReviewCandidate, min_high_priority_amount: float) -> tuple[bool, str]:
    if not rc.is_dhs_linked:
        return False, "Candidate is not DHS-linked."
    if rc.amount_at_issue < min_high_priority_amount:
        return False, "Amount at issue is below the high-priority threshold."
    if str(rc.false_positive_risk).lower() == "high":
        return False, "False-positive risk is high."
    if rc.same_uei_relationship or rc.same_entity_artifact:
        return False, "Same-UEI or normalized same-entity blocker applies."
    if not rc.load_bearing_claim_identified:
        return False, "No load-bearing public agency/vendor claim was identified."
    if rc.load_bearing_claim_corrob_status not in {"uncorroborated", "contradicted"}:
        return False, "Load-bearing claim was not publicly uncorroborated or contradicted."
    serious_process_items = len(rc.procurement_process_red_flags)
    stacked_signal = (
        rc.public_record_contradiction_found
        or (rc.vendor_capability_mismatch and rc.capability_gap_score >= 50.0)
        or serious_process_items >= 2
    )
    if not stacked_signal:
        return False, "No independent public-record contradiction, capability mismatch, or serious process stack was found."
    if rc.benign_explanation_supported and not (rc.public_record_contradiction_found or rc.process_defect_score >= 10.0):
        return False, "A possible benign explanation is supported without an independent override signal."
    if not rc.negative_searches_documented:
        return False, "Negative searches were not documented across enough checked source types."
    if _generic_web_presence_only(rc):
        return False, "Public evidence only shows generic web, SAM, or entity presence."
    return True, "DHS-linked material candidate with uncorroborated or contradicted load-bearing claim and stacked public-record support for agency-file review."


def _gate_failure_reason_codes(rc: ReviewCandidate, min_high_priority_amount: float) -> list[str]:
    reasons: list[str] = []
    if not rc.is_dhs_linked:
        _append_unique(reasons, "not_dhs_linked")
    if not rc.dhs_component:
        _append_unique(reasons, "missing_dhs_component")
    if not rc.amount_at_issue:
        _append_unique(reasons, "missing_amount_at_issue")
    elif rc.amount_at_issue < min_high_priority_amount:
        _append_unique(reasons, "below_materiality_threshold")
    if not rc.public_corroboration_supports_theory:
        _append_unique(reasons, "public_corroboration_does_not_support_theory")
    if not rc.load_bearing_claim_identified:
        _append_unique(reasons, "no_load_bearing_claim_identified")
    if rc.load_bearing_claim_identified and rc.load_bearing_claim_corrob_status not in {"uncorroborated", "contradicted"}:
        _append_unique(reasons, "load_bearing_claim_not_uncorroborated_or_contradicted")
    if not rc.public_record_contradiction_found:
        _append_unique(reasons, "no_public_record_contradiction")
    if not rc.vendor_capability_mismatch:
        _append_unique(reasons, "no_capability_mismatch")
    if len(rc.procurement_process_red_flags) < 2:
        _append_unique(reasons, "no_procurement_process_stack")
    if not rc.negative_searches_documented:
        _append_unique(reasons, "no_negative_searches_documented")
    if rc.benign_explanation_supported:
        _append_unique(reasons, "benign_explanation_supported")
    if str(rc.false_positive_risk).strip().lower() == "high":
        _append_unique(reasons, "false_positive_risk_high")
    if rc.ardent_style_stack_score < 80:
        _append_unique(reasons, "ardent_style_stack_score_below_threshold")
    if rc.same_uei_relationship or rc.same_entity_artifact:
        _append_unique(reasons, "same_entity_or_same_uei_artifact")
    if _generic_web_presence_only(rc):
        _append_unique(reasons, "generic_web_presence_only")
    return reasons


def _populate_questions(rc: ReviewCandidate) -> None:
    questions = list(rc.agency_file_questions)
    if rc.load_bearing_claim_identified:
        _append_unique(questions, f"What agency-file record supports the load-bearing claim: {rc.load_bearing_claim_text}")
    if rc.public_record_contradiction_found:
        _append_unique(questions, "How does the contract file reconcile the identified public-record contradiction?")
    if rc.vendor_capability_mismatch:
        _append_unique(questions, "What proposal, staffing, license, facility, past-performance, or subcontracting records support the vendor capability asserted for this scope?")
    if rc.procurement_process_red_flags:
        _append_unique(questions, "What acquisition-planning, competition, approval, posting, ratification, or definitization records explain the process signals?")
    _append_unique(questions, "Do invoices, deliverables, acceptance records, and payment records align with the stated scope and performance period?")
    rc.agency_file_questions = questions
    rc.missing_agency_file_questions = list(questions)
    docs = list(rc.documents_to_request)
    for doc in DEFAULT_DOCUMENTS_TO_REQUEST:
        _append_unique(docs, doc)
    rc.documents_to_request = docs
    foia = list(rc.suggested_foia_or_oig_questions)
    _append_unique(foia, "Request contract-file materials sufficient to verify the load-bearing claim, public-record contradiction, vendor capability, and procurement-process signals.")
    _append_unique(foia, "Ask whether any non-public award-file record provides a benign explanation for the public-source discrepancy.")
    rc.suggested_foia_or_oig_questions = foia


def apply_ardent_methodology(
    rc: ReviewCandidate,
    min_high_priority_amount: float = 1_000_000.0,
) -> ReviewCandidate:
    text = _row_text(rc)
    _derive_load_bearing_claim(rc, text)
    _populate_sources_and_negative_searches(rc)
    _populate_contradiction(rc, text)
    _populate_vendor_capability(rc, text)
    _populate_procurement_process(rc, text)
    _populate_claim_status(rc)
    rc.ardent_style_reason_codes = _reason_codes(rc)
    rc.ardent_style_stack_score = max(rc.ardent_style_stack_score, _score(rc))
    gate, reason = _high_confidence_gate(rc, min_high_priority_amount)
    if rc.same_uei_relationship or rc.same_entity_artifact or _generic_web_presence_only(rc):
        gate = False
    rc.high_confidence_public_record_case = bool(gate)
    rc.high_confidence_reason = reason
    rc.high_priority_gate_failure_reasons = _gate_failure_reason_codes(rc, min_high_priority_amount) if not gate else []
    if rc.high_confidence_public_record_case and rc.ardent_style_stack_score >= 80:
        rc.recommended_review_label = "high_priority_agency_file_review_candidate"
        rc.confidence_band = "very_high_public_record_only"
    elif rc.ardent_style_stack_score >= 65 and (rc.public_record_contradiction_found or rc.load_bearing_claim_corrob_status == "contradicted"):
        rc.recommended_review_label = "public_record_contradiction_case"
        rc.confidence_band = "high"
    elif rc.ardent_style_stack_score >= 50:
        rc.recommended_review_label = "deeper_research_needed"
        rc.confidence_band = "medium"
    else:
        rc.recommended_review_label = "tier3_contract_only"
        rc.confidence_band = "low"
    if not rc.high_confidence_public_record_case and rc.recommended_review_label == "high_priority_agency_file_review_candidate":
        rc.recommended_review_label = "public_record_contradiction_case" if rc.ardent_style_stack_score >= 65 else "deeper_research_needed"
    _populate_fact_sections(rc)
    _populate_questions(rc)
    return rc
