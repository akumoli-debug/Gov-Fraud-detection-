"""Build Markdown reviewer packets for individual ReviewCandidates."""

from __future__ import annotations

import textwrap
from typing import Any

from .models import ReviewCandidate
from .safety import check as safety_check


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
    lines.append(f"**Priority Score:** {rc.priority_score:.4f}")
    lines.append("")

    # Recommended action
    lines.append(_section(
        "Recommended Action",
        f"**Label:** {_s(rc.recommended_label)}\n\n"
        f"**Next Step:** {_s(rc.recommended_next_step)}"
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
        **Strongest Corroboration Scope:** {_s(rc.strongest_corroboration_scope)}
        **Tier-2-Eligible Evidence Count:** {rc.tier2_eligible_evidence_count}
        **Relationship Match Found:** {_bool_label(rc.relationship_match_found)}
        **Exact Award Match Found:** {_bool_label(rc.exact_award_match_found)}
        **Anomaly Context Match Found:** {_bool_label(rc.anomaly_context_match_found)}
        **Sources Checked:** {rc.checked_source_count}
        **Sources Matched:** {rc.matched_source_count}
        """)
    ))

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
        benign_text if benign_text != "—" else "_None noted in source data._"
    ))

    # Unresolved questions
    unresolved_text = _s(rc.unresolved_questions)
    lines.append(_section(
        "Unresolved Questions",
        unresolved_text if unresolved_text != "—" else "_None noted in source data._"
    ))

    # False positive risk
    lines.append(_section(
        "False Positive Risk Assessment",
        textwrap.dedent(f"""\
        **False Positive Risk:** {_s(rc.false_positive_risk)}
        **Benign Explanation Supported:** {_bool_label(rc.benign_explanation_supported)}

        _This packet is a public-source risk indicator only. It does not establish or imply
        fault or liability on the part of any entity. All findings require
        independent analyst review before any action is taken._
        """)
    ))

    # Analyst notes placeholder
    lines.append(_section(
        "Analyst Notes",
        "_[Space reserved for analyst annotations. Do not fill in automatically.]_"
    ))

    full_text = "\n".join(lines)
    safety_check(full_text, strict=strict_safety, context=rc.candidate_id)
    return full_text
