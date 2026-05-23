"""Build Markdown reviewer packets for individual ReviewCandidates."""

from __future__ import annotations

import textwrap
from typing import Any

from .models import ReviewCandidate
from .safety import check as safety_check, redact_restricted
from .ardent_methodology import SAFE_CONCLUSION


def _s(val: Any) -> str:
    v = str(val or "").strip()
    return v if v not in ("nan", "None", "") else "—"


def _bool_label(val: bool) -> str:
    return "Yes" if val else "No"


def _section(title: str, body: str) -> str:
    return f"## {title}\n\n{body.strip()}\n"


def build_packet(rc: ReviewCandidate, strict_safety: bool = False) -> str:
    """
    Build a complete Markdown reviewer packet for *rc*.

    Raises SafetyViolation if strict_safety=True and restricted phrases are found.
    """
    lines: list[str] = []

    # Header
    lines.append(f"# Reviewer Packet: {_s(rc.candidate_id)}")
    lines.append("")
    lines.append(f"**Entity:** {_s(rc.entity_name)}")
    lines.append(f"**UEI:** {_s(rc.uei)}")
    lines.append(f"**Candidate Type:** {_s(rc.candidate_type)}")
    lines.append(f"**Review Bucket:** {_s(rc.review_bucket)}")
    lines.append(f"**Review Status:** {_s(rc.review_status)}")
    lines.append(f"**Priority Score:** {rc.priority_score:.2f} / 100 ({_s(rc.priority_label)})")
    lines.append(f"**High-Priority Review Score:** {rc.high_suspicion_score:.2f} / 100")
    lines.append("")

    # Recommended action
    lines.append(_section(
        "Recommended Action",
        f"**Label:** {_s(rc.recommended_label)}\n\n"
        f"**Next Step:** {_s(rc.recommended_next_step)}"
    ))

    lines.append(_section(
        "DHS Linkage",
        textwrap.dedent(f"""\
        **DHS-linked?:** {_bool_label(rc.is_dhs_linked)}
        **DHS Component:** {_s(rc.dhs_component)}
        **DHS Linkage Reason:** {_s(rc.dhs_link_reason)}
        **Agency:** {_s(rc.agency_name)}
        **Subagency:** {_s(rc.subagency_name)}
        **Awarding Office:** {_s(rc.awarding_office)}
        **Funding Agency:** {_s(rc.funding_agency)}
        **Funding Subagency:** {_s(rc.funding_subagency)}
        **Parent Award Agency:** {_s(rc.parent_award_agency)}
        """)
    ))

    # Anomaly context
    flag_text = _s(rc.why_flagged_plain_english) or _s(rc.flag_groups_hit)
    lines.append(_section(
        "Anomaly Context",
        textwrap.dedent(f"""\
        **Anomaly Score:** {rc.anomaly_score:.4f}
        **Current Tier:** {_s(rc.current_tier)}
        **Suggested Tier:** {_s(rc.tier_after_suggested)}
        **Tier Change Rationale:** {_s(rc.tier_change_rationale)}

        **Why Flagged:** {flag_text}
        """)
    ))

    # Corroboration summary
    lines.append(_section(
        "Public-Source Corroboration Summary",
        textwrap.dedent(f"""\
        **External Corroboration Found:** {_bool_label(rc.external_corroboration_found)}
        **Public Corroboration Found:** {_bool_label(rc.public_corroboration_found)}
        **Public Corroboration Supports Suspicious Theory:** {_bool_label(rc.public_corroboration_supports_theory)}
        **Strongest Corroboration Scope:** {_s(rc.strongest_corroboration_scope)}
        **Tier-2-Eligible Evidence Count:** {rc.tier2_eligible_evidence_count}
        **Relationship Match Found:** {_bool_label(rc.relationship_match_found)}
        **Exact Award Match Found:** {_bool_label(rc.exact_award_match_found)}
        **Anomaly Context Match Found:** {_bool_label(rc.anomaly_context_match_found)}
        **Sources Checked:** {rc.checked_source_count}
        **Sources Matched:** {rc.matched_source_count}
        """)
    ))

    methodology_lines = [
        f"**Anomaly Detected:** {_bool_label(rc.anomaly_detected)}",
        f"**Identity Checked:** {_bool_label(rc.identity_checked)}",
        f"**Identity Confidence:** {_s(rc.identity_confidence)}",
        f"**Public Corroboration Found:** {_bool_label(rc.public_corroboration_found)}",
        f"**Public Corroboration Supports Suspicious Theory:** {_bool_label(rc.public_corroboration_supports_theory)}",
        f"**Benign Explanations Tested:** {_bool_label(rc.benign_explanations_tested)}",
        f"**Benign Explanation Strength:** {_s(rc.benign_explanation_strength)}",
        f"**Methodology Stage:** {_s(rc.reporter_methodology_stage)}",
    ]
    if rc.methodology_failure_reason:
        methodology_lines.append(f"**Methodology Failure Reason:** {_s(rc.methodology_failure_reason)}")
    if rc.agency_file_questions or rc.missing_agency_file_questions:
        methodology_lines.append("")
        methodology_lines.append("**Agency-File Questions:**")
        methodology_lines.extend(f"- {q}" for q in (rc.agency_file_questions or rc.missing_agency_file_questions))
    if rc.reporter_methodology_stage == "agency_file_review_candidate":
        methodology_lines.extend(
            [
                "",
                "This candidate survived initial public-source false-positive checks and may warrant agency-file review. This is not a final conclusion.",
            ]
        )
    elif rc.methodology_failure_reason:
        methodology_lines.extend(
            [
                "",
                f"This candidate did not survive automatic false-positive checks for Tier 2 because: {rc.methodology_failure_reason}",
            ]
        )
    lines.append(_section("Reporter-Style Methodology Check", "\n".join(methodology_lines)))

    ardent_lines = [
        f"**Ardent-Style Stack Score:** {rc.ardent_style_stack_score:.2f} / 100",
        f"**High-Confidence Public-Record Case:** {_bool_label(rc.high_confidence_public_record_case)}",
        f"**Recommended Review Label:** {_s(rc.recommended_review_label)}",
        f"**Confidence Band:** {_s(rc.confidence_band)}",
        f"**High-Confidence Reason:** {_s(rc.high_confidence_reason)}",
        f"**Reason Codes:** {'; '.join(rc.ardent_style_reason_codes) if rc.ardent_style_reason_codes else '—'}",
        "",
        "**Load-Bearing Claim Tested:**",
        f"- Identified: {_bool_label(rc.load_bearing_claim_identified)}",
        f"- Type: {_s(rc.load_bearing_claim_type)}",
        f"- Source: {_s(rc.load_bearing_claim_source)}",
        f"- Text: {_s(rc.load_bearing_claim_text)}",
        f"- Public corroboration status: {_s(rc.load_bearing_claim_corrob_status)}",
        f"- Failure reason: {_s(rc.load_bearing_claim_failure_reason)}",
        "",
        "**Public Contradiction / Unsupported Claim:**",
        f"- Public-record contradiction found: {_bool_label(rc.public_record_contradiction_found)}",
        f"- Type: {_s(rc.public_record_contradiction_type)}",
        f"- Summary: {_s(rc.public_record_contradiction_summary)}",
        f"- Sources: {'; '.join(rc.contradiction_sources) if rc.contradiction_sources else '—'}",
        "",
        "**Vendor Capability / Operational Footprint:**",
        f"- Capability mismatch: {_bool_label(rc.vendor_capability_mismatch)}",
        f"- Capability gap score: {rc.capability_gap_score:.2f}",
        f"- Public footprint score: {rc.public_footprint_score:.2f}",
        *(f"- {reason}" for reason in (rc.capability_gap_reasons or ["No capability gap reasons documented."])),
        "",
        "**Procurement-Process Concerns:**",
        *(f"- {flag}" for flag in (rc.procurement_process_red_flags or ["No procurement-process concerns documented."])),
        "",
        "**Source Checklist:**",
        f"- Completed: {'; '.join(rc.source_checklist_completed) if rc.source_checklist_completed else '—'}",
        f"- Missing: {'; '.join(rc.source_checklist_missing) if rc.source_checklist_missing else '—'}",
        f"- Depth: {_s(rc.source_check_depth)}",
    ]
    lines.append(_section("Ardent-Style Methodology Layer", "\n".join(ardent_lines)))

    lines.append(_section(
        "Confirmed via Public Records",
        "\n".join(f"- {fact}" for fact in rc.confirmed_public_record_facts) if rc.confirmed_public_record_facts else "_No confirmed public-record facts recorded._"
    ))

    lines.append(_section(
        "Hypothesis Only — Requires Verification",
        "\n".join(f"- {item}" for item in rc.hypothesis_only_items) if rc.hypothesis_only_items else "_No hypothesis-only items recorded._"
    ))

    lines.append(_section(
        "Not Found Despite Searching",
        "\n".join(f"- {item}" for item in rc.not_found_despite_searching) if rc.not_found_despite_searching else "_No checked negative searches documented._"
    ))

    research_lines = [
        "This candidate may require deeper public-source research because some procurement integrity issues are not visible in first-pass source checks. These are research angles only, not findings.",
        "",
        f"**Deeper Research Needed:** {_bool_label(rc.deeper_research_needed)}",
        f"**Reason:** {_s(rc.deeper_research_reason)}",
        f"**Public Research Depth:** {_s(rc.public_research_depth)}",
        "",
        "**Unresolved Research Gaps:**",
        *(f"- {gap}" for gap in (rc.unresolved_research_gaps or ["No unresolved research gaps generated."])),
        "",
        "**Sources to Check:**",
        *(f"- {source}" for source in (rc.deeper_research_sources_to_check or ["USASpending award page and downloadable transactions", "FPDS award notice and modification history", "SAM.gov registration and exclusions"])),
        "",
        "**Generated Queries:**",
        *(f"- {query}" for query in (rc.deeper_research_queries or ["No generated queries."])),
        "",
        "**Unseen Risk Indicators / Research Angles:**",
        *(f"- {indicator}" for indicator in (rc.unseen_risk_indicators or ["No additional research angles generated."])),
    ]
    lines.append(_section("Deeper Public Research Plan", "\n".join(research_lines)))

    lines.append(_section(
        "Materiality Check",
        textwrap.dedent(f"""\
        **Amount at Issue:** ${rc.amount_at_issue:,.2f}
        **Amount Source:** {_s(rc.amount_at_issue_source)}
        **Amount Basis:** {_s(rc.amount_at_issue_basis)}
        **Amount Award Key / PIID:** {_s(rc.amount_at_issue_award_key)} / {_s(rc.amount_at_issue_piid)}
        **Subaward Relationship Amount:** ${rc.subaward_amount:,.2f}
        **Matched Prime Award Total:** ${rc.prime_award_total_for_matched_key:,.2f}
        **Amount Reconciliation Status:** {_s(rc.amount_reconciliation_status)}
        **Amount Reconciliation Warning:** {_s(rc.amount_reconciliation_warning)}
        **Threshold:** ${rc.materiality_threshold:,.2f}
        **Meets Threshold:** {_bool_label(rc.meets_materiality_threshold)}
        **Materiality Reason:** {_s(rc.materiality_reason)}

        Materiality is a prioritization screen only. It does not indicate wrongdoing.
        """)
    ))

    if rc.same_entity_artifact:
        lines.append(_section(
            "Same-UEI Artifact Caution",
            "Same UEI and normalized same-name relationship detected. This is likely a self-reference, name-normalization, or reporting artifact. Do not escalate based only on relationship-specific USASpending corroboration."
        ))
    elif rc.same_uei_different_name:
        lines.append(_section(
            "Same-UEI Identity-Resolution Caution",
            "The same UEI appears on both sides of the relationship with materially different names. Treat this as an identity-resolution review unless stronger independent public-source evidence is tied to the candidate."
        ))

    if rc.key_reasons:
        lines.append(_section("Key Reviewer Reasons", "\n".join(f"- {reason}" for reason in rc.key_reasons)))

    # Top evidence
    if rc.top_evidence_snippets:
        snippets_md = "\n".join(f"- {s}" for s in rc.top_evidence_snippets)
        lines.append(_section("Top External Evidence", snippets_md))
    else:
        lines.append(_section(
            "Top External Evidence",
            "_No matched external evidence records found for this candidate._"
        ))

    # Possible benign explanations
    benign_text = _s(rc.possible_innocent_explanations)
    lines.append(_section(
        "Possible Benign Explanations",
        "\n".join(
            [
                benign_text if benign_text != "—" else "_None noted in source data._",
                "",
                f"**Benign Explanation Supported:** {_bool_label(rc.benign_explanation_supported)}",
                f"**Benign Explanation Strength:** {_s(rc.benign_explanation_strength)}",
                "**Benign Explanation Reasons:** "
                + ("; ".join(rc.benign_explanation_reasons) if rc.benign_explanation_reasons else "None identified"),
            ]
        )
    ))

    # Unresolved questions
    unresolved_text = _s(rc.unresolved_questions)
    questions = rc.agency_file_questions or rc.missing_agency_file_questions
    if questions:
        file_questions = "\n".join(f"- {q}" for q in questions)
        unresolved_text = f"{unresolved_text}\n\n{file_questions}" if unresolved_text != "—" else file_questions
    lines.append(_section(
        "Unresolved Questions",
        unresolved_text if unresolved_text != "—" else "_None noted in source data._"
    ))

    # False positive risk
    lines.append(_section(
        "Documents to Request",
        "\n".join(f"- {doc}" for doc in rc.documents_to_request) if rc.documents_to_request else "_No document request list generated._"
    ))

    lines.append(_section(
        "Suggested FOIA or OIG Questions",
        "\n".join(f"- {q}" for q in rc.suggested_foia_or_oig_questions) if rc.suggested_foia_or_oig_questions else "_No suggested FOIA or OIG questions generated._"
    ))

    lines.append(_section(
        "False Positive Risk Assessment",
        textwrap.dedent(f"""\
        **False Positive Risk:** {_s(rc.false_positive_risk)}
        **Benign Explanation Supported:** {_bool_label(rc.benign_explanation_supported)}

        _This packet is a public-source risk indicator only. It does not establish or imply
        fault by any entity. All findings require
        independent analyst review before any action is taken._
        """)
    ))

    if rc.high_confidence_public_record_case:
        lines.append(_section("Safe Conclusion", SAFE_CONCLUSION))

    # Analyst notes placeholder
    lines.append(_section(
        "Analyst Notes",
        "_[Space reserved for analyst annotations. Do not fill in automatically.]_"
    ))

    full_text = redact_restricted("\n".join(lines))
    safety_check(full_text, strict=strict_safety, context=rc.candidate_id)
    return full_text
