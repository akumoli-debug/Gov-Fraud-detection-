"""ReviewCandidate dataclass — the normalized unit of work for the reviewer layer."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class ReviewCandidate:
    # --- identity ---
    candidate_id: str = ""
    entity_name: str = ""
    uei: str = ""
    candidate_type: str = ""

    # --- tier / scoring ---
    anomaly_score: float = 0.0
    current_tier: str = ""
    tier_after_suggested: str = ""
    tier_change_rationale: str = ""
    flag_groups_hit: str = ""
    flags_fired: str = ""
    why_flagged_plain_english: str = ""

    # --- corroboration summary ---
    external_corroboration_found: bool = False
    strongest_corroboration_scope: str = ""
    tier2_eligible_evidence_count: int = 0
    relationship_match_found: bool = False
    exact_award_match_found: bool = False
    anomaly_context_match_found: bool = False
    false_positive_risk: str = ""

    # --- benign / unresolved ---
    benign_explanation_supported: bool = False
    benign_explanation_strength: str = "none"
    benign_explanation_reasons: list[str] = field(default_factory=list)
    possible_innocent_explanations: str = ""
    unresolved_questions: str = ""
    prime_entity_name: str = ""
    subawardee_entity_name: str = ""
    prime_uei: str = ""
    subawardee_uei: str = ""
    prime_address: str = ""
    subawardee_address: str = ""

    # --- reporter-style methodology state ---
    anomaly_detected: bool = False
    identity_checked: bool = False
    identity_confidence: str = "low"
    public_corroboration_found: bool = False
    public_corroboration_supports_theory: bool = False
    benign_explanations_tested: bool = False
    reporter_methodology_stage: str = "anomaly_only"
    methodology_failure_reason: str = ""
    agency_file_questions: list[str] = field(default_factory=list)

    # --- Ardent-style public-record methodology layer ---
    confirmed_public_record_facts: list[str] = field(default_factory=list)
    hypothesis_only_items: list[str] = field(default_factory=list)
    not_found_despite_searching: list[str] = field(default_factory=list)
    negative_searches_documented: bool = False
    negative_search_sources: list[str] = field(default_factory=list)
    public_record_confidence_score: float = 0.0

    load_bearing_claim_identified: bool = False
    load_bearing_claim_text: str = ""
    load_bearing_claim_source: str = ""
    load_bearing_claim_type: str = ""
    load_bearing_claim_corrob_status: str = "not_testable_publicly"
    load_bearing_claim_failure_reason: str = ""

    public_record_contradiction_found: bool = False
    public_record_contradiction_type: str = ""
    public_record_contradiction_summary: str = ""
    contradiction_sources: list[str] = field(default_factory=list)

    vendor_capability_mismatch: bool = False
    expected_operational_capabilities: list[str] = field(default_factory=list)
    observed_operational_footprint: list[str] = field(default_factory=list)
    capability_gap_score: float = 0.0
    capability_gap_reasons: list[str] = field(default_factory=list)
    public_footprint_score: float = 0.0
    linkedin_company_found: bool = False
    linkedin_headcount_observed: str = ""
    website_found: bool = False
    job_listings_found: bool = False
    industry_registration_found: bool = False
    required_license_or_registry_checked: bool = False
    required_license_or_registry_found: bool = False
    physical_office_signal: bool = False
    cmra_or_home_address_signal: bool = False
    prior_prime_contracts_count: int = 0
    prior_subaward_records_count: int = 0
    prior_relevant_past_performance_found: bool = False

    procurement_process_red_flags: list[str] = field(default_factory=list)
    sole_source_or_limited_competition_signal: bool = False
    urgency_or_lack_of_planning_signal: bool = False
    alternate_source_acknowledged_signal: bool = False
    competition_advocate_or_signature_signal: bool = False
    letter_contract_definitization_signal: bool = False
    ratification_overlap_signal: bool = False
    sam_posting_deficiency_signal: bool = False
    subcontracting_plan_reporting_signal: bool = False
    process_defect_score: float = 0.0

    ardent_style_stack_score: float = 0.0
    high_confidence_public_record_case: bool = False
    high_confidence_reason: str = ""
    confidence_band: str = "low"
    recommended_review_label: str = "tier3_contract_only"
    ardent_style_reason_codes: list[str] = field(default_factory=list)
    high_priority_gate_failure_reasons: list[str] = field(default_factory=list)

    documents_to_request: list[str] = field(default_factory=list)
    suggested_foia_or_oig_questions: list[str] = field(default_factory=list)

    source_checklist_completed: list[str] = field(default_factory=list)
    source_checklist_missing: list[str] = field(default_factory=list)
    source_check_depth: str = "none"

    # --- review routing (computed by review_rules) ---
    review_bucket: str = ""        # "tier2_ready" | "tier3_corroborated" | "tier3_contract_only" | "low_priority"
    review_status: str = ""        # "unresolved" | "possible_benign" | "needs_review"
    priority_score: float = 0.0
    priority_label: str = ""
    high_suspicion_score: float = 0.0
    recommended_label: str = ""
    recommended_next_step: str = ""
    key_reasons: list[str] = field(default_factory=list)
    missing_agency_file_questions: list[str] = field(default_factory=list)
    same_uei_relationship: bool = False
    same_entity_artifact: bool = False
    same_uei_different_name: bool = False
    evidence_scope_counts: dict[str, int] = field(default_factory=dict)

    # --- DHS linkage / agency context ---
    agency_name: str = ""
    subagency_name: str = ""
    awarding_office: str = ""
    funding_agency: str = ""
    funding_subagency: str = ""
    parent_award_agency: str = ""
    is_dhs_linked: bool = False
    dhs_component: str = ""
    dhs_link_reason: str = ""

    # --- materiality / high-priority prioritization ---
    amount_at_issue: float = 0.0
    amount_at_issue_source: str = ""
    amount_at_issue_basis: str = ""
    amount_at_issue_award_key: str = ""
    amount_at_issue_piid: str = ""
    matched_prime_award_unique_key: str = ""
    matched_prime_piid: str = ""
    subaward_amount: float = 0.0
    prime_award_total_for_matched_key: float = 0.0
    amount_reconciliation_status: str = ""
    amount_reconciliation_warning: str = ""
    conflicting_prime_or_entity_amount: float = 0.0
    materiality_threshold: float = 1_000_000.0
    meets_materiality_threshold: bool = False
    materiality_reason: str = "No supported amount-at-issue field found."

    # --- evidence summary (computed by evidence_index) ---
    checked_source_count: int = 0
    matched_source_count: int = 0
    top_evidence_snippets: list[str] = field(default_factory=list)
    evidence_records: list[dict[str, Any]] = field(default_factory=list)

    # --- deeper public research plan ---
    deeper_research_needed: bool = False
    deeper_research_reason: str = ""
    deeper_research_queries: list[str] = field(default_factory=list)
    deeper_research_sources_to_check: list[str] = field(default_factory=list)
    unresolved_research_gaps: list[str] = field(default_factory=list)
    public_research_depth: str = "standard"
    unseen_risk_indicators: list[str] = field(default_factory=list)

    # --- raw row for passthrough ---
    raw: dict[str, Any] = field(default_factory=dict)

    # --- reviewer packet path (set by exports) ---
    packet_path: str = ""


def from_enriched_row(row: dict[str, Any]) -> ReviewCandidate:
    """Build a ReviewCandidate from one row of the enriched CSV."""

    def s(key: str, *aliases: str) -> str:
        for k in (key, *aliases):
            v = row.get(k)
            if v is not None and str(v).strip() not in ("", "nan", "None"):
                return str(v).strip()
        return ""

    def b(key: str) -> bool:
        val = str(row.get(key, "")).strip().lower()
        return val in ("true", "1", "yes", "y")

    def f(key: str, *aliases: str) -> float:
        for k in (key, *aliases):
            try:
                v = row.get(k)
                if v is not None and str(v).strip() not in ("", "nan", "None"):
                    return float(v)
            except (ValueError, TypeError):
                pass
        return 0.0

    def i(key: str) -> int:
        try:
            v = row.get(key)
            if v is not None:
                return int(float(str(v)))
        except (ValueError, TypeError):
            pass
        return 0

    def items(key: str) -> list[str]:
        raw = s(key)
        if not raw:
            return []
        return [part.strip() for part in raw.replace("|", ";").split(";") if part.strip()]

    return ReviewCandidate(
        candidate_id=s("candidate_id"),
        entity_name=s("entity_name"),
        uei=s("uei", "entity_uei"),
        candidate_type=s("candidate_type"),
        anomaly_score=f("anomaly_score"),
        current_tier=s("current_tier"),
        tier_after_suggested=s("tier_after_suggested"),
        tier_change_rationale=s("tier_change_rationale"),
        flag_groups_hit=s("flag_groups_hit"),
        flags_fired=s("flags_fired"),
        why_flagged_plain_english=s("why_flagged_plain_english"),
        external_corroboration_found=b("external_corroboration_found"),
        strongest_corroboration_scope=s("strongest_corroboration_scope"),
        tier2_eligible_evidence_count=i("tier2_eligible_evidence_count"),
        relationship_match_found=b("relationship_match_found"),
        exact_award_match_found=b("exact_award_match_found"),
        anomaly_context_match_found=b("anomaly_context_match_found"),
        false_positive_risk=s("false_positive_risk"),
        benign_explanation_supported=b("benign_explanation_supported"),
        benign_explanation_strength=s("benign_explanation_strength") or "none",
        possible_innocent_explanations=s("possible_innocent_explanations"),
        unresolved_questions=s("unresolved_questions"),
        prime_entity_name=s("prime_entity_name"),
        subawardee_entity_name=s("subawardee_entity_name"),
        prime_uei=s("prime_uei"),
        subawardee_uei=s("subawardee_uei"),
        prime_address=s("prime_address", "prime_entity_address"),
        subawardee_address=s("subawardee_address", "subawardee_entity_address"),
        anomaly_detected=b("anomaly_detected"),
        identity_checked=b("identity_checked"),
        identity_confidence=s("identity_confidence") or "low",
        public_corroboration_found=b("public_corroboration_found"),
        public_corroboration_supports_theory=b("public_corroboration_supports_theory"),
        benign_explanations_tested=b("benign_explanations_tested"),
        reporter_methodology_stage=s("reporter_methodology_stage") or "anomaly_only",
        methodology_failure_reason=s("methodology_failure_reason"),
        agency_name=s("agency_name", "awarding_agency_name", "awarding_agency", "prime_award_awarding_agency_name"),
        subagency_name=s("subagency_name", "awarding_sub_agency_name", "awarding_subagency_name", "prime_award_awarding_sub_agency_name"),
        awarding_office=s("awarding_office", "awarding_office_name", "prime_award_awarding_office_name"),
        funding_agency=s("funding_agency", "funding_agency_name", "prime_award_funding_agency_name"),
        funding_subagency=s("funding_subagency", "funding_sub_agency_name", "prime_award_funding_sub_agency_name"),
        parent_award_agency=s("parent_award_agency", "parent_award_awarding_agency_name"),
        is_dhs_linked=b("is_dhs_linked"),
        dhs_component=s("dhs_component"),
        dhs_link_reason=s("dhs_link_reason"),
        amount_at_issue=f("amount_at_issue"),
        amount_at_issue_source=s("amount_at_issue_source"),
        amount_at_issue_basis=s("amount_at_issue_basis"),
        amount_at_issue_award_key=s("amount_at_issue_award_key"),
        amount_at_issue_piid=s("amount_at_issue_piid"),
        matched_prime_award_unique_key=s("matched_prime_award_unique_key", "prime_award_unique_key", "contract_award_unique_key"),
        matched_prime_piid=s("matched_prime_piid", "prime_award_piid", "piid"),
        subaward_amount=f("subaward_amount", "_subaward_amount", "raw_subaward_amount"),
        prime_award_total_for_matched_key=f("prime_award_total_for_matched_key", "best_available_prime_value"),
        amount_reconciliation_status=s("amount_reconciliation_status"),
        amount_reconciliation_warning=s("amount_reconciliation_warning"),
        conflicting_prime_or_entity_amount=f("conflicting_prime_or_entity_amount"),
        materiality_threshold=f("materiality_threshold") or 1_000_000.0,
        meets_materiality_threshold=b("meets_materiality_threshold"),
        materiality_reason=s("materiality_reason"),
        deeper_research_needed=b("deeper_research_needed"),
        deeper_research_reason=s("deeper_research_reason"),
        unresolved_research_gaps=items("unresolved_research_gaps"),
        public_research_depth=s("public_research_depth") or "standard",
        confirmed_public_record_facts=items("confirmed_public_record_facts"),
        hypothesis_only_items=items("hypothesis_only_items"),
        not_found_despite_searching=items("not_found_despite_searching"),
        negative_searches_documented=b("negative_searches_documented"),
        negative_search_sources=items("negative_search_sources"),
        public_record_confidence_score=f("public_record_confidence_score"),
        load_bearing_claim_identified=b("load_bearing_claim_identified"),
        load_bearing_claim_text=s("load_bearing_claim_text"),
        load_bearing_claim_source=s("load_bearing_claim_source"),
        load_bearing_claim_type=s("load_bearing_claim_type"),
        load_bearing_claim_corrob_status=s("load_bearing_claim_corrob_status") or "not_testable_publicly",
        load_bearing_claim_failure_reason=s("load_bearing_claim_failure_reason"),
        public_record_contradiction_found=b("public_record_contradiction_found"),
        public_record_contradiction_type=s("public_record_contradiction_type"),
        public_record_contradiction_summary=s("public_record_contradiction_summary"),
        contradiction_sources=items("contradiction_sources"),
        vendor_capability_mismatch=b("vendor_capability_mismatch"),
        expected_operational_capabilities=items("expected_operational_capabilities"),
        observed_operational_footprint=items("observed_operational_footprint"),
        capability_gap_score=f("capability_gap_score"),
        capability_gap_reasons=items("capability_gap_reasons"),
        public_footprint_score=f("public_footprint_score"),
        linkedin_company_found=b("linkedin_company_found"),
        linkedin_headcount_observed=s("linkedin_headcount_observed", "linkedin_manual_headcount_observed"),
        website_found=b("website_found"),
        job_listings_found=b("job_listings_found"),
        industry_registration_found=b("industry_registration_found"),
        required_license_or_registry_checked=b("required_license_or_registry_checked"),
        required_license_or_registry_found=b("required_license_or_registry_found"),
        physical_office_signal=b("physical_office_signal"),
        cmra_or_home_address_signal=b("cmra_or_home_address_signal"),
        prior_prime_contracts_count=i("prior_prime_contracts_count"),
        prior_subaward_records_count=i("prior_subaward_records_count"),
        prior_relevant_past_performance_found=b("prior_relevant_past_performance_found"),
        procurement_process_red_flags=items("procurement_process_red_flags"),
        sole_source_or_limited_competition_signal=b("sole_source_or_limited_competition_signal"),
        urgency_or_lack_of_planning_signal=b("urgency_or_lack_of_planning_signal"),
        alternate_source_acknowledged_signal=b("alternate_source_acknowledged_signal"),
        competition_advocate_or_signature_signal=b("competition_advocate_or_signature_signal"),
        letter_contract_definitization_signal=b("letter_contract_definitization_signal"),
        ratification_overlap_signal=b("ratification_overlap_signal"),
        sam_posting_deficiency_signal=b("sam_posting_deficiency_signal"),
        subcontracting_plan_reporting_signal=b("subcontracting_plan_reporting_signal"),
        process_defect_score=f("process_defect_score"),
        ardent_style_stack_score=f("ardent_style_stack_score"),
        high_confidence_public_record_case=b("high_confidence_public_record_case"),
        high_confidence_reason=s("high_confidence_reason"),
        confidence_band=s("confidence_band") or "low",
        recommended_review_label=s("recommended_review_label") or "tier3_contract_only",
        ardent_style_reason_codes=items("ardent_style_reason_codes"),
        high_priority_gate_failure_reasons=items("high_priority_gate_failure_reasons"),
        documents_to_request=items("documents_to_request"),
        suggested_foia_or_oig_questions=items("suggested_foia_or_oig_questions"),
        source_checklist_completed=items("source_checklist_completed"),
        source_checklist_missing=items("source_checklist_missing"),
        source_check_depth=s("source_check_depth") or "none",
        raw=dict(row),
    )
