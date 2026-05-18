"""
Unit tests for the scoring engine.

These tests exercise the grading rubric WITHOUT any network calls.
All EvidenceItem and SourceResult objects are constructed directly.

Test coverage goals:
  - SAM exclusion active during award period → grade 4
  - DOJ/OIG exact name + procurement → grade 4
  - CourtListener FCA exact party → grade 3; qui tam → grade 4
  - Multi-source 3+ unresolved tensions → grade 3 uplift
  - Name-only match → hard cap at grade 2
  - Parent mismatch with public explanation → downgrade to 1
  - OEM/sole-source with public explanation → cap at 2
  - Missing API key source → incomplete_sources, no score reduction
  - API error source → incomplete_sources, no score reduction
  - No evidence → grade 0
  - Conservative language: no "fraud", "guilty", "criminal" in summaries
"""

from __future__ import annotations

import pytest

from public_corroboration_engine.clients.base import (
    EvidenceItem,
    SourceResult,
    STATUS_FOUND,
    STATUS_NOT_FOUND,
    STATUS_SKIPPED_NO_KEY,
    STATUS_API_ERROR,
    STATUS_SKIPPED_NETWORK_DISABLED,
    CONFIDENCE_HIGH,
    CONFIDENCE_LOW,
)
from public_corroboration_engine.workflows.scoring import score, CompositeScore

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _evidence(
    source: str = "test_source",
    grade: int = 3,
    match_type: str = "exact_legal_name",
    finding: str = "Public-source risk indicator: test finding.",
    downgrade_reason: str = None,
    public_explanation: str = None,
    raw: dict = None,
    match_confidence: str = None,
) -> EvidenceItem:
    if match_confidence is None:
        match_confidence = CONFIDENCE_LOW if match_type == "name_only" else CONFIDENCE_HIGH
    return EvidenceItem(
        source=source,
        source_url=f"https://example.gov/{source}",
        source_retrieved_at="2026-05-17T00:00:00+00:00",
        match_type=match_type,
        finding=finding,
        raw=raw or {},
        grade=grade,
        downgrade_reason=downgrade_reason,
        public_explanation=public_explanation,
        match_confidence=match_confidence,
    )


def _result(source: str, status: str = STATUS_FOUND, evidence=None, incomplete=False, error=None) -> SourceResult:
    return SourceResult(
        source=source,
        status=status,
        evidence=evidence or [],
        incomplete=incomplete,
        error=error,
    )


# ---------------------------------------------------------------------------
# Grade 0: no evidence
# ---------------------------------------------------------------------------

class TestGradeZero:
    def test_empty_results(self):
        cs = score([_result("usaspending", STATUS_NOT_FOUND)])
        assert cs.composite_grade == 0

    def test_all_not_found(self):
        results = [
            _result("usaspending", STATUS_NOT_FOUND),
            _result("sam_exclusions", STATUS_NOT_FOUND),
            _result("courtlistener", STATUS_NOT_FOUND),
        ]
        cs = score(results)
        assert cs.composite_grade == 0

    def test_no_results_at_all(self):
        cs = score([])
        assert cs.composite_grade == 0

    def test_summary_no_forbidden_words(self):
        cs = score([_result("usaspending", STATUS_NOT_FOUND)], entity_name="ACME Corp")
        _assert_no_forbidden_language(cs.summary)


# ---------------------------------------------------------------------------
# SAM exclusion active during award period → grade 4
# ---------------------------------------------------------------------------

class TestSamExclusionGrade4:
    def _sam_excl_active_during_award(self, match_type="exact_uei") -> EvidenceItem:
        return _evidence(
            source="sam_exclusions",
            grade=4,
            match_type=match_type,
            finding=(
                "Publicly corroborated procurement-risk indicator: SAM.gov exclusion record "
                "(ACTIVE) for 'ACME Corp'. This exclusion appears to have been active during "
                "the award period under review — requires non-public agency review."
            ),
        )

    def test_active_exclusion_during_award_is_grade_4(self):
        r = _result("sam_exclusions", STATUS_FOUND, [self._sam_excl_active_during_award()])
        cs = score([r])
        assert cs.composite_grade == 4

    def test_name_only_exclusion_capped_at_2(self):
        item = self._sam_excl_active_during_award(match_type="name_only")
        r = _result("sam_exclusions", STATUS_FOUND, [item])
        cs = score([r])
        assert cs.composite_grade <= 2, (
            f"Name-only SAM exclusion should be capped at 2, got {cs.composite_grade}"
        )

    def test_active_exclusion_summary_no_forbidden_words(self):
        r = _result("sam_exclusions", STATUS_FOUND, [self._sam_excl_active_during_award()])
        cs = score([r], entity_name="ACME Corp")
        _assert_no_forbidden_language(cs.summary)


# ---------------------------------------------------------------------------
# DOJ/OIG exact name + procurement → grade 4
# ---------------------------------------------------------------------------

class TestDojOigGrade4:
    def _doj_exact_procurement(self) -> EvidenceItem:
        return _evidence(
            source="doj",
            grade=4,
            match_type="exact_legal_name",
            finding=(
                "Publicly recorded enforcement action: DOJ press release references 'ACME Corp'. "
                "Procurement/federal-funds terms present: True."
            ),
            raw={"has_procurement": True, "has_qui_tam": False},
        )

    def test_doj_exact_procurement_grade_4(self):
        r = _result("doj", STATUS_FOUND, [self._doj_exact_procurement()])
        cs = score([r])
        assert cs.composite_grade == 4

    def test_doj_name_only_capped_at_2(self):
        item = _evidence(
            source="doj",
            grade=4,
            match_type="name_only",
            finding="Public-source risk indicator: name-only DOJ hit.",
            raw={"has_procurement": True},
        )
        r = _result("doj", STATUS_FOUND, [item])
        cs = score([r])
        assert cs.composite_grade <= 2

    def test_oig_exact_procurement_grade_4(self):
        item = _evidence(
            source="oig",
            grade=4,
            match_type="exact_legal_name",
            finding="Publicly recorded OIG enforcement record references 'ACME Corp'.",
            raw={"has_procurement": True},
        )
        r = _result("oig", STATUS_FOUND, [item])
        cs = score([r])
        assert cs.composite_grade == 4

    def test_doj_exact_no_procurement_terms_grade_3(self):
        item = _evidence(
            source="doj",
            grade=3,
            match_type="exact_legal_name",
            finding="Publicly recorded enforcement action: DOJ references 'ACME Corp'.",
            raw={"has_procurement": False},
        )
        r = _result("doj", STATUS_FOUND, [item])
        cs = score([r])
        assert cs.composite_grade == 3


# ---------------------------------------------------------------------------
# CourtListener FCA → grade 3; qui tam → grade 4
# ---------------------------------------------------------------------------

class TestCourtListenerGrading:
    def test_fca_exact_party_grade_3(self):
        item = _evidence(
            source="courtlistener",
            grade=3,
            match_type="exact_legal_name",
            finding=(
                "Public-source risk indicator: 'ACME Corp' appears as a party in "
                "a False Claims Act case. FCA=True, qui_tam=False."
            ),
        )
        r = _result("courtlistener", STATUS_FOUND, [item])
        cs = score([r])
        assert cs.composite_grade == 3

    def test_qui_tam_exact_party_grade_4(self):
        item = _evidence(
            source="courtlistener",
            grade=4,
            match_type="exact_legal_name",
            finding=(
                "Public-source risk indicator: 'ACME Corp' appears as a party in "
                "a qui tam / US ex rel FCA case. FCA=True, qui_tam=True."
            ),
        )
        r = _result("courtlistener", STATUS_FOUND, [item])
        cs = score([r])
        assert cs.composite_grade == 4

    def test_courtlistener_name_only_capped_at_2(self):
        item = _evidence(
            source="courtlistener",
            grade=3,
            match_type="name_only",
            finding="Public-source risk indicator: name-only match in FCA case.",
        )
        r = _result("courtlistener", STATUS_FOUND, [item])
        cs = score([r])
        assert cs.composite_grade <= 2

    def test_courtlistener_non_procurement_grade_1(self):
        item = _evidence(
            source="courtlistener",
            grade=1,
            match_type="exact_legal_name",
            finding="Public-source record: ACME Corp appears in a personal injury case.",
        )
        r = _result("courtlistener", STATUS_FOUND, [item])
        cs = score([r])
        assert cs.composite_grade == 1


# ---------------------------------------------------------------------------
# Multi-source uplift: 3+ unresolved grade-2 findings → grade 3
# ---------------------------------------------------------------------------

class TestMultiSourceUplift:
    def _grade2_item(self, source: str) -> EvidenceItem:
        return _evidence(
            source=source,
            grade=2,
            match_type="exact_legal_name",
            finding=f"Public-source risk indicator from {source}.",
        )

    def test_three_sources_grade2_uplifts_to_3(self):
        results = [
            _result("usaspending", STATUS_FOUND, [self._grade2_item("usaspending")]),
            _result("sam_entity", STATUS_FOUND, [self._grade2_item("sam_entity")]),
            _result("courtlistener", STATUS_FOUND, [self._grade2_item("courtlistener")]),
        ]
        cs = score(results)
        assert cs.composite_grade >= 3

    def test_two_sources_grade2_no_uplift(self):
        results = [
            _result("usaspending", STATUS_FOUND, [self._grade2_item("usaspending")]),
            _result("sam_entity", STATUS_FOUND, [self._grade2_item("sam_entity")]),
        ]
        cs = score(results)
        assert cs.composite_grade == 2

    def test_three_sources_with_downgrade_no_uplift(self):
        """Downgraded items should not contribute to multi-source uplift."""
        def _downgraded_item(source: str) -> EvidenceItem:
            return _evidence(
                source=source,
                grade=1,
                match_type="name_only",
                finding=f"Name-only match from {source}.",
                downgrade_reason="Name-only match; grade capped.",
            )
        results = [
            _result("usaspending", STATUS_FOUND, [_downgraded_item("usaspending")]),
            _result("sam_entity", STATUS_FOUND, [_downgraded_item("sam_entity")]),
            _result("courtlistener", STATUS_FOUND, [_downgraded_item("courtlistener")]),
        ]
        cs = score(results)
        # All items were downgraded; uplift requires grade >= 2 without downgrade_reason
        assert cs.composite_grade <= 2


# ---------------------------------------------------------------------------
# Name-only match → hard cap at grade 2
# ---------------------------------------------------------------------------

class TestNameOnlyCap:
    def test_name_only_grade4_input_capped_at_2(self):
        item = _evidence(grade=4, match_type="name_only")
        r = _result("courtlistener", STATUS_FOUND, [item])
        cs = score([r])
        assert cs.composite_grade <= 2

    def test_name_only_grade3_input_capped_at_2(self):
        item = _evidence(grade=3, match_type="name_only")
        r = _result("doj", STATUS_FOUND, [item])
        cs = score([r])
        assert cs.composite_grade <= 2

    def test_exact_uei_grade4_not_capped(self):
        item = _evidence(grade=4, match_type="exact_uei")
        r = _result("sam_exclusions", STATUS_FOUND, [item])
        cs = score([r])
        assert cs.composite_grade == 4

    def test_exact_legal_name_grade3_not_capped(self):
        item = _evidence(grade=3, match_type="exact_legal_name")
        r = _result("courtlistener", STATUS_FOUND, [item])
        cs = score([r])
        assert cs.composite_grade == 3


# ---------------------------------------------------------------------------
# Parent mismatch explained → downgrade to 1
# ---------------------------------------------------------------------------

class TestParentMismatchDowngrade:
    def test_parent_mismatch_with_public_explanation_downgraded_to_1(self):
        item = _evidence(
            source="sam_entity",
            grade=2,
            match_type="exact_uei",
            finding="Public-source risk indicator: parent UEI mismatch detected.",
            public_explanation=(
                "Parent UEI is publicly registered in SAM.gov and may reflect a "
                "legitimate subsidiary or mentor-protégé arrangement."
            ),
        )
        r = _result("sam_entity", STATUS_FOUND, [item])
        cs = score([r])
        assert cs.composite_grade <= 1

    def test_parent_mismatch_with_corroborating_grade4_not_masked(self):
        """Even if parent mismatch is downgraded, a separate grade-4 item still wins."""
        parent_item = _evidence(
            source="sam_entity",
            grade=2,
            match_type="exact_uei",
            finding="Parent UEI mismatch.",
            public_explanation="Parent publicly registered in SAM — may be subsidiary.",
        )
        excl_item = _evidence(
            source="sam_exclusions",
            grade=4,
            match_type="exact_uei",
            finding=(
                "Publicly corroborated procurement-risk indicator: active SAM exclusion "
                "during the award period under review — requires non-public agency review."
            ),
        )
        results = [
            _result("sam_entity", STATUS_FOUND, [parent_item]),
            _result("sam_exclusions", STATUS_FOUND, [excl_item]),
        ]
        cs = score(results)
        assert cs.composite_grade == 4


# ---------------------------------------------------------------------------
# OEM/sole-source downgrade → cap at 2
# ---------------------------------------------------------------------------

class TestOemSoleSourceDowngrade:
    def test_oem_explanation_caps_at_2(self):
        item = _evidence(
            source="usaspending",
            grade=3,
            match_type="exact_uei",
            finding="Public-source anomaly (possible OEM context): sole-source award.",
            public_explanation="OEM or specialised-equipment indicator present",
        )
        r = _result("usaspending", STATUS_FOUND, [item])
        cs = score([r])
        assert cs.composite_grade <= 2

    def test_oem_explanation_with_grade4_excl_still_grade4(self):
        oem_item = _evidence(
            source="usaspending",
            grade=3,
            match_type="exact_uei",
            finding="Sole-source OEM award.",
            public_explanation="OEM or specialised-equipment indicator present",
        )
        excl_item = _evidence(
            source="sam_exclusions",
            grade=4,
            match_type="exact_uei",
            finding=(
                "Active SAM exclusion during the award period under review — "
                "requires non-public agency review."
            ),
        )
        results = [
            _result("usaspending", STATUS_FOUND, [oem_item]),
            _result("sam_exclusions", STATUS_FOUND, [excl_item]),
        ]
        cs = score(results)
        assert cs.composite_grade == 4


# ---------------------------------------------------------------------------
# Missing API key / API error → incomplete_sources, no score reduction
# ---------------------------------------------------------------------------

class TestMissingKeyBehavior:
    def test_missing_key_marks_incomplete(self):
        results = [
            _result("sam_exclusions", STATUS_SKIPPED_NO_KEY, incomplete=True),
            _result("sam_entity", STATUS_SKIPPED_NO_KEY, incomplete=True),
        ]
        cs = score(results)
        assert "sam_exclusions" in cs.incomplete_sources
        assert "sam_entity" in cs.incomplete_sources

    def test_missing_key_does_not_reduce_grade_of_other_sources(self):
        """A grade-3 finding from CourtListener must not be reduced because SAM key is missing."""
        results = [
            _result("sam_exclusions", STATUS_SKIPPED_NO_KEY, incomplete=True),
            _result(
                "courtlistener",
                STATUS_FOUND,
                [_evidence(source="courtlistener", grade=3, match_type="exact_legal_name")],
            ),
        ]
        cs = score(results)
        assert cs.composite_grade == 3

    def test_api_error_marks_incomplete(self):
        results = [
            _result("gao", STATUS_API_ERROR, incomplete=True),
        ]
        cs = score(results)
        assert "gao" in cs.incomplete_sources

    def test_api_error_does_not_reduce_grade(self):
        results = [
            _result("gao", STATUS_API_ERROR, incomplete=True),
            _result(
                "doj",
                STATUS_FOUND,
                [_evidence(source="doj", grade=4, match_type="exact_legal_name",
                           raw={"has_procurement": True})],
            ),
        ]
        cs = score(results)
        assert cs.composite_grade == 4

    def test_missing_key_grade_0_run_surfaces_incomplete(self):
        """When only key-required sources were requested and all are skipped, grade=0 with incomplete."""
        results = [
            _result("sam_exclusions", STATUS_SKIPPED_NO_KEY, incomplete=True),
        ]
        cs = score(results)
        assert cs.composite_grade == 0
        assert cs.incomplete_sources


# ---------------------------------------------------------------------------
# Language constraints
# ---------------------------------------------------------------------------

FORBIDDEN_WORDS = ["fraudster", "criminal", "confirmed fraud", "guilty of", "convicted of"]


def _assert_no_forbidden_language(text: str) -> None:
    t = text.lower()
    for word in FORBIDDEN_WORDS:
        assert word not in t, (
            f"Forbidden language found in output: {word!r}\n"
            f"Full text:\n{text}"
        )


class TestLanguageConstraints:
    def test_grade0_summary_no_forbidden_words(self):
        cs = score([], entity_name="Test Corp")
        _assert_no_forbidden_language(cs.summary)

    def test_grade4_summary_no_forbidden_words(self):
        item = _evidence(
            source="sam_exclusions",
            grade=4,
            match_type="exact_uei",
            finding=(
                "Active SAM exclusion during the award period under review — "
                "requires non-public agency review."
            ),
        )
        cs = score([_result("sam_exclusions", STATUS_FOUND, [item])], entity_name="ACME Corp")
        _assert_no_forbidden_language(cs.summary)

    def test_all_summaries_contain_agency_review_language(self):
        """Summaries for grade 2+ should mention non-public agency review."""
        for grade_val in range(2, 6):
            item = _evidence(grade=grade_val, match_type="exact_legal_name")
            cs = score([_result("doj", STATUS_FOUND, [item])], entity_name="Test Corp")
            if cs.composite_grade >= 2:
                assert "agency review" in cs.summary.lower(), (
                    f"Grade {cs.composite_grade} summary missing 'agency review': {cs.summary[:200]}"
                )

    def test_incomplete_source_warning_in_summary(self):
        """Incomplete sources must appear prominently in the summary text."""
        cs = score(
            [_result("sam_exclusions", STATUS_SKIPPED_NO_KEY, incomplete=True)],
            entity_name="Test Corp",
        )
        assert "incomplete" in cs.summary.lower() or "source" in cs.summary.lower()

    def test_evidence_finding_no_forbidden_words(self):
        """EvidenceItem.finding text should not contain forbidden words."""
        item = _evidence(
            finding=(
                "Public-source risk indicator: entity appears in enforcement action. "
                "Requires non-public agency review."
            )
        )
        _assert_no_forbidden_language(item.finding)


# ---------------------------------------------------------------------------
# Reproducibility: same inputs → same output
# ---------------------------------------------------------------------------

class TestReproducibility:
    def test_deterministic_output(self):
        items = [
            _evidence(source="doj", grade=4, match_type="exact_legal_name", raw={"has_procurement": True}),
            _evidence(source="courtlistener", grade=3, match_type="exact_legal_name"),
            _evidence(source="usaspending", grade=2, match_type="exact_uei"),
        ]
        results = [
            _result("doj", STATUS_FOUND, [items[0]]),
            _result("courtlistener", STATUS_FOUND, [items[1]]),
            _result("usaspending", STATUS_FOUND, [items[2]]),
        ]
        cs1 = score(results, entity_name="ACME Corp")
        cs2 = score(results, entity_name="ACME Corp")
        assert cs1.composite_grade == cs2.composite_grade
        assert cs1.summary == cs2.summary


# ---------------------------------------------------------------------------
# CompositeScore.as_dict completeness
# ---------------------------------------------------------------------------

class TestCompositeScoreDict:
    def test_as_dict_contains_required_keys(self):
        cs = score([], entity_name="Test Corp")
        d = cs.as_dict()
        required = {
            "composite_grade", "grade_basis", "evidence_count",
            "evidence_items", "incomplete_sources", "skipped_sources",
            "all_source_statuses", "summary",
        }
        assert required <= set(d.keys()), f"Missing keys: {required - set(d.keys())}"

    def test_evidence_item_dict_contains_provenance(self):
        item = _evidence()
        d = item.as_dict()
        assert "source" in d
        assert "source_url" in d
        assert "source_retrieved_at" in d
        assert "match_type" in d
        assert "grade" in d
        assert "finding" in d


# ---------------------------------------------------------------------------
# Required new tests: match_confidence grading behavior
# ---------------------------------------------------------------------------

class TestHighConfidenceSamExclusionGrade:
    """High-confidence (UEI/CAGE) SAM exclusion must reach grade 4."""

    def test_high_confidence_sam_exclusion_reaches_grade_4(self):
        item = _evidence(
            source="sam_exclusions",
            grade=4,
            match_type="exact_uei",
            match_confidence=CONFIDENCE_HIGH,
            finding=(
                "Publicly corroborated procurement-risk indicator: SAM.gov exclusion record "
                "(ACTIVE) for entity. This exclusion appears to have been active during the "
                "award period under review — requires non-public agency review."
            ),
        )
        r = _result("sam_exclusions", STATUS_FOUND, [item])
        cs = score([r])
        assert cs.composite_grade == 4, (
            f"High-confidence SAM exclusion should reach grade 4, got {cs.composite_grade}"
        )
        # confirm no spurious downgrade from match_confidence
        top = cs.evidence_items[0]
        assert top.grade == 4
        assert top.match_confidence == CONFIDENCE_HIGH

    def test_high_confidence_not_downgraded_by_confidence_rule(self):
        item = _evidence(
            source="sam_exclusions",
            grade=4,
            match_type="exact_uei",
            match_confidence=CONFIDENCE_HIGH,
            finding="Active SAM exclusion during award period — requires non-public agency review.",
        )
        r = _result("sam_exclusions", STATUS_FOUND, [item])
        cs = score([r])
        assert cs.evidence_items[0].downgrade_reason is None


class TestLowConfidenceNameOnlyCap:
    """Low match_confidence hard-caps grade at 2, even if client sent grade=4."""

    def test_low_confidence_doj_hit_capped_at_2(self):
        item = _evidence(
            source="doj",
            grade=4,
            match_type="name_only",
            match_confidence=CONFIDENCE_LOW,
            finding=(
                "Publicly recorded enforcement action: DOJ document references entity name. "
                "Procurement/federal-funds terms present: True."
            ),
            raw={"has_procurement": True},
        )
        r = _result("doj", STATUS_FOUND, [item])
        cs = score([r])
        assert cs.composite_grade <= 2, (
            f"Low-confidence name-only DOJ hit should be capped at 2, got {cs.composite_grade}"
        )

    def test_low_confidence_grade_3_input_capped(self):
        item = _evidence(
            source="courtlistener",
            grade=3,
            match_type="name_only",
            match_confidence=CONFIDENCE_LOW,
            finding="Public-source risk indicator: name-only match in FCA case.",
        )
        r = _result("courtlistener", STATUS_FOUND, [item])
        cs = score([r])
        assert cs.composite_grade <= 2


class TestMissingApiKeyStatus:
    """Missing SAM API key must produce 'skipped_missing_api_key' in all_source_statuses."""

    def test_missing_sam_api_key_status_string(self):
        r = _result("sam_exclusions", STATUS_SKIPPED_NO_KEY, incomplete=True)
        cs = score([r])
        assert cs.all_source_statuses.get("sam_exclusions") == "skipped_missing_api_key", (
            f"Expected 'skipped_missing_api_key', got: "
            f"{cs.all_source_statuses.get('sam_exclusions')!r}"
        )
        assert "sam_exclusions" in cs.incomplete_sources
        assert "sam_exclusions" in cs.skipped_sources

    def test_missing_sam_entity_key_status_string(self):
        r = _result("sam_entity", STATUS_SKIPPED_NO_KEY, incomplete=True)
        cs = score([r])
        assert cs.all_source_statuses.get("sam_entity") == "skipped_missing_api_key"

    def test_network_disabled_marks_incomplete(self):
        r = _result("gao", STATUS_SKIPPED_NETWORK_DISABLED, incomplete=True)
        cs = score([r])
        assert cs.all_source_statuses.get("gao") == "skipped_network_disabled"
        assert "gao" in cs.incomplete_sources


class TestParentExplanationDowngrade:
    """Parent UEI mismatch with a public explanation must be downgraded to grade ≤ 1."""

    def test_parent_mismatch_explained_reduced_to_1(self):
        item = _evidence(
            source="sam_entity",
            grade=2,
            match_type="exact_uei",
            match_confidence=CONFIDENCE_HIGH,
            finding=(
                "Public-source risk indicator: SAM.gov entity lists an immediate parent UEI. "
                "If the entity claims an independent small-business set-aside, this affiliation "
                "requires non-public agency review to resolve."
            ),
            public_explanation=(
                "Parent UEI is publicly registered in SAM.gov and may reflect a "
                "legitimate subsidiary or mentor-protégé arrangement."
            ),
        )
        r = _result("sam_entity", STATUS_FOUND, [item])
        cs = score([r])
        assert cs.composite_grade <= 1, (
            f"Parent mismatch with public explanation should downgrade to ≤1, "
            f"got {cs.composite_grade}"
        )
        assert cs.evidence_items[0].downgrade_reason is not None

    def test_parent_mismatch_without_explanation_stays_grade_2(self):
        """Without a public explanation, the parent mismatch stays at its candidate grade."""
        item = _evidence(
            source="sam_entity",
            grade=2,
            match_type="exact_uei",
            match_confidence=CONFIDENCE_HIGH,
            finding="Parent UEI mismatch — no public explanation provided.",
        )
        r = _result("sam_entity", STATUS_FOUND, [item])
        cs = score([r])
        assert cs.composite_grade == 2
