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
    possible_innocent_explanations: str = ""
    unresolved_questions: str = ""

    # --- review routing (computed by review_rules) ---
    review_bucket: str = ""        # "tier2_ready" | "tier3_corroborated" | "tier3_contract_only" | "low_priority"
    review_status: str = ""        # "unresolved" | "possible_benign" | "needs_review"
    priority_score: float = 0.0
    recommended_label: str = ""
    recommended_next_step: str = ""

    # --- evidence summary (computed by evidence_index) ---
    checked_source_count: int = 0
    matched_source_count: int = 0
    top_evidence_snippets: list[str] = field(default_factory=list)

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
        possible_innocent_explanations=s("possible_innocent_explanations"),
        unresolved_questions=s("unresolved_questions"),
        raw=dict(row),
    )
