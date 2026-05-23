"""Write reviewer outputs: queue CSV, summary MD, index JSON, run manifest, packets."""

from __future__ import annotations

import csv
import json
import logging
import os
from datetime import datetime, timezone
from typing import Any

from .models import ReviewCandidate
from .packet_builder import build_packet
from .safety import check as safety_check, redact_restricted
from .ardent_methodology import SAFE_CONCLUSION
from .dhs_linkage import infer_dhs_component
from src.amount_reconciliation import WARNING_COLUMNS

logger = logging.getLogger(__name__)

_QUEUE_COLUMNS = [
    "priority_rank",
    "candidate_id",
    "entity_name",
    "uei",
    "candidate_type",
    "review_bucket",
    "review_status",
    "agency_name",
    "subagency_name",
    "awarding_office",
    "funding_agency",
    "funding_subagency",
    "parent_award_agency",
    "is_dhs_linked",
    "dhs_component",
    "dhs_link_reason",
    "priority_score",
    "priority_label",
    "anomaly_score",
    "high_suspicion_score",
    "amount_at_issue",
    "amount_at_issue_source",
    "amount_at_issue_basis",
    "amount_at_issue_award_key",
    "amount_at_issue_piid",
    "matched_prime_award_unique_key",
    "matched_prime_piid",
    "subaward_amount",
    "prime_award_total_for_matched_key",
    "amount_reconciliation_status",
    "amount_reconciliation_warning",
    "conflicting_prime_or_entity_amount",
    "materiality_threshold",
    "meets_materiality_threshold",
    "materiality_reason",
    "current_tier",
    "tier_after_suggested",
    "external_corroboration_found",
    "anomaly_detected",
    "identity_checked",
    "identity_confidence",
    "public_corroboration_found",
    "public_corroboration_supports_theory",
    "benign_explanations_tested",
    "benign_explanation_strength",
    "reporter_methodology_stage",
    "methodology_failure_reason",
    "strongest_corroboration_scope",
    "tier2_eligible_evidence_count",
    "exact_award_match_found",
    "relationship_match_found",
    "anomaly_context_match_found",
    "checked_source_count",
    "matched_source_count",
    "false_positive_risk",
    "benign_explanation_supported",
    "benign_explanation_reasons",
    "recommended_label",
    "recommended_next_step",
    "key_reasons",
    "agency_file_questions",
    "deeper_research_needed",
    "deeper_research_reason",
    "deeper_research_queries",
    "deeper_research_sources_to_check",
    "unresolved_research_gaps",
    "public_research_depth",
    "unseen_risk_indicators",
    "ardent_style_stack_score",
    "high_confidence_public_record_case",
    "high_confidence_reason",
    "confidence_band",
    "recommended_review_label",
    "ardent_style_reason_codes",
    "high_priority_gate_failure_reasons",
    "load_bearing_claim_identified",
    "load_bearing_claim_text",
    "load_bearing_claim_type",
    "load_bearing_claim_corrob_status",
    "public_record_contradiction_found",
    "public_record_contradiction_type",
    "vendor_capability_mismatch",
    "capability_gap_score",
    "negative_searches_documented",
    "negative_search_sources",
    "source_check_depth",
    "packet_path",
]

_HIGH_PRIORITY_COLUMNS = [
    "rank",
    "candidate_id",
    "entity_name",
    "candidate_type",
    "review_bucket",
    "review_status",
    "agency_name",
    "subagency_name",
    "awarding_office",
    "funding_agency",
    "funding_subagency",
    "is_dhs_linked",
    "dhs_component",
    "dhs_link_reason",
    "priority_score",
    "high_suspicion_score",
    "amount_at_issue",
    "amount_at_issue_source",
    "amount_at_issue_basis",
    "amount_at_issue_award_key",
    "amount_at_issue_piid",
    "subaward_amount",
    "prime_award_total_for_matched_key",
    "amount_reconciliation_status",
    "amount_reconciliation_warning",
    "anomaly_score",
    "reporter_methodology_stage",
    "public_corroboration_supports_theory",
    "tier2_eligible_evidence_count",
    "strongest_corroboration_scope",
    "false_positive_risk",
    "benign_explanation_supported",
    "benign_explanation_strength",
    "key_reasons",
    "deeper_research_needed",
    "deeper_research_queries",
    "agency_file_questions",
    "ardent_style_stack_score",
    "high_confidence_public_record_case",
    "high_confidence_reason",
    "confidence_band",
    "recommended_review_label",
    "ardent_style_reason_codes",
    "load_bearing_claim_text",
    "load_bearing_claim_type",
    "load_bearing_claim_corrob_status",
    "high_priority_gate_failure_reasons",
    "public_record_contradiction_type",
    "vendor_capability_mismatch",
    "capability_gap_score",
    "negative_search_sources",
    "packet_path",
]


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _raw_first(rc: ReviewCandidate, *keys: str) -> str:
    lower_map = {str(key).lower(): key for key in (rc.raw or {})}
    for key in keys:
        actual = lower_map.get(key.lower())
        value = (rc.raw or {}).get(actual) if actual is not None else None
        text = str(value or "").strip()
        if text and text.lower() not in {"nan", "none", "null"}:
            return text
    return ""


def _bool_count(candidates: list[ReviewCandidate], attr: str) -> int:
    return sum(1 for rc in candidates if bool(getattr(rc, attr, False)))


def _value_counts(values: list[Any]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for value in values:
        key = str(value if value is not None else "").strip() or "(blank)"
        counts[key] = counts.get(key, 0) + 1
    return dict(sorted(counts.items(), key=lambda item: (-item[1], item[0])))


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = (len(ordered) - 1) * pct
    lo = int(idx)
    hi = min(lo + 1, len(ordered) - 1)
    frac = idx - lo
    return round(ordered[lo] * (1 - frac) + ordered[hi] * frac, 2)


def _ardent_distribution(candidates: list[ReviewCandidate]) -> dict[str, float]:
    values = [float(rc.ardent_style_stack_score or 0.0) for rc in candidates]
    if not values:
        return {"min": 0.0, "p50": 0.0, "p75": 0.0, "p90": 0.0, "p95": 0.0, "max": 0.0}
    return {
        "min": round(min(values), 2),
        "p50": _percentile(values, 0.50),
        "p75": _percentile(values, 0.75),
        "p90": _percentile(values, 0.90),
        "p95": _percentile(values, 0.95),
        "max": round(max(values), 2),
    }


def _likely_dhs_linked(rc: ReviewCandidate) -> bool:
    if rc.is_dhs_linked:
        return True
    text = " ".join(
        part
        for part in [
            rc.agency_name,
            rc.subagency_name,
            rc.awarding_office,
            rc.funding_agency,
            rc.funding_subagency,
            rc.parent_award_agency,
            rc.dhs_component,
            rc.dhs_link_reason,
            _raw_first(rc, "dhs_contract", "dhs_component", "agencies", "prime_award_piid", "award_id", "piid"),
            _raw_first(rc, "prime_award_base_transaction_description", "subaward_description", "award_description", "description"),
        ]
        if part
    )
    component, _ = infer_dhs_component(text)
    return bool(component)


def _rc_to_queue_row(rc: ReviewCandidate, rank: int) -> dict[str, Any]:
    return {
        "priority_rank": rank,
        "candidate_id": rc.candidate_id,
        "entity_name": rc.entity_name,
        "uei": rc.uei,
        "candidate_type": rc.candidate_type,
        "review_bucket": rc.review_bucket,
        "review_status": rc.review_status,
        "agency_name": rc.agency_name,
        "subagency_name": rc.subagency_name,
        "awarding_office": rc.awarding_office,
        "funding_agency": rc.funding_agency,
        "funding_subagency": rc.funding_subagency,
        "parent_award_agency": rc.parent_award_agency,
        "is_dhs_linked": rc.is_dhs_linked,
        "dhs_component": rc.dhs_component,
        "dhs_link_reason": rc.dhs_link_reason,
        "priority_score": rc.priority_score,
        "priority_label": rc.priority_label,
        "anomaly_score": rc.anomaly_score,
        "high_suspicion_score": rc.high_suspicion_score,
        "amount_at_issue": rc.amount_at_issue,
        "amount_at_issue_source": rc.amount_at_issue_source,
        "amount_at_issue_basis": rc.amount_at_issue_basis,
        "amount_at_issue_award_key": rc.amount_at_issue_award_key,
        "amount_at_issue_piid": rc.amount_at_issue_piid,
        "matched_prime_award_unique_key": rc.matched_prime_award_unique_key,
        "matched_prime_piid": rc.matched_prime_piid,
        "subaward_amount": rc.subaward_amount,
        "prime_award_total_for_matched_key": rc.prime_award_total_for_matched_key,
        "amount_reconciliation_status": rc.amount_reconciliation_status,
        "amount_reconciliation_warning": rc.amount_reconciliation_warning,
        "conflicting_prime_or_entity_amount": rc.conflicting_prime_or_entity_amount,
        "materiality_threshold": rc.materiality_threshold,
        "meets_materiality_threshold": rc.meets_materiality_threshold,
        "materiality_reason": rc.materiality_reason,
        "current_tier": rc.current_tier,
        "tier_after_suggested": rc.tier_after_suggested,
        "external_corroboration_found": rc.external_corroboration_found,
        "anomaly_detected": rc.anomaly_detected,
        "identity_checked": rc.identity_checked,
        "identity_confidence": rc.identity_confidence,
        "public_corroboration_found": rc.public_corroboration_found,
        "public_corroboration_supports_theory": rc.public_corroboration_supports_theory,
        "benign_explanations_tested": rc.benign_explanations_tested,
        "benign_explanation_strength": rc.benign_explanation_strength,
        "reporter_methodology_stage": rc.reporter_methodology_stage,
        "methodology_failure_reason": rc.methodology_failure_reason,
        "strongest_corroboration_scope": rc.strongest_corroboration_scope,
        "tier2_eligible_evidence_count": rc.tier2_eligible_evidence_count,
        "exact_award_match_found": rc.exact_award_match_found,
        "relationship_match_found": rc.relationship_match_found,
        "anomaly_context_match_found": rc.anomaly_context_match_found,
        "checked_source_count": rc.checked_source_count,
        "matched_source_count": rc.matched_source_count,
        "false_positive_risk": rc.false_positive_risk,
        "benign_explanation_supported": rc.benign_explanation_supported,
        "benign_explanation_reasons": "; ".join(rc.benign_explanation_reasons),
        "recommended_label": rc.recommended_label,
        "recommended_next_step": rc.recommended_next_step,
        "key_reasons": "; ".join(rc.key_reasons),
        "agency_file_questions": "; ".join(rc.agency_file_questions or rc.missing_agency_file_questions),
        "deeper_research_needed": rc.deeper_research_needed,
        "deeper_research_reason": rc.deeper_research_reason,
        "deeper_research_queries": "; ".join(rc.deeper_research_queries),
        "deeper_research_sources_to_check": "; ".join(rc.deeper_research_sources_to_check),
        "unresolved_research_gaps": "; ".join(rc.unresolved_research_gaps),
        "public_research_depth": rc.public_research_depth,
        "unseen_risk_indicators": "; ".join(rc.unseen_risk_indicators),
        "ardent_style_stack_score": rc.ardent_style_stack_score,
        "high_confidence_public_record_case": rc.high_confidence_public_record_case,
        "high_confidence_reason": rc.high_confidence_reason,
        "confidence_band": rc.confidence_band,
        "recommended_review_label": rc.recommended_review_label,
        "ardent_style_reason_codes": "; ".join(rc.ardent_style_reason_codes),
        "high_priority_gate_failure_reasons": "; ".join(rc.high_priority_gate_failure_reasons),
        "load_bearing_claim_identified": rc.load_bearing_claim_identified,
        "load_bearing_claim_text": rc.load_bearing_claim_text,
        "load_bearing_claim_type": rc.load_bearing_claim_type,
        "load_bearing_claim_corrob_status": rc.load_bearing_claim_corrob_status,
        "public_record_contradiction_found": rc.public_record_contradiction_found,
        "public_record_contradiction_type": rc.public_record_contradiction_type,
        "vendor_capability_mismatch": rc.vendor_capability_mismatch,
        "capability_gap_score": rc.capability_gap_score,
        "negative_searches_documented": rc.negative_searches_documented,
        "negative_search_sources": "; ".join(rc.negative_search_sources),
        "source_check_depth": rc.source_check_depth,
        "packet_path": rc.packet_path,
    }


def write_reviewer_queue(candidates: list[ReviewCandidate], output_dir: str) -> str:
    path = os.path.join(output_dir, "reviewer_queue.csv")
    sorted_candidates = sorted(candidates, key=lambda c: c.priority_score, reverse=True)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=_QUEUE_COLUMNS)
        writer.writeheader()
        for rank, rc in enumerate(sorted_candidates, start=1):
            writer.writerow(_rc_to_queue_row(rc, rank))
    logger.info("Wrote reviewer queue: %s (%d rows)", path, len(candidates))
    return path


def _rc_to_high_priority_row(rc: ReviewCandidate, rank: int) -> dict[str, Any]:
    return {
        "rank": rank,
        "candidate_id": rc.candidate_id,
        "entity_name": rc.entity_name,
        "candidate_type": rc.candidate_type,
        "review_bucket": rc.review_bucket,
        "review_status": rc.review_status,
        "agency_name": rc.agency_name,
        "subagency_name": rc.subagency_name,
        "awarding_office": rc.awarding_office,
        "funding_agency": rc.funding_agency,
        "funding_subagency": rc.funding_subagency,
        "is_dhs_linked": rc.is_dhs_linked,
        "dhs_component": rc.dhs_component,
        "dhs_link_reason": rc.dhs_link_reason,
        "priority_score": rc.priority_score,
        "high_suspicion_score": rc.high_suspicion_score,
        "amount_at_issue": rc.amount_at_issue,
        "amount_at_issue_source": rc.amount_at_issue_source,
        "amount_at_issue_basis": rc.amount_at_issue_basis,
        "amount_at_issue_award_key": rc.amount_at_issue_award_key,
        "amount_at_issue_piid": rc.amount_at_issue_piid,
        "subaward_amount": rc.subaward_amount,
        "prime_award_total_for_matched_key": rc.prime_award_total_for_matched_key,
        "amount_reconciliation_status": rc.amount_reconciliation_status,
        "amount_reconciliation_warning": rc.amount_reconciliation_warning,
        "anomaly_score": rc.anomaly_score,
        "reporter_methodology_stage": rc.reporter_methodology_stage,
        "public_corroboration_supports_theory": rc.public_corroboration_supports_theory,
        "tier2_eligible_evidence_count": rc.tier2_eligible_evidence_count,
        "strongest_corroboration_scope": rc.strongest_corroboration_scope,
        "false_positive_risk": rc.false_positive_risk,
        "benign_explanation_supported": rc.benign_explanation_supported,
        "benign_explanation_strength": rc.benign_explanation_strength,
        "key_reasons": "; ".join(rc.key_reasons),
        "deeper_research_needed": rc.deeper_research_needed,
        "deeper_research_queries": "; ".join(rc.deeper_research_queries),
        "agency_file_questions": "; ".join(rc.agency_file_questions or rc.missing_agency_file_questions),
        "ardent_style_stack_score": rc.ardent_style_stack_score,
        "high_confidence_public_record_case": rc.high_confidence_public_record_case,
        "high_confidence_reason": rc.high_confidence_reason,
        "confidence_band": rc.confidence_band,
        "recommended_review_label": rc.recommended_review_label,
        "ardent_style_reason_codes": "; ".join(rc.ardent_style_reason_codes),
        "load_bearing_claim_text": rc.load_bearing_claim_text,
        "load_bearing_claim_type": rc.load_bearing_claim_type,
        "load_bearing_claim_corrob_status": rc.load_bearing_claim_corrob_status,
        "high_priority_gate_failure_reasons": "; ".join(rc.high_priority_gate_failure_reasons),
        "public_record_contradiction_type": rc.public_record_contradiction_type,
        "vendor_capability_mismatch": rc.vendor_capability_mismatch,
        "capability_gap_score": rc.capability_gap_score,
        "negative_search_sources": "; ".join(rc.negative_search_sources),
        "packet_path": rc.packet_path,
    }


def _high_priority_candidates(
    candidates: list[ReviewCandidate],
    min_high_priority_amount: float = 1_000_000.0,
) -> list[ReviewCandidate]:
    eligible = [
        rc
        for rc in candidates
        if rc.is_dhs_linked
        and rc.amount_at_issue >= min_high_priority_amount
        and rc.high_confidence_public_record_case
        and rc.recommended_review_label == "high_priority_agency_file_review_candidate"
        and str(rc.false_positive_risk).strip().lower() != "high"
        and (not rc.benign_explanation_supported or rc.public_record_contradiction_found or rc.process_defect_score >= 10.0)
        and not rc.same_uei_relationship
        and not rc.same_entity_artifact
    ]
    return sorted(
        eligible,
        key=lambda c: (c.ardent_style_stack_score, c.high_suspicion_score, c.priority_score),
        reverse=True,
    )


def _md_list(values: list[str], empty: str = "_None documented._", limit: int | None = None) -> list[str]:
    selected = values[:limit] if limit else values
    return [f"- {value}" for value in selected] if selected else [empty]


def _candidate_memo_lines(rc: ReviewCandidate, rank: int | None = None) -> list[str]:
    title = f"## {rank}. {rc.candidate_id} — {rc.entity_name}" if rank else f"## {rc.candidate_id} — {rc.entity_name}"
    lines = [
        title,
        "",
        "### Candidate identity",
        f"- Entity / relationship: {rc.entity_name or 'Unresolved'}",
        f"- UEI: {rc.uei or rc.subawardee_uei or rc.prime_uei or 'Unresolved'}",
        f"- Candidate type: {rc.candidate_type or 'Unresolved'}",
        "",
        "### Award / relationship details",
        f"- Amount at issue: ${rc.amount_at_issue:,.2f}",
        f"- Amount source: {rc.amount_at_issue_source or 'Unresolved'}",
        f"- DHS component: {rc.dhs_component or 'DHS-linked, component unresolved'}",
        f"- Agency: {rc.agency_name or rc.subagency_name or 'Unresolved'}",
        "",
        "### Why it was flagged",
        *(_md_list(rc.key_reasons, "_No key reason text generated._", limit=8)),
        f"- Ardent-style stack score: {rc.ardent_style_stack_score:.2f} / 100",
        f"- Confidence band: {rc.confidence_band}",
        f"- Reason codes: {'; '.join(rc.ardent_style_reason_codes) if rc.ardent_style_reason_codes else 'None generated'}",
        "",
        "### Load-bearing claim tested",
        f"- Claim type: {rc.load_bearing_claim_type or 'Unresolved'}",
        f"- Claim source: {rc.load_bearing_claim_source or 'Unresolved'}",
        f"- Claim text: {rc.load_bearing_claim_text or 'Unresolved'}",
        f"- Public corroboration status: {rc.load_bearing_claim_corrob_status}",
        f"- Failure reason: {rc.load_bearing_claim_failure_reason or 'None documented'}",
        "",
        "### Confirmed via public records",
        *(_md_list(rc.confirmed_public_record_facts, limit=12)),
        "",
        "### Hypothesis only — requires verification",
        *(_md_list(rc.hypothesis_only_items, limit=12)),
        "",
        "### Public-record contradiction or unsupported claim",
        f"- Public-record contradiction found: {rc.public_record_contradiction_found}",
        f"- Type: {rc.public_record_contradiction_type or 'None documented'}",
        f"- Summary: {rc.public_record_contradiction_summary or rc.load_bearing_claim_failure_reason or 'Unsupported claim or contradiction not independently summarized.'}",
        f"- Sources: {'; '.join(rc.contradiction_sources) if rc.contradiction_sources else 'None documented'}",
        "",
        "### Vendor capability / operational footprint review",
        f"- Vendor capability mismatch: {rc.vendor_capability_mismatch}",
        f"- Capability gap score: {rc.capability_gap_score:.2f}",
        f"- Public footprint score: {rc.public_footprint_score:.2f}",
        *(_md_list(rc.capability_gap_reasons, "_No capability gap reasons documented._", limit=8)),
        "",
        "### Procurement-process concerns",
        *(_md_list(rc.procurement_process_red_flags, "_No procurement-process concerns documented._", limit=10)),
        f"- Process defect score: {rc.process_defect_score:.2f}",
        "",
        "### Not found despite searching",
        *(_md_list(rc.not_found_despite_searching, "_No checked negative searches documented._", limit=12)),
        "",
        "### Possible benign explanations tested",
        f"- Benign explanation supported: {rc.benign_explanation_supported}",
        f"- Benign explanation strength: {rc.benign_explanation_strength or 'none'}",
        *(_md_list(rc.benign_explanation_reasons, "_No benign explanation reasons documented._", limit=8)),
        "",
        "### Why benign explanations are weak/unclear",
        f"- {rc.high_confidence_reason or 'Requires agency-file verification; public records do not resolve the load-bearing questions.'}",
        "",
        "### Agency-file questions",
        *(_md_list(rc.agency_file_questions or rc.missing_agency_file_questions, limit=12)),
        "",
        "### Documents to request",
        *(_md_list(rc.documents_to_request, limit=12)),
        "",
        "### Suggested FOIA or OIG questions",
        *(_md_list(rc.suggested_foia_or_oig_questions, limit=8)),
        "",
        "### Safe conclusion",
        SAFE_CONCLUSION,
        "",
    ]
    return lines


def write_high_priority_agency_file_review(
    candidates: list[ReviewCandidate],
    output_dir: str,
    strict_safety: bool = False,
    min_high_priority_amount: float = 1_000_000.0,
) -> tuple[str, str]:
    selected = _high_priority_candidates(candidates, min_high_priority_amount=min_high_priority_amount)
    csv_path = os.path.join(output_dir, "high_priority_agency_file_review.csv")
    with open(csv_path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=_HIGH_PRIORITY_COLUMNS)
        writer.writeheader()
        for rank, rc in enumerate(selected, start=1):
            writer.writerow(_rc_to_high_priority_row(rc, rank))

    lines = [
        "# High-Priority Agency-File Review",
        "",
        "This export contains DHS-only material agency-file review candidates that passed the Ardent-style public-record stack gate. It separates confirmed public-record facts from hypotheses and does not establish any final conclusion.",
        "",
        f"**Minimum amount at issue:** ${min_high_priority_amount:,.0f}",
        "",
        "| Rank | Candidate ID | Entity | DHS Component | Amount at Issue | Ardent Stack Score | Confidence | Key Reasons | Packet |",
        "|---|---|---|---|---:|---:|---|---|---|",
    ]
    for rank, rc in enumerate(selected[:25], start=1):
        reasons = "; ".join(rc.key_reasons)[:160]
        lines.append(
            f"| {rank} | {rc.candidate_id} | {rc.entity_name[:45]} | {rc.dhs_component or 'DHS-linked'} | ${rc.amount_at_issue:,.2f} | {rc.ardent_style_stack_score:.2f} | {rc.confidence_band} | {reasons} | {rc.packet_path} |"
        )
    if not selected:
        lines.append("| - | No DHS-linked candidates survived the high-priority public-source false-positive and materiality gates. | - | - | - | - | - | - | - | - |")
    lines.extend(
        [
            "",
            "## Candidate Memos",
            "",
        ]
    )
    for rank, rc in enumerate(selected, start=1):
        lines.extend(_candidate_memo_lines(rc, rank))
    text = redact_restricted("\n".join(lines))
    safety_check(text, strict=strict_safety, context="high_priority_agency_file_review")
    md_path = os.path.join(output_dir, "high_priority_agency_file_review.md")
    with open(md_path, "w", encoding="utf-8") as fh:
        fh.write(text)
    logger.info("Wrote high-priority agency-file review: %s and %s", csv_path, md_path)
    return csv_path, md_path


def write_high_priority_dhs_agency_file_review(
    candidates: list[ReviewCandidate],
    output_dir: str,
    strict_safety: bool = False,
    min_high_priority_amount: float = 1_000_000.0,
) -> tuple[str, str]:
    selected = _high_priority_candidates(candidates, min_high_priority_amount=min_high_priority_amount)
    csv_path = os.path.join(output_dir, "high_priority_dhs_agency_file_review.csv")
    with open(csv_path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=_HIGH_PRIORITY_COLUMNS)
        writer.writeheader()
        for rank, rc in enumerate(selected, start=1):
            writer.writerow(_rc_to_high_priority_row(rc, rank))

    lines = [
        "# High-Priority DHS Agency-File Review",
        "",
        "This DHS public-source procurement-integrity output lists Ardent-style agency-file review candidates only. Confirmation requires agency files/non-public records. Tier 1 is never automatic.",
        "",
        f"**Minimum amount at issue:** ${min_high_priority_amount:,.0f}",
        "",
        "| Rank | Candidate ID | Entity | DHS Component | Amount at Issue | Ardent Stack Score | Research Plan | Packet |",
        "|---|---|---|---|---:|---:|---|---|",
    ]
    for rank, rc in enumerate(selected[:10], start=1):
        research = rc.deeper_research_reason or "DHS agency-file review and public-source validation required."
        lines.append(
            f"| {rank} | {rc.candidate_id} | {rc.entity_name[:45]} | {rc.dhs_component or 'DHS-linked'} | ${rc.amount_at_issue:,.2f} | {rc.ardent_style_stack_score:.2f} | {research[:180]} | {rc.packet_path} |"
        )
    if not selected:
        lines.append("| - | No DHS-linked candidates survived the high-priority public-source false-positive and materiality gates. | - | - | - | - | - | - |")
    lines.extend(
        [
            "",
            "## Methodology Guardrails",
            "",
            "- Candidates must be DHS-linked, meet the dollar threshold, identify a load-bearing claim, and document negative public searches.",
            "- High-priority labels require a public-record contradiction, a scope-tied capability mismatch, or multiple serious procurement-process signals.",
            "- DHS linkage and materiality can justify deeper public-source research, but they do not create Tier 2 by themselves.",
            "- Confirmation requires agency files/non-public records.",
            "",
            "## Candidate Memos",
            "",
        ]
    )
    for rank, rc in enumerate(selected, start=1):
        lines.extend(_candidate_memo_lines(rc, rank))
    text = redact_restricted("\n".join(lines))
    safety_check(text, strict=strict_safety, context="high_priority_dhs_agency_file_review")
    md_path = os.path.join(output_dir, "high_priority_dhs_agency_file_review.md")
    with open(md_path, "w", encoding="utf-8") as fh:
        fh.write(text)
    logger.info("Wrote DHS high-priority agency-file review: %s and %s", csv_path, md_path)
    return csv_path, md_path


def write_top_10_dhs_high_priority_after_full_review(
    candidates: list[ReviewCandidate],
    output_dir: str,
    min_high_priority_amount: float = 1_000_000.0,
) -> str:
    selected = _high_priority_candidates(candidates, min_high_priority_amount=min_high_priority_amount)[:10]
    path = os.path.join(output_dir, "top_10_dhs_high_priority_after_full_review.csv")
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=_HIGH_PRIORITY_COLUMNS)
        writer.writeheader()
        for rank, rc in enumerate(selected, start=1):
            writer.writerow(_rc_to_high_priority_row(rc, rank))
    logger.info("Wrote top 10 DHS high-priority review CSV: %s", path)
    return path


def write_ardent_style_methodology_summary(
    candidates: list[ReviewCandidate],
    output_dir: str,
    strict_safety: bool = False,
    min_high_priority_amount: float = 1_000_000.0,
) -> str:
    selected = _high_priority_candidates(candidates, min_high_priority_amount=min_high_priority_amount)
    labels: dict[str, int] = {}
    bands: dict[str, int] = {}
    reason_codes: dict[str, int] = {}
    for rc in candidates:
        labels[rc.recommended_review_label] = labels.get(rc.recommended_review_label, 0) + 1
        bands[rc.confidence_band] = bands.get(rc.confidence_band, 0) + 1
        for code in rc.ardent_style_reason_codes:
            reason_codes[code] = reason_codes.get(code, 0) + 1

    lines = [
        "# Ardent-Style Methodology Summary",
        "",
        "The reviewer now treats high-priority agency-file candidates as stacked public-record patterns, not standalone anomalies. Tier 1 is never assigned automatically.",
        "",
        f"**High-priority threshold:** ${min_high_priority_amount:,.0f}",
        f"**High-confidence public-record cases:** {len(selected)}",
        "",
        "## Required Stack",
        "",
        "- DHS linkage and materiality.",
        "- A load-bearing agency or vendor claim.",
        "- Public searches that separate confirmed facts from hypotheses.",
        "- Public-record contradiction, unsupported claim, capability mismatch, or procurement-process stack.",
        "- Negative searches documented only when a source was actually checked.",
        "- Possible benign explanations tested and not strong enough to resolve the public-source risk.",
        "",
        "## Recommended Labels",
        "",
    ]
    for label, count in sorted(labels.items()):
        lines.append(f"- {label or 'unlabeled'}: {count}")
    lines.extend(["", "## Confidence Bands", ""])
    for band, count in sorted(bands.items()):
        lines.append(f"- {band or 'unlabeled'}: {count}")
    lines.extend(["", "## Top Reason Codes", ""])
    for code, count in sorted(reason_codes.items(), key=lambda item: (-item[1], item[0]))[:25]:
        lines.append(f"- {code}: {count}")
    lines.extend(
        [
            "",
            "## Source-Checklist Rule",
            "",
            "If a source was not checked, the reviewer marks it missing from the checklist rather than implying a negative result.",
            "",
            "## Safe Conclusion Template",
            "",
            SAFE_CONCLUSION,
            "",
        ]
    )
    text = redact_restricted("\n".join(lines))
    safety_check(text, strict=strict_safety, context="ardent_style_methodology_summary")
    path = os.path.join(output_dir, "ardent_style_methodology_summary.md")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    logger.info("Wrote Ardent-style methodology summary: %s", path)
    return path


def reviewer_diagnostics(candidates: list[ReviewCandidate], min_high_priority_amount: float = 1_000_000.0) -> dict[str, Any]:
    material = [rc for rc in candidates if rc.amount_at_issue >= min_high_priority_amount]
    dhs_material = [rc for rc in candidates if rc.is_dhs_linked and rc.amount_at_issue >= min_high_priority_amount]
    return {
        "total_rows": len(candidates),
        "is_dhs_linked_true": _bool_count(candidates, "is_dhs_linked"),
        "amount_at_issue_gte_threshold": len(material),
        "dhs_linked_and_threshold": len(dhs_material),
        "public_corroboration_supports_theory_true": _bool_count(candidates, "public_corroboration_supports_theory"),
        "load_bearing_claim_identified_true": _bool_count(candidates, "load_bearing_claim_identified"),
        "load_bearing_claim_corrob_status_counts": _value_counts([rc.load_bearing_claim_corrob_status for rc in candidates]),
        "public_record_contradiction_found_true": _bool_count(candidates, "public_record_contradiction_found"),
        "vendor_capability_mismatch_true": _bool_count(candidates, "vendor_capability_mismatch"),
        "negative_searches_documented_true": _bool_count(candidates, "negative_searches_documented"),
        "benign_explanation_supported_counts": _value_counts([rc.benign_explanation_supported for rc in candidates]),
        "false_positive_risk_counts": _value_counts([rc.false_positive_risk for rc in candidates]),
        "high_confidence_public_record_case_true": _bool_count(candidates, "high_confidence_public_record_case"),
        "recommended_review_label_counts": _value_counts([rc.recommended_review_label for rc in candidates]),
        "ardent_style_stack_score_distribution": _ardent_distribution(candidates),
        "high_priority_gate_failure_reason_counts": _value_counts(
            [reason for rc in candidates for reason in (rc.high_priority_gate_failure_reasons or ["(none)"])]
        ),
    }


def write_reviewer_diagnostics(
    candidates: list[ReviewCandidate],
    output_dir: str,
    strict_safety: bool = False,
    min_high_priority_amount: float = 1_000_000.0,
) -> tuple[str, str]:
    data = reviewer_diagnostics(candidates, min_high_priority_amount=min_high_priority_amount)
    json_path = os.path.join(output_dir, "reviewer_diagnostics.json")
    with open(json_path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2)

    lines = [
        "# Reviewer Diagnostics",
        "",
        "Diagnostic counts for public-source anomaly triage and agency-file review routing. These counts do not establish or imply fault.",
        "",
        f"- Total rows: {data['total_rows']}",
        f"- `is_dhs_linked = True`: {data['is_dhs_linked_true']}",
        f"- `amount_at_issue >= ${min_high_priority_amount:,.0f}`: {data['amount_at_issue_gte_threshold']}",
        f"- DHS-linked and `${min_high_priority_amount:,.0f}+`: {data['dhs_linked_and_threshold']}",
        f"- `public_corroboration_supports_theory = True`: {data['public_corroboration_supports_theory_true']}",
        f"- `load_bearing_claim_identified = True`: {data['load_bearing_claim_identified_true']}",
        f"- `public_record_contradiction_found = True`: {data['public_record_contradiction_found_true']}",
        f"- `vendor_capability_mismatch = True`: {data['vendor_capability_mismatch_true']}",
        f"- `negative_searches_documented = True`: {data['negative_searches_documented_true']}",
        f"- `high_confidence_public_record_case = True`: {data['high_confidence_public_record_case_true']}",
        "",
        "## Load-Bearing Claim Corroboration Status",
        "",
    ]
    for key, count in data["load_bearing_claim_corrob_status_counts"].items():
        lines.append(f"- {key}: {count}")
    lines.extend(["", "## Benign Explanation Supported", ""])
    for key, count in data["benign_explanation_supported_counts"].items():
        lines.append(f"- {key}: {count}")
    lines.extend(["", "## False-Positive Risk", ""])
    for key, count in list(data["false_positive_risk_counts"].items())[:25]:
        lines.append(f"- {key}: {count}")
    lines.extend(["", "## Recommended Review Labels", ""])
    for key, count in data["recommended_review_label_counts"].items():
        lines.append(f"- {key}: {count}")
    lines.extend(["", "## Ardent-Style Stack Score Distribution", ""])
    for key, value in data["ardent_style_stack_score_distribution"].items():
        lines.append(f"- {key}: {value}")
    lines.extend(["", "## High-Priority Gate Failure Reasons", ""])
    for key, count in data["high_priority_gate_failure_reason_counts"].items():
        lines.append(f"- {key}: {count}")

    text = redact_restricted("\n".join(lines))
    safety_check(text, strict=strict_safety, context="reviewer_diagnostics")
    md_path = os.path.join(output_dir, "reviewer_diagnostics.md")
    with open(md_path, "w", encoding="utf-8") as fh:
        fh.write(text)
    logger.info("Wrote reviewer diagnostics: %s and %s", json_path, md_path)
    return json_path, md_path


_NEAR_MISS_COLUMNS = [
    "candidate_id",
    "prime_name",
    "subawardee_name",
    "recipient_name",
    "award_id_piid",
    "amount_at_issue",
    "amount_at_issue_source",
    "amount_at_issue_basis",
    "amount_at_issue_award_key",
    "amount_at_issue_piid",
    "subaward_amount",
    "prime_award_total_for_matched_key",
    "amount_reconciliation_status",
    "amount_reconciliation_warning",
    "agency_name",
    "subagency_name",
    "awarding_office",
    "is_dhs_linked",
    "likely_dhs_linked",
    "dhs_component",
    "anomaly_score",
    "priority_score",
    "high_suspicion_score",
    "ardent_style_stack_score",
    "review_bucket",
    "recommended_review_label",
    "load_bearing_claim_identified",
    "load_bearing_claim_corrob_status",
    "public_record_contradiction_found",
    "vendor_capability_mismatch",
    "negative_searches_documented",
    "benign_explanation_supported",
    "false_positive_risk",
    "high_priority_gate_failure_reasons",
]


def _near_miss_row(rc: ReviewCandidate) -> dict[str, Any]:
    return {
        "candidate_id": rc.candidate_id,
        "prime_name": rc.prime_entity_name or _raw_first(rc, "prime_name", "prime_awardee_name", "recipient_name"),
        "subawardee_name": rc.subawardee_entity_name or _raw_first(rc, "subawardee_name"),
        "recipient_name": _raw_first(rc, "recipient_name", "awardee_name", "prime_awardee_name"),
        "award_id_piid": _raw_first(
            rc,
            "award_id",
            "piid",
            "prime_award_piid",
            "contract_award_unique_key",
            "prime_award_unique_key",
            "subaward_unique_key",
            "subaward_number",
            "candidate_award_identifiers_used",
        ),
        "amount_at_issue": rc.amount_at_issue,
        "amount_at_issue_source": rc.amount_at_issue_source,
        "amount_at_issue_basis": rc.amount_at_issue_basis,
        "amount_at_issue_award_key": rc.amount_at_issue_award_key,
        "amount_at_issue_piid": rc.amount_at_issue_piid,
        "subaward_amount": rc.subaward_amount,
        "prime_award_total_for_matched_key": rc.prime_award_total_for_matched_key,
        "amount_reconciliation_status": rc.amount_reconciliation_status,
        "amount_reconciliation_warning": rc.amount_reconciliation_warning,
        "agency_name": rc.agency_name,
        "subagency_name": rc.subagency_name,
        "awarding_office": rc.awarding_office,
        "is_dhs_linked": rc.is_dhs_linked,
        "likely_dhs_linked": _likely_dhs_linked(rc),
        "dhs_component": rc.dhs_component,
        "anomaly_score": rc.anomaly_score,
        "priority_score": rc.priority_score,
        "high_suspicion_score": rc.high_suspicion_score,
        "ardent_style_stack_score": rc.ardent_style_stack_score,
        "review_bucket": rc.review_bucket,
        "recommended_review_label": rc.recommended_review_label,
        "load_bearing_claim_identified": rc.load_bearing_claim_identified,
        "load_bearing_claim_corrob_status": rc.load_bearing_claim_corrob_status,
        "public_record_contradiction_found": rc.public_record_contradiction_found,
        "vendor_capability_mismatch": rc.vendor_capability_mismatch,
        "negative_searches_documented": rc.negative_searches_documented,
        "benign_explanation_supported": rc.benign_explanation_supported,
        "false_positive_risk": rc.false_positive_risk,
        "high_priority_gate_failure_reasons": "; ".join(rc.high_priority_gate_failure_reasons),
    }


def write_high_priority_near_misses(
    candidates: list[ReviewCandidate],
    output_dir: str,
    min_high_priority_amount: float = 1_000_000.0,
) -> str:
    selected = [
        rc
        for rc in candidates
        if _likely_dhs_linked(rc)
        and rc.amount_at_issue >= min_high_priority_amount
        and (
            rc.ardent_style_stack_score >= 40.0
            or rc.anomaly_score >= 70.0
            or rc.high_suspicion_score >= 40.0
        )
        and rc.high_priority_gate_failure_reasons
    ]
    selected = sorted(
        selected,
        key=lambda rc: (
            rc.ardent_style_stack_score,
            rc.high_suspicion_score,
            rc.anomaly_score,
            rc.amount_at_issue,
            rc.priority_score,
        ),
        reverse=True,
    )
    path = os.path.join(output_dir, "high_priority_near_misses.csv")
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=_NEAR_MISS_COLUMNS)
        writer.writeheader()
        for rc in selected:
            writer.writerow(_near_miss_row(rc))
    logger.info("Wrote high-priority near misses: %s (%d rows)", path, len(selected))
    return path


def write_reviewer_packets(
    candidates: list[ReviewCandidate],
    output_dir: str,
    strict_safety: bool = False,
) -> dict[str, str]:
    """Write one Markdown packet per candidate. Returns {candidate_id: path}."""
    packets_dir = os.path.join(output_dir, "packets")
    os.makedirs(packets_dir, exist_ok=True)
    paths: dict[str, str] = {}
    for rc in candidates:
        safe_id = rc.candidate_id.replace("/", "_").replace(" ", "_")[:80]
        fname = f"{safe_id}.md"
        path = os.path.join(packets_dir, fname)
        try:
            content = build_packet(rc, strict_safety=strict_safety)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(content)
            rc.packet_path = os.path.relpath(path, output_dir)
            paths[rc.candidate_id] = path
        except Exception as exc:
            logger.warning("Failed to write packet for %s: %s", rc.candidate_id, exc)
    logger.info("Wrote %d reviewer packets to %s", len(paths), packets_dir)
    return paths


def write_reviewer_summary(
    candidates: list[ReviewCandidate],
    output_dir: str,
    run_meta: dict[str, Any],
    strict_safety: bool = False,
) -> str:
    bucket_counts: dict[str, int] = {}
    status_counts: dict[str, int] = {}
    for rc in candidates:
        bucket_counts[rc.review_bucket] = bucket_counts.get(rc.review_bucket, 0) + 1
        status_counts[rc.review_status] = status_counts.get(rc.review_status, 0) + 1

    tier2_ready = bucket_counts.get("tier2_ready", 0)
    tier3_corr = bucket_counts.get("tier3_corroborated", 0)
    tier3_only = bucket_counts.get("tier3_contract_only", 0)
    low_pri = bucket_counts.get("low_priority", 0)
    total = len(candidates)

    lines = [
        "# Automatic Reviewer Summary",
        "",
        f"**Run timestamp:** {run_meta.get('run_at', _utc_now())}",
        f"**Input directory:** {run_meta.get('input_dir', '—')}",
        f"**Total candidates reviewed:** {total}",
        "",
        "## Bucket Distribution",
        "",
        f"| Bucket | Count |",
        f"|--------|-------|",
        f"| Tier-2 ready | {tier2_ready} |",
        f"| Tier-3 corroborated | {tier3_corr} |",
        f"| Tier-3 contract-only | {tier3_only} |",
        f"| Low priority | {low_pri} |",
        "",
        "## Review Status Distribution",
        "",
        f"| Status | Count |",
        f"|--------|-------|",
    ]
    for status, count in sorted(status_counts.items()):
        lines.append(f"| {status} | {count} |")

    lines += [
        "",
        "## Top 10 by Priority",
        "",
        "| Rank | Candidate ID | Entity | Bucket | Priority |",
        "|------|-------------|--------|--------|----------|",
    ]
    sorted_cands = sorted(candidates, key=lambda c: c.priority_score, reverse=True)
    for rank, rc in enumerate(sorted_cands[:10], start=1):
        lines.append(
            f"| {rank} | {rc.candidate_id} | {rc.entity_name[:40]} | {rc.review_bucket} | {rc.priority_score:.2f} |"
        )

    lines += [
        "",
        "---",
        "",
        "_This summary is a public-source risk indicator produced by an automated review layer. "
        "It does not establish or imply fault by any entity. "
        "All findings require independent analyst review before any action is taken._",
        "",
    ]

    text = redact_restricted("\n".join(lines))
    safety_check(text, strict=strict_safety, context="reviewer_summary")

    path = os.path.join(output_dir, "reviewer_summary.md")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    logger.info("Wrote reviewer summary: %s", path)
    return path


def write_reviewer_index(
    candidates: list[ReviewCandidate],
    output_dir: str,
    run_meta: dict[str, Any],
) -> str:
    index = {
        "run_at": run_meta.get("run_at", _utc_now()),
        "input_dir": run_meta.get("input_dir", ""),
        "total": len(candidates),
        "candidates": [
            {
                "candidate_id": rc.candidate_id,
                "entity_name": rc.entity_name,
                "review_bucket": rc.review_bucket,
                "review_status": rc.review_status,
                "is_dhs_linked": rc.is_dhs_linked,
                "dhs_component": rc.dhs_component,
                "dhs_link_reason": rc.dhs_link_reason,
                "priority_score": rc.priority_score,
                "priority_label": rc.priority_label,
                "high_suspicion_score": rc.high_suspicion_score,
                "amount_at_issue": rc.amount_at_issue,
                "amount_at_issue_source": rc.amount_at_issue_source,
                "amount_at_issue_basis": rc.amount_at_issue_basis,
                "amount_at_issue_award_key": rc.amount_at_issue_award_key,
                "amount_at_issue_piid": rc.amount_at_issue_piid,
                "subaward_amount": rc.subaward_amount,
                "prime_award_total_for_matched_key": rc.prime_award_total_for_matched_key,
                "amount_reconciliation_status": rc.amount_reconciliation_status,
                "amount_reconciliation_warning": rc.amount_reconciliation_warning,
                "materiality_threshold": rc.materiality_threshold,
                "meets_materiality_threshold": rc.meets_materiality_threshold,
                "materiality_reason": rc.materiality_reason,
                "reporter_methodology_stage": rc.reporter_methodology_stage,
                "methodology_failure_reason": rc.methodology_failure_reason,
                "identity_confidence": rc.identity_confidence,
                "public_corroboration_found": rc.public_corroboration_found,
                "public_corroboration_supports_theory": rc.public_corroboration_supports_theory,
                "benign_explanation_supported": rc.benign_explanation_supported,
                "benign_explanation_strength": rc.benign_explanation_strength,
                "deeper_research_needed": rc.deeper_research_needed,
                "deeper_research_reason": rc.deeper_research_reason,
                "deeper_research_queries": rc.deeper_research_queries,
                "deeper_research_sources_to_check": rc.deeper_research_sources_to_check,
                "unresolved_research_gaps": rc.unresolved_research_gaps,
                "public_research_depth": rc.public_research_depth,
                "unseen_risk_indicators": rc.unseen_risk_indicators,
                "ardent_style_stack_score": rc.ardent_style_stack_score,
                "high_confidence_public_record_case": rc.high_confidence_public_record_case,
                "high_confidence_reason": rc.high_confidence_reason,
                "confidence_band": rc.confidence_band,
                "recommended_review_label": rc.recommended_review_label,
                "ardent_style_reason_codes": rc.ardent_style_reason_codes,
                "high_priority_gate_failure_reasons": rc.high_priority_gate_failure_reasons,
                "confirmed_public_record_facts": rc.confirmed_public_record_facts,
                "hypothesis_only_items": rc.hypothesis_only_items,
                "not_found_despite_searching": rc.not_found_despite_searching,
                "source_checklist_completed": rc.source_checklist_completed,
                "source_checklist_missing": rc.source_checklist_missing,
                "agency_file_questions": rc.agency_file_questions,
                "packet_path": rc.packet_path,
            }
            for rc in sorted(candidates, key=lambda c: (c.ardent_style_stack_score, c.priority_score), reverse=True)
        ],
    }
    path = os.path.join(output_dir, "reviewer_index.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(index, fh, indent=2)
    logger.info("Wrote reviewer index: %s", path)
    return path


def write_run_manifest(
    output_dir: str,
    run_meta: dict[str, Any],
    paths: dict[str, str],
) -> str:
    manifest = {
        **run_meta,
        "outputs": paths,
        "written_at": _utc_now(),
    }
    path = os.path.join(output_dir, "run_manifest.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=2)
    logger.info("Wrote run manifest: %s", path)
    return path


def write_amount_reconciliation_warnings(candidates: list[ReviewCandidate], output_dir: str) -> str:
    path = os.path.join(output_dir, "amount_reconciliation_warnings.csv")
    rows = []
    for rc in candidates:
        if not rc.amount_reconciliation_warning:
            continue
        rows.append(
            {
                "candidate_id": rc.candidate_id,
                "candidate_type": rc.candidate_type,
                "prime_name": _raw_first(rc, "prime_name", "prime_awardee_name", "recipient_name"),
                "subawardee_name": _raw_first(rc, "subawardee_name"),
                "relationship_award_key": rc.matched_prime_award_unique_key or _raw_first(rc, "prime_award_unique_key"),
                "relationship_piid": rc.matched_prime_piid or rc.amount_at_issue_piid,
                "original_amount_at_issue": rc.conflicting_prime_or_entity_amount or "",
                "corrected_amount_at_issue": rc.amount_at_issue,
                "original_amount_source": _raw_first(rc, "original_amount_source", "best_award_amount"),
                "corrected_amount_source": rc.amount_at_issue_source,
                "conflicting_award_key": _raw_first(rc, "conflicting_award_key"),
                "conflicting_piid": _raw_first(rc, "conflicting_piid"),
                "warning": rc.amount_reconciliation_warning,
                "recommended_action": "Use scoped amount provenance before ranking or agency-file review.",
            }
        )
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=WARNING_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    return path


def write_all(
    candidates: list[ReviewCandidate],
    output_dir: str,
    run_meta: dict[str, Any],
    strict_safety: bool = False,
    min_high_priority_amount: float = 1_000_000.0,
) -> dict[str, str]:
    """Write all reviewer outputs. Returns dict of {artifact_name: path}."""
    os.makedirs(output_dir, exist_ok=True)

    # Packets must be written first so packet_path is populated before queue/index.
    write_reviewer_packets(candidates, output_dir, strict_safety=strict_safety)

    queue_path = write_reviewer_queue(candidates, output_dir)
    summary_path = write_reviewer_summary(candidates, output_dir, run_meta, strict_safety=strict_safety)
    high_priority_csv, high_priority_md = write_high_priority_agency_file_review(
        candidates,
        output_dir,
        strict_safety=strict_safety,
        min_high_priority_amount=min_high_priority_amount,
    )
    dhs_high_priority_csv, dhs_high_priority_md = write_high_priority_dhs_agency_file_review(
        candidates,
        output_dir,
        strict_safety=strict_safety,
        min_high_priority_amount=min_high_priority_amount,
    )
    top_10_dhs_csv = write_top_10_dhs_high_priority_after_full_review(
        candidates,
        output_dir,
        min_high_priority_amount=min_high_priority_amount,
    )
    near_misses_csv = write_high_priority_near_misses(
        candidates,
        output_dir,
        min_high_priority_amount=min_high_priority_amount,
    )
    diagnostics_json, diagnostics_md = write_reviewer_diagnostics(
        candidates,
        output_dir,
        strict_safety=strict_safety,
        min_high_priority_amount=min_high_priority_amount,
    )
    ardent_summary_path = write_ardent_style_methodology_summary(
        candidates,
        output_dir,
        strict_safety=strict_safety,
        min_high_priority_amount=min_high_priority_amount,
    )
    index_path = write_reviewer_index(candidates, output_dir, run_meta)
    amount_warnings_path = write_amount_reconciliation_warnings(candidates, output_dir)

    paths = {
        "reviewer_queue": queue_path,
        "reviewer_summary": summary_path,
        "high_priority_agency_file_review_csv": high_priority_csv,
        "high_priority_agency_file_review_md": high_priority_md,
        "high_priority_dhs_agency_file_review_csv": dhs_high_priority_csv,
        "high_priority_dhs_agency_file_review_md": dhs_high_priority_md,
        "top_10_dhs_high_priority_after_full_review_csv": top_10_dhs_csv,
        "high_priority_near_misses_csv": near_misses_csv,
        "reviewer_diagnostics_json": diagnostics_json,
        "reviewer_diagnostics_md": diagnostics_md,
        "ardent_style_methodology_summary_md": ardent_summary_path,
        "reviewer_index": index_path,
        "amount_reconciliation_warnings_csv": amount_warnings_path,
    }
    manifest_path = write_run_manifest(output_dir, run_meta, paths)
    paths["run_manifest"] = manifest_path
    return paths
