"""
Evidence scoring engine.

This module applies the evidence grading rubric to a collection of
SourceResult objects and produces a CompositeScore.

Grading rules (from config.py docstring, enforced here):
  1. SAM active exclusion during award period → grade 4
  2. DOJ/OIG enforcement with exact legal-name + procurement terms → grade 4
  3. CourtListener FCA/procurement, exact party → grade 3 (4 if qui tam/US)
  4. Multiple unresolved award/entity/set-aside tensions → grade 3
  5. Parent mismatch explained by public parent field → downgrade to 1
  6. Sole-source with obvious OEM/incumbent PSC/description → cap 1–2
  7. Name-only match → hard cap at grade 2
  8. Missing API keys → mark incomplete_sources; do NOT reduce score

The scoring module is deliberately separated from the clients and workflow
so it can be unit-tested in isolation without any network calls.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set

from public_corroboration_engine.clients.base import (
    EvidenceItem,
    SourceResult,
    STATUS_SKIPPED_NO_KEY,
    STATUS_API_ERROR,
    STATUS_SKIPPED_NETWORK_DISABLED,
    CONFIDENCE_LOW,
)
from public_corroboration_engine.config import GRADE_CONFIG

# Sources that require a key; their absence is an incomplete_sources signal
_KEY_REQUIRED_SOURCES = frozenset({"sam_entity", "sam_exclusions"})

# Sources we always expect to check (key-free)
_ALWAYS_CHECKED_SOURCES = frozenset({"usaspending", "sba_size", "courtlistener", "doj", "oig", "gao"})


@dataclass
class CompositeScore:
    """
    The final scored output for one entity review run.

    composite_grade: 0–5 overall risk grade
    grade_basis: the specific evidence item(s) driving the top grade
    evidence_items: all scored items, in descending grade order
    incomplete_sources: sources that could not be checked (missing key / API error)
    skipped_sources: sources explicitly skipped (no key)
    summary: one-paragraph plain-language summary using conservative language
    """

    composite_grade: int
    grade_basis: List[str]        # short descriptions of what drove the grade
    evidence_items: List[EvidenceItem]
    incomplete_sources: List[str]
    skipped_sources: List[str]
    all_source_statuses: Dict[str, str]
    summary: str = ""

    def as_dict(self) -> Dict[str, Any]:
        return {
            "composite_grade": self.composite_grade,
            "grade_basis": self.grade_basis,
            "evidence_count": len(self.evidence_items),
            "evidence_items": [e.as_dict() for e in self.evidence_items],
            "incomplete_sources": self.incomplete_sources,
            "skipped_sources": self.skipped_sources,
            "all_source_statuses": self.all_source_statuses,
            "summary": self.summary,
        }


def _apply_item_rules(item: EvidenceItem) -> EvidenceItem:
    """
    Apply per-item downgrade rules.  Modifies item.grade and item.downgrade_reason in-place.
    Returns the item for chaining.
    """
    original_grade = item.grade

    # Rule 7: name-only match → hard cap at grade 2
    if item.match_type == "name_only" and item.grade > GRADE_CONFIG.name_only_max:
        item.grade = GRADE_CONFIG.name_only_max
        item.downgrade_reason = (
            f"Name-only match; grade capped at {GRADE_CONFIG.name_only_max} "
            "(exact legal-name, UEI, or CAGE match required for higher grade)."
        )
        return item

    # Rule 7b: low match_confidence → hard cap at grade 2 (belt-and-suspenders over name_only rule)
    if item.match_confidence == CONFIDENCE_LOW and item.grade > GRADE_CONFIG.name_only_max:
        item.grade = GRADE_CONFIG.name_only_max
        item.downgrade_reason = (
            f"Low match confidence; grade capped at {GRADE_CONFIG.name_only_max} "
            "(high or medium confidence required for higher grade)."
        )
        return item

    # Rule 5: parent mismatch explained by public parent field
    if item.public_explanation and "parent" in (item.public_explanation or "").lower():
        if item.grade > 1 and not _has_other_strong_signal(item):
            item.grade = 1
            item.downgrade_reason = (
                "Parent-entity relationship is publicly recorded in SAM.gov / USASpending; "
                "downgraded to grade 1 unless corroborated by other strong evidence."
            )
        return item

    # Rule 6: sole-source with OEM/incumbent signal → cap at 2
    if item.public_explanation and "oem" in (item.public_explanation or "").lower():
        if item.grade > GRADE_CONFIG.sole_source_oem_max:
            item.grade = GRADE_CONFIG.sole_source_oem_max
            item.downgrade_reason = (
                "OEM or specialised-equipment indicator present; sole-source award in this "
                "category is common — grade capped at 2 absent other corroborating evidence."
            )
        return item

    # Rule 1: SAM exclusion items (grade pre-set by client to 4 for active-during-award)
    # — no further downgrade here; upstream client sets grade=4 for these.

    return item


def _has_other_strong_signal(item: EvidenceItem) -> bool:
    """
    Placeholder for cross-item signal check.
    The composite scorer handles multi-source corroboration; per-item
    logic here only applies single-item rules.
    """
    return False


def score(
    source_results: List[SourceResult],
    entity_name: str = "",
) -> CompositeScore:
    """
    Produce a CompositeScore from a list of SourceResult objects.

    Steps:
      1. Collect and apply per-item downgrade rules.
      2. Apply multi-source corroboration uplift.
      3. Apply SAM exclusion override (active during award → floor 4).
      4. Determine composite grade as max of adjusted item grades.
      5. Collect incomplete/skipped sources.
      6. Generate plain-language summary.
    """
    all_evidence: List[EvidenceItem] = []
    all_source_statuses: Dict[str, str] = {}
    incomplete_sources: List[str] = []
    skipped_sources: List[str] = []

    for result in source_results:
        all_source_statuses[result.source] = result.status

        if result.status in (STATUS_SKIPPED_NO_KEY,):
            skipped_sources.append(result.source)
            incomplete_sources.append(result.source)
            continue

        if result.status in (STATUS_API_ERROR, STATUS_SKIPPED_NETWORK_DISABLED):
            incomplete_sources.append(result.source)
            continue

        if result.incomplete:
            incomplete_sources.append(result.source)

        for item in result.evidence:
            _apply_item_rules(item)
            all_evidence.append(item)

    # ---- Multi-source corroboration uplift ----
    # If 3+ distinct sources have unresolved findings (grade >= 2), uplift composite to 3
    sources_with_findings = {
        item.source for item in all_evidence
        if item.grade >= 2 and not item.downgrade_reason
    }

    # ---- SAM exclusion active-during-award override ----
    # Any SAM exclusion evidence with "active during the award period" in its finding
    # and no downgrade reason gets a floor of 4
    sam_excl_active_during_award = [
        item for item in all_evidence
        if item.source == "sam_exclusions"
        and "active during the award period" in item.finding.lower()
        and not item.downgrade_reason
    ]
    for item in sam_excl_active_during_award:
        if item.grade < GRADE_CONFIG.sam_exclusion_active_during_award:
            item.grade = GRADE_CONFIG.sam_exclusion_active_during_award

    # ---- DOJ/OIG exact-name + procurement → floor 4 ----
    for item in all_evidence:
        if item.source in ("doj", "oig"):
            raw = item.raw or {}
            if (
                item.match_type == "exact_legal_name"
                and raw.get("has_procurement")
                and not item.downgrade_reason
                and item.grade < GRADE_CONFIG.doj_oig_exact_name_procurement
            ):
                item.grade = GRADE_CONFIG.doj_oig_exact_name_procurement

    # ---- Compute composite ----
    if not all_evidence:
        composite_grade = 0
        grade_basis = ["No relevant public-source evidence found across checked sources."]
    else:
        composite_grade = max(item.grade for item in all_evidence)

        # Multi-source uplift: 3+ sources with unresolved grade-2 findings → grade 3
        if composite_grade < 3 and len(sources_with_findings) >= 3:
            composite_grade = 3

        # Identify top drivers
        top_items = [i for i in all_evidence if i.grade == composite_grade]
        grade_basis = [
            f"{i.source}: {i.finding[:120]}..."
            if len(i.finding) > 120
            else f"{i.source}: {i.finding}"
            for i in top_items[:3]
        ]

    # Sort evidence descending by grade
    all_evidence.sort(key=lambda x: x.grade, reverse=True)

    summary = _build_summary(
        entity_name=entity_name,
        composite_grade=composite_grade,
        all_evidence=all_evidence,
        incomplete_sources=incomplete_sources,
        sources_with_findings=sources_with_findings,
    )

    return CompositeScore(
        composite_grade=composite_grade,
        grade_basis=grade_basis,
        evidence_items=all_evidence,
        incomplete_sources=incomplete_sources,
        skipped_sources=skipped_sources,
        all_source_statuses=all_source_statuses,
        summary=summary,
    )


def _build_summary(
    entity_name: str,
    composite_grade: int,
    all_evidence: List[EvidenceItem],
    incomplete_sources: List[str],
    sources_with_findings: Set[str],
) -> str:
    """
    Generate a plain-language summary using conservative, legally appropriate language.
    """
    if composite_grade == 0:
        base = (
            f"No public-source risk indicators were identified for '{entity_name}' "
            "across the checked sources."
        )
    elif composite_grade == 1:
        base = (
            f"'{entity_name}' has a weak public-source signal (grade 1). "
            "Findings are explained by publicly available context (OEM procurement, "
            "recorded parent entity, or similar) and do not constitute an unresolved risk "
            "without additional corroboration."
        )
    elif composite_grade == 2:
        base = (
            f"'{entity_name}' has a moderate public-source risk indicator (grade 2). "
            "Findings include name-only matches or corroborated anomalies that may warrant "
            "closer review but do not rise to the level of a documented enforcement action "
            "or active exclusion. "
            "Non-public agency review is recommended before award or payment decisions."
        )
    elif composite_grade == 3:
        base = (
            f"'{entity_name}' has a strong public-source risk indicator (grade 3). "
            "This may reflect an exact legal-name match in a procurement or False Claims Act case, "
            "or multiple corroborated unresolved tensions across public sources. "
            "These are publicly corroborated procurement-risk indicators that require "
            "non-public agency review."
        )
    elif composite_grade == 4:
        base = (
            f"'{entity_name}' has a very strong public-source risk indicator (grade 4). "
            "This reflects a very strong public-source finding such as an active SAM exclusion "
            "during the award period, or an exact legal-name DOJ/OIG enforcement action with "
            "procurement or federal-funds terms. "
            "This is an unresolved public-source risk that requires non-public agency review "
            "before award or payment decisions are made."
        )
    else:
        base = (
            f"'{entity_name}' has multiple independent very strong public-source risk indicators "
            "(grade 5). This reflects two or more independent grade-4 findings from separate sources. "
            "This is an unresolved public-source risk that requires immediate non-public agency review."
        )

    # Append incomplete sources warning
    if incomplete_sources:
        base += (
            f"\n\nWARNING — INCOMPLETE SOURCE COVERAGE: The following sources could not be fully "
            f"checked and are excluded from this score: {', '.join(sorted(incomplete_sources))}. "
            "The grade above reflects only the sources that were successfully checked. "
            "A complete review requires resolving the source gaps listed above."
        )

    return base
