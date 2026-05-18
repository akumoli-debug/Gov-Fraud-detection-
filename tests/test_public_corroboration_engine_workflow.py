"""
Integration-style tests for the public-corroboration workflow.

These tests mock all HTTP calls so no network access is required.
They validate:
  - Workflow runs end-to-end without crashing on missing API keys
  - Correct status codes for each source when key is absent
  - Correct status codes for each source on API error
  - Correct status codes on successful (mocked) responses
  - Name normalisation
  - Cache key construction
  - CLI exit codes
  - Report output structure (text, JSON, Markdown dossier, summary report)
  - Required Markdown dossier sections are present
  - Required summary report sections are present
  - No forbidden language in reports
"""

from __future__ import annotations

import json
import sys
import types
import unittest
from io import StringIO
from unittest.mock import MagicMock, patch

import pytest

from public_corroboration_engine.clients.base import (
    normalize_name,
    names_match_exact,
    names_match_contains,
    STATUS_FOUND,
    STATUS_NOT_FOUND,
    STATUS_SKIPPED_NO_KEY,
    STATUS_API_ERROR,
    STATUS_SKIPPED_NETWORK_DISABLED,
    CONFIDENCE_HIGH,
    CONFIDENCE_LOW,
)
from public_corroboration_engine.clients.sam_exclusions import _exclusion_active_during, _parse_date
from public_corroboration_engine.workflows.run_public_corroboration import run_corroboration, main
from public_corroboration_engine.report import (
    render_text_report,
    render_json_report,
    render_markdown_dossier,
    render_markdown_summary_report,
    _derive_recommended_label,
    _derive_recommended_next_step,
    _derive_analyst_confidence,
    _derive_source_completeness,
)

# ---------------------------------------------------------------------------
# Name normalisation tests
# ---------------------------------------------------------------------------

class TestNormalizeName:
    def test_strips_legal_suffixes(self):
        assert normalize_name("Acme Solutions LLC") == normalize_name("Acme Solutions")

    def test_case_insensitive(self):
        assert normalize_name("ACME CORP") == normalize_name("acme corp")

    def test_collapses_whitespace(self):
        assert normalize_name("Acme  Federal  Solutions") == normalize_name("Acme Federal Solutions")

    def test_strips_punctuation(self):
        assert normalize_name("Acme, Federal Solutions.") == normalize_name("Acme Federal Solutions")

    def test_empty_string(self):
        assert normalize_name("") == ""

    def test_unicode_normalised(self):
        assert normalize_name("Ácmé Corp") == normalize_name("Acme Corp")

    def test_short_tokens_not_matched(self):
        assert not names_match_contains("Acm", "Acme Federal Solutions LLC")


class TestNameMatchExact:
    def test_exact_match_with_suffix(self):
        assert names_match_exact("Acme Federal Solutions LLC", "Acme Federal Solutions")

    def test_no_match_different_name(self):
        assert not names_match_exact("Acme Federal", "Global Systems Inc")

    def test_empty_inputs(self):
        assert not names_match_exact("", "Acme")
        assert not names_match_exact("Acme", "")


class TestNamesMatchContains:
    def test_query_contained_in_candidate(self):
        assert names_match_contains("Acme Federal", "Acme Federal Solutions LLC")

    def test_candidate_contained_in_query(self):
        assert names_match_contains("Acme Federal Solutions LLC", "Acme Federal")

    def test_no_match(self):
        assert not names_match_contains("Global Systems", "Acme Federal Solutions")

    def test_short_query_rejected(self):
        assert not names_match_contains("Acm", "Acme Corp")


# ---------------------------------------------------------------------------
# Exclusion overlap logic
# ---------------------------------------------------------------------------

class TestExclusionActiveDuring:
    def test_active_exclusion_during_award(self):
        assert _exclusion_active_during("2021-01-01", None, "2021-06-01", "2022-06-01")

    def test_exclusion_before_award(self):
        assert not _exclusion_active_during("2019-01-01", "2020-12-31", "2021-06-01", "2022-06-01")

    def test_exclusion_after_award(self):
        assert not _exclusion_active_during("2023-01-01", None, "2021-06-01", "2022-06-01")

    def test_no_effective_date_assumes_overlap(self):
        assert _exclusion_active_during(None, None, "2021-01-01", "2022-01-01")

    def test_exclusion_spans_award_period(self):
        assert _exclusion_active_during("2020-01-01", "2023-12-31", "2021-01-01", "2022-01-01")

    def test_exclusion_starts_at_award_end(self):
        assert _exclusion_active_during("2022-06-01", None, "2021-06-01", "2022-06-01")

    def test_exclusion_ends_at_award_start(self):
        assert _exclusion_active_during("2021-01-01", "2021-06-01", "2021-06-01", "2022-06-01")


class TestParseDate:
    def test_iso_format(self):
        d = _parse_date("2021-06-15")
        assert d is not None
        assert d.year == 2021
        assert d.month == 6

    def test_us_format(self):
        d = _parse_date("06/15/2021")
        assert d is not None
        assert d.year == 2021

    def test_none_input(self):
        assert _parse_date(None) is None

    def test_empty_string(self):
        assert _parse_date("") is None


# ---------------------------------------------------------------------------
# Workflow: missing API keys → no crash, correct status
# ---------------------------------------------------------------------------

class TestWorkflowMissingKeys:
    """Ensure missing API keys result in skipped_missing_api_key, not crashes."""

    @patch.dict("os.environ", {}, clear=True)
    @patch("public_corroboration_engine.clients.usaspending.fetch_json")
    @patch("public_corroboration_engine.clients.courtlistener.fetch_json")
    @patch("public_corroboration_engine.clients.gao.fetch_json")
    @patch("public_corroboration_engine.clients.doj_oig_search.fetch_json")
    def test_no_sam_key_workflow_completes(self, mock_doj_oig, mock_gao, mock_cl, mock_usa):
        mock_usa.return_value = {"results": []}
        mock_cl.return_value = {"results": []}
        mock_gao.return_value = {"results": []}
        mock_doj_oig.return_value = {"results": []}

        result = run_corroboration(
            name="Test Entity LLC",
            uei="ABC123456789",
        )

        statuses = result["composite_score"]["all_source_statuses"]
        assert statuses.get("sam_entity") == STATUS_SKIPPED_NO_KEY
        assert statuses.get("sam_exclusions") == STATUS_SKIPPED_NO_KEY
        assert result["composite_score"]["composite_grade"] == 0

        incomplete = result["composite_score"]["incomplete_sources"]
        assert "sam_entity" in incomplete
        assert "sam_exclusions" in incomplete

    @patch.dict("os.environ", {}, clear=True)
    @patch("public_corroboration_engine.clients.usaspending.fetch_json")
    @patch("public_corroboration_engine.clients.courtlistener.fetch_json")
    @patch("public_corroboration_engine.clients.gao.fetch_json")
    @patch("public_corroboration_engine.clients.doj_oig_search.fetch_json")
    def test_no_sam_key_does_not_reduce_high_grade(self, mock_doj_oig, mock_gao, mock_cl, mock_usa):
        """A grade-4 DOJ hit must survive even when SAM key is absent."""
        mock_usa.return_value = {"results": []}
        mock_cl.return_value = {"results": []}
        mock_gao.return_value = {"results": []}
        mock_doj_oig.return_value = {
            "results": [{
                "title": "Test Entity LLC Settles False Claims Act Allegations",
                "body": (
                    "Test Entity LLC agreed to pay $10 million to resolve allegations "
                    "that it submitted false claims under federal contracts. "
                    "The settlement involved procurement of IT services."
                ),
                "changed": "2023-01-15",
                "url": "/opa/pr/2023/test-entity",
                "type": "press_release",
            }]
        }

        result = run_corroboration(
            name="Test Entity LLC",
            uei="ABC123456789",
            sources=["usaspending", "sam_entity", "sam_exclusions", "courtlistener", "gao", "doj", "oig"],
        )

        grade = result["composite_score"]["composite_grade"]
        assert grade >= 3, f"Expected grade >= 3 from DOJ hit, got {grade}"


# ---------------------------------------------------------------------------
# Workflow: API errors → checked_api_error, workflow continues
# ---------------------------------------------------------------------------

class TestWorkflowApiErrors:
    @patch.dict("os.environ", {"SAM_API_KEY": "testkey"})
    @patch("public_corroboration_engine.clients.sam_exclusions.fetch_json", side_effect=RuntimeError("HTTP 503"))
    @patch("public_corroboration_engine.clients.sam_entity.fetch_json", side_effect=RuntimeError("HTTP 503"))
    @patch("public_corroboration_engine.clients.usaspending.fetch_json", return_value={"results": []})
    @patch("public_corroboration_engine.clients.courtlistener.fetch_json", return_value={"results": []})
    @patch("public_corroboration_engine.clients.gao.fetch_json", return_value={"results": []})
    @patch("public_corroboration_engine.clients.doj_oig_search.fetch_json", return_value={"results": []})
    def test_sam_api_error_marks_incomplete(self, *mocks):
        result = run_corroboration(name="Test Entity LLC", uei="ABC123456789")
        statuses = result["composite_score"]["all_source_statuses"]
        assert statuses.get("sam_exclusions") == STATUS_API_ERROR
        assert "sam_exclusions" in result["composite_score"]["incomplete_sources"]

    @patch.dict("os.environ", {"SAM_API_KEY": "testkey"})
    @patch("public_corroboration_engine.clients.sam_exclusions.fetch_json", side_effect=RuntimeError("timeout"))
    @patch("public_corroboration_engine.clients.sam_entity.fetch_json", side_effect=RuntimeError("timeout"))
    @patch("public_corroboration_engine.clients.usaspending.fetch_json", return_value={"results": []})
    @patch("public_corroboration_engine.clients.courtlistener.fetch_json", return_value={"results": []})
    @patch("public_corroboration_engine.clients.gao.fetch_json", return_value={"results": []})
    @patch("public_corroboration_engine.clients.doj_oig_search.fetch_json", return_value={"results": []})
    def test_api_error_does_not_crash_workflow(self, *mocks):
        result = run_corroboration(name="Test Entity LLC", uei="ABC123456789")
        assert "composite_score" in result
        assert "run_metadata" in result


# ---------------------------------------------------------------------------
# Workflow metadata completeness
# ---------------------------------------------------------------------------

class TestWorkflowMetadata:
    @patch.dict("os.environ", {}, clear=True)
    @patch("public_corroboration_engine.clients.usaspending.fetch_json", return_value={"results": []})
    @patch("public_corroboration_engine.clients.courtlistener.fetch_json", return_value={"results": []})
    @patch("public_corroboration_engine.clients.gao.fetch_json", return_value={"results": []})
    @patch("public_corroboration_engine.clients.doj_oig_search.fetch_json", return_value={"results": []})
    def test_metadata_fields_present(self, *mocks):
        result = run_corroboration(
            name="Test Corp",
            uei="ABC123456789",
            cage="1A2B3",
            naics="541512",
            award_start="2021-01-01",
            award_end="2023-12-31",
        )
        meta = result["run_metadata"]
        assert meta["entity_name"] == "Test Corp"
        assert meta["uei"] == "ABC123456789"
        assert meta["cage"] == "1A2B3"
        assert meta["naics"] == "541512"
        assert meta["award_start"] == "2021-01-01"
        assert meta["award_end"] == "2023-12-31"
        assert "run_timestamp" in meta
        assert "disclaimer" in meta
        assert "tool_version" in meta

    @patch.dict("os.environ", {}, clear=True)
    @patch("public_corroboration_engine.clients.usaspending.fetch_json", return_value={"results": []})
    @patch("public_corroboration_engine.clients.courtlistener.fetch_json", return_value={"results": []})
    @patch("public_corroboration_engine.clients.gao.fetch_json", return_value={"results": []})
    @patch("public_corroboration_engine.clients.doj_oig_search.fetch_json", return_value={"results": []})
    def test_pipeline_flags_stored_in_metadata(self, *mocks):
        result = run_corroboration(
            name="Test Corp",
            pipeline_flags=["NAICS mismatch", "Sole-source concentration"],
        )
        assert result["run_metadata"]["pipeline_flags"] == [
            "NAICS mismatch",
            "Sole-source concentration",
        ]

    @patch.dict("os.environ", {}, clear=True)
    @patch("public_corroboration_engine.clients.usaspending.fetch_json", return_value={"results": []})
    @patch("public_corroboration_engine.clients.courtlistener.fetch_json", return_value={"results": []})
    @patch("public_corroboration_engine.clients.gao.fetch_json", return_value={"results": []})
    @patch("public_corroboration_engine.clients.doj_oig_search.fetch_json", return_value={"results": []})
    def test_pipeline_flags_default_to_empty_list(self, *mocks):
        result = run_corroboration(name="Test Corp")
        assert result["run_metadata"]["pipeline_flags"] == []

    @patch.dict("os.environ", {}, clear=True)
    @patch("public_corroboration_engine.clients.usaspending.fetch_json", return_value={"results": []})
    @patch("public_corroboration_engine.clients.courtlistener.fetch_json", return_value={"results": []})
    @patch("public_corroboration_engine.clients.gao.fetch_json", return_value={"results": []})
    @patch("public_corroboration_engine.clients.doj_oig_search.fetch_json", return_value={"results": []})
    def test_disclaimer_no_forbidden_words(self, *mocks):
        result = run_corroboration(name="Test Corp")
        disclaimer = result["run_metadata"]["disclaimer"].lower()
        for word in ["fraudster", "criminal", "guilty", "convicted"]:
            assert word not in disclaimer, f"Forbidden word {word!r} in disclaimer"


# ---------------------------------------------------------------------------
# Derived-field helpers
# ---------------------------------------------------------------------------

class TestDerivedFields:
    def test_recommended_label_grades(self):
        assert _derive_recommended_label(0) == "no_public_indicator"
        assert _derive_recommended_label(1) == "publicly_explained_low_risk"
        assert _derive_recommended_label(2) == "unresolved_moderate_risk_indicator"
        assert _derive_recommended_label(3) == "strong_unresolved_risk_indicator"
        assert _derive_recommended_label(4) == "very_strong_unresolved_risk_indicator"
        assert _derive_recommended_label(5) == "multiple_very_strong_unresolved_risk_indicators"

    def test_recommended_next_step_grade_0_complete(self):
        assert _derive_recommended_next_step(0, [], []) == "no_action_publicly_explained"

    def test_recommended_next_step_grade_0_incomplete(self):
        assert _derive_recommended_next_step(0, ["sam_entity"], []) == "monitor"

    def test_recommended_next_step_grade_1(self):
        assert _derive_recommended_next_step(1, [], []) == "no_action_publicly_explained"

    def test_recommended_next_step_grade_2(self):
        assert _derive_recommended_next_step(2, [], []) == "manual_public_review"

    def test_recommended_next_step_grade_3(self):
        assert _derive_recommended_next_step(3, [], []) == "agency_file_review"

    def test_recommended_next_step_grade_4(self):
        step = _derive_recommended_next_step(4, [], [])
        assert step == "referral_review_if_nonpublic_evidence_confirms"

    def test_recommended_next_step_grade_5(self):
        step = _derive_recommended_next_step(5, [], [])
        assert step == "referral_review_if_nonpublic_evidence_confirms"

    def test_analyst_confidence_all_complete(self):
        confidence = _derive_analyst_confidence(3, [], {"usaspending": "checked_found", "doj": "checked_found"})
        assert "high" in confidence.lower()

    def test_analyst_confidence_incomplete(self):
        statuses = {
            "usaspending": "found", "sam_entity": "skipped_missing_api_key",
            "sam_exclusions": "skipped_missing_api_key",
        }
        confidence = _derive_analyst_confidence(0, ["sam_entity", "sam_exclusions"], statuses)
        assert "moderate" in confidence.lower() or "low" in confidence.lower()

    def test_source_completeness_all_complete(self):
        statuses = {"usaspending": "checked_found", "doj": "checked_not_found"}
        result = _derive_source_completeness(statuses, [])
        assert "complete" in result.lower()
        assert "incomplete" not in result.lower()

    def test_source_completeness_with_gaps(self):
        statuses = {
            "usaspending": "found",
            "sam_entity": "skipped_missing_api_key",
        }
        result = _derive_source_completeness(statuses, ["sam_entity"])
        assert "incomplete" in result.lower()


# ---------------------------------------------------------------------------
# Report rendering — plain text
# ---------------------------------------------------------------------------

class TestReportRendering:
    def _sample_result(self, grade: int = 0) -> dict:
        return {
            "run_metadata": {
                "entity_name": "Test Corp",
                "uei": "ABC123456789",
                "cage": None,
                "naics": "541512",
                "award_start": "2021-01-01",
                "award_end": "2023-12-31",
                "run_timestamp": "2026-05-17T00:00:00+00:00",
                "sources_requested": ["usaspending", "doj"],
                "pipeline_flags": [],
                "tool_version": "1.0.0",
                "disclaimer": (
                    "This report contains public-source risk indicators only. "
                    "Requires non-public agency review."
                ),
            },
            "composite_score": {
                "composite_grade": grade,
                "grade_basis": [f"Test basis for grade {grade}"],
                "evidence_count": 0,
                "evidence_items": [],
                "incomplete_sources": [],
                "skipped_sources": [],
                "all_source_statuses": {"usaspending": "checked_not_found", "doj": "checked_not_found"},
                "summary": "No public-source indicators found.",
            },
            "source_results": [],
        }

    def test_text_report_contains_entity_name(self):
        report = render_text_report(self._sample_result())
        assert "Test Corp" in report

    def test_text_report_contains_grade(self):
        report = render_text_report(self._sample_result(grade=3))
        assert "3/5" in report or "Grade: 3" in report or "GRADE: 3" in report

    def test_text_report_contains_disclaimer(self):
        report = render_text_report(self._sample_result())
        assert "public-source risk indicator" in report.lower() or "disclaimer" in report.lower()

    def test_text_report_contains_recommended_next_step(self):
        report = render_text_report(self._sample_result(grade=3))
        assert "agency_file_review" in report

    def test_json_report_is_valid_json(self):
        result = self._sample_result(grade=2)
        json_str = render_json_report(result)
        parsed = json.loads(json_str)
        assert parsed["composite_score"]["composite_grade"] == 2

    def test_text_report_incomplete_sources_warning(self):
        result = self._sample_result()
        result["composite_score"]["incomplete_sources"] = ["sam_entity", "sam_exclusions"]
        report = render_text_report(result)
        assert "incomplete" in report.lower() or "warning" in report.lower()

    def test_text_report_no_forbidden_language(self):
        for grade in range(6):
            report = render_text_report(self._sample_result(grade=grade))
            report_lower = report.lower()
            for word in ["fraudster", "criminal", "confirmed fraud", "guilty of", "convicted of"]:
                assert word not in report_lower, (
                    f"Forbidden word {word!r} in grade-{grade} text report"
                )


# ---------------------------------------------------------------------------
# Markdown dossier — required sections
# ---------------------------------------------------------------------------

_REQUIRED_DOSSIER_SECTIONS = [
    "## Executive Summary",
    "## Why This Candidate Surfaced",
    "## What Public Records Corroborate",
    "## What Public Records Explain Away",
    "## What Remains Unresolved",
    "## What Would Require Non-Public Agency Data",
    "## Source-by-Source Findings",
    "## Evidence Table",
    "## Innocent Explanations to Test",
    "## Recommended Next Step",
    "## Legal/Safety Note",
]

_REQUIRED_DOSSIER_EXECUTIVE_FIELDS = [
    "Evidence grade",
    "Recommended label",
    "Recommended next step",
    "Analyst confidence",
    "Source completeness",
    "UEI",
]


class TestMarkdownDossier:
    def _sample_result(self, grade: int = 0, incomplete: list = None) -> dict:
        return {
            "run_metadata": {
                "entity_name": "Acme Federal Solutions LLC",
                "uei": "ABCDE12345FG",
                "cage": "1A2B3",
                "naics": "541512",
                "award_start": "2021-01-01",
                "award_end": "2023-12-31",
                "run_timestamp": "2026-05-17T00:00:00+00:00",
                "sources_requested": ["usaspending", "sam_entity", "doj"],
                "pipeline_flags": ["NAICS mismatch detected"],
                "tool_version": "1.0.0",
                "disclaimer": "public-source risk indicators only",
            },
            "composite_score": {
                "composite_grade": grade,
                "grade_basis": ["usaspending: sole-source award anomaly"],
                "evidence_count": 0,
                "evidence_items": [],
                "incomplete_sources": incomplete or [],
                "skipped_sources": [],
                "all_source_statuses": {
                    "usaspending": "checked_not_found",
                    "sam_entity": "skipped_missing_api_key" if incomplete else "checked_not_found",
                    "doj": "checked_not_found",
                },
                "summary": "Test summary.",
            },
            "source_results": [],
        }

    def _dossier(self, grade: int = 0, incomplete: list = None, pipeline_flags=None) -> str:
        return render_markdown_dossier(
            self._sample_result(grade=grade, incomplete=incomplete),
            pipeline_flags=pipeline_flags,
        )

    def test_title_contains_entity_name(self):
        dossier = self._dossier()
        assert "# Acme Federal Solutions LLC" in dossier

    def test_all_required_sections_present(self):
        dossier = self._dossier()
        for section in _REQUIRED_DOSSIER_SECTIONS:
            assert section in dossier, f"Missing required section: {section!r}"

    def test_executive_summary_fields_present(self):
        dossier = self._dossier(grade=3)
        for field in _REQUIRED_DOSSIER_EXECUTIVE_FIELDS:
            assert field in dossier, f"Missing executive summary field: {field!r}"

    def test_grade_appears_in_executive_summary(self):
        dossier = self._dossier(grade=3)
        assert "3/5" in dossier

    def test_recommended_label_appears(self):
        dossier = self._dossier(grade=3)
        assert "strong_unresolved_risk_indicator" in dossier

    def test_recommended_next_step_grade_0_complete(self):
        dossier = self._dossier(grade=0, incomplete=[])
        assert "no_action_publicly_explained" in dossier

    def test_recommended_next_step_grade_0_incomplete(self):
        dossier = self._dossier(grade=0, incomplete=["sam_entity"])
        assert "monitor" in dossier

    def test_recommended_next_step_grade_2(self):
        dossier = self._dossier(grade=2)
        assert "manual_public_review" in dossier

    def test_recommended_next_step_grade_3(self):
        dossier = self._dossier(grade=3)
        assert "agency_file_review" in dossier

    def test_recommended_next_step_grade_4(self):
        dossier = self._dossier(grade=4)
        assert "referral_review_if_nonpublic_evidence_confirms" in dossier

    def test_pipeline_flags_displayed_when_provided(self):
        dossier = self._dossier(pipeline_flags=["NAICS mismatch", "Concentration flag"])
        assert "NAICS mismatch" in dossier
        assert "Concentration flag" in dossier

    def test_pipeline_flags_from_metadata_when_not_passed(self):
        dossier = render_markdown_dossier(self._sample_result())
        assert "NAICS mismatch detected" in dossier

    def test_incomplete_source_warning_in_executive_summary(self):
        dossier = self._dossier(incomplete=["sam_entity"])
        assert "INCOMPLETE" in dossier or "incomplete" in dossier.lower()

    def test_legal_safety_note_present(self):
        dossier = self._dossier()
        assert "does not allege fraud or wrongdoing" in dossier

    def test_no_forbidden_language(self):
        for grade in range(6):
            dossier = self._dossier(grade=grade)
            dossier_lower = dossier.lower()
            for word in ["fraudster", "criminal", "confirmed fraud", "guilty of", "convicted of"]:
                assert word not in dossier_lower, (
                    f"Forbidden word {word!r} in grade-{grade} Markdown dossier"
                )

    def test_evidence_table_section_present_with_no_evidence(self):
        dossier = self._dossier()
        assert "## Evidence Table" in dossier
        assert "no evidence items" in dossier.lower() or "not ruled out" in dossier.lower()

    def test_evidence_table_with_evidence_items(self):
        result = self._sample_result(grade=3)
        result["composite_score"]["evidence_items"] = [
            {
                "source": "doj",
                "grade": 3,
                "match_type": "exact_legal_name",
                "finding": "Acme Federal Solutions LLC paid $1M to settle procurement allegations.",
                "source_url": "https://www.justice.gov/opa/pr/2022/acme",
                "source_retrieved_at": "2026-05-17T00:00:00Z",
                "downgrade_reason": None,
                "public_explanation": None,
            }
        ]
        dossier = render_markdown_dossier(result)
        assert "## Evidence Table" in dossier
        # Table should contain the evidence row
        assert "DOJ/Public Enforcement" in dossier
        assert "exact_legal_name" in dossier

    def test_source_by_source_findings_has_expected_sources(self):
        dossier = self._dossier()
        assert "### USASpending" in dossier
        assert "### DOJ/Public Enforcement" in dossier

    def test_innocent_explanations_section_nonempty(self):
        dossier = self._dossier()
        assert "## Innocent Explanations to Test" in dossier
        idx = dossier.index("## Innocent Explanations to Test")
        # The section should contain at least one bullet
        section_text = dossier[idx:]
        assert "- " in section_text

    def test_non_public_agency_data_section_has_examples(self):
        dossier = self._dossier()
        assert "## What Would Require Non-Public Agency Data" in dossier
        assert "Invoices" in dossier
        assert "Contracting officer" in dossier

    def test_what_corroborates_empty_message_when_no_high_grade_items(self):
        dossier = self._dossier(grade=0)
        assert "## What Public Records Corroborate" in dossier
        assert "absence of public evidence" in dossier.lower()

    def test_what_explains_away_empty_message_when_nothing_explained(self):
        dossier = self._dossier(grade=0)
        assert "## What Public Records Explain Away" in dossier

    def test_dossier_with_downgraded_evidence(self):
        result = self._sample_result(grade=1)
        result["composite_score"]["evidence_items"] = [
            {
                "source": "usaspending",
                "grade": 1,
                "match_type": "name_only",
                "finding": "Name-only match on sole-source award.",
                "source_url": "https://usaspending.gov/award/123",
                "source_retrieved_at": "2026-05-17T00:00:00Z",
                "downgrade_reason": "Name-only match; grade capped at 2.",
                "public_explanation": None,
            }
        ]
        dossier = render_markdown_dossier(result)
        assert "Downgraded" in dossier or "downgrade" in dossier.lower()
        assert "## What Public Records Explain Away" in dossier


# ---------------------------------------------------------------------------
# Markdown summary report — required sections
# ---------------------------------------------------------------------------

_REQUIRED_SUMMARY_SECTIONS = [
    "## Executive Summary",
    "## Source Coverage",
    "## Top Candidates by Public Evidence Grade",
    "## Counts by Recommended Label",
    "## Counts by Recommended Next Step",
    "## Productization Note",
    "## Important: Absence of Public Evidence Is Not Proof of Innocence",
]


class TestMarkdownSummaryReport:
    def _sample_results(self, grades=(0, 2, 4)) -> list:
        results = []
        for i, grade in enumerate(grades):
            results.append({
                "run_metadata": {
                    "entity_name": f"Entity {i + 1} Corp",
                    "uei": f"UEI{i:010d}",
                    "cage": None,
                    "naics": "541512",
                    "award_start": "2021-01-01",
                    "award_end": "2023-12-31",
                    "run_timestamp": "2026-05-17T00:00:00+00:00",
                    "sources_requested": ["usaspending", "doj"],
                    "pipeline_flags": [],
                    "tool_version": "1.0.0",
                    "disclaimer": "public-source risk indicators only",
                },
                "composite_score": {
                    "composite_grade": grade,
                    "grade_basis": [f"Grade {grade} basis"],
                    "evidence_count": 1 if grade > 0 else 0,
                    "evidence_items": [],
                    "incomplete_sources": ["sam_entity"] if grade == 2 else [],
                    "skipped_sources": ["sam_entity"] if grade == 2 else [],
                    "all_source_statuses": {
                        "usaspending": "checked_found" if grade > 0 else "checked_not_found",
                        "doj": "checked_not_found",
                        "sam_entity": "skipped_missing_api_key" if grade == 2 else "checked_not_found",
                    },
                    "summary": f"Summary for grade {grade}.",
                },
                "source_results": [],
            })
        return results

    def test_all_required_sections_present(self):
        report = render_markdown_summary_report(self._sample_results())
        for section in _REQUIRED_SUMMARY_SECTIONS:
            assert section in report, f"Missing required section: {section!r}"

    def test_title_present(self):
        report = render_markdown_summary_report(self._sample_results())
        assert "# Public Corroboration Engine" in report

    def test_entity_count_in_executive_summary(self):
        report = render_markdown_summary_report(self._sample_results(grades=(0, 2, 4)))
        assert "3" in report  # 3 entities

    def test_top_candidates_table_has_highest_grade_first(self):
        report = render_markdown_summary_report(self._sample_results(grades=(0, 2, 4)))
        pos_grade4 = report.index("**4/5**")
        pos_grade2 = report.index("**2/5**")
        assert pos_grade4 < pos_grade2, "Grade 4 entity should appear before grade 2 in ranking"

    def test_label_counts_table_present(self):
        report = render_markdown_summary_report(self._sample_results())
        assert "no_public_indicator" in report
        assert "unresolved_moderate_risk_indicator" in report
        assert "very_strong_unresolved_risk_indicator" in report

    def test_next_step_counts_table_present(self):
        report = render_markdown_summary_report(self._sample_results())
        assert "manual_public_review" in report or "no_action" in report

    def test_incomplete_source_warning_shown_when_applicable(self):
        report = render_markdown_summary_report(self._sample_results(grades=(2,)))
        assert "## Incomplete Source Warnings" in report
        assert "sam_entity" in report.lower() or "SAM Entity" in report

    def test_no_incomplete_warning_when_all_sources_complete(self):
        # All grade-0 entities in _sample_results have no incomplete sources
        report = render_markdown_summary_report(self._sample_results(grades=(0, 0)))
        assert "## Incomplete Source Warnings" not in report

    def test_prime_file_note_shown_when_provided(self):
        report = render_markdown_summary_report(
            self._sample_results(),
            prime_file_note="Only FY2023 part01_of03 ingested",
        )
        assert "## Prime Data Completeness Note" in report
        assert "part01_of03" in report

    def test_prime_file_note_absent_when_not_provided(self):
        report = render_markdown_summary_report(self._sample_results())
        assert "## Prime Data Completeness Note" not in report

    def test_productization_note_mentions_dhs_oig(self):
        report = render_markdown_summary_report(self._sample_results())
        assert "DHS/OIG" in report

    def test_absence_of_evidence_warning_present(self):
        report = render_markdown_summary_report(self._sample_results())
        assert "Absence of Public Evidence Is Not Proof of Innocence" in report
        assert "no_public_indicator" in report or "grade of 0" in report.lower()

    def test_no_forbidden_language_in_summary(self):
        report = render_markdown_summary_report(self._sample_results())
        report_lower = report.lower()
        for word in ["fraudster", "criminal", "confirmed fraud", "guilty of", "convicted of"]:
            assert word not in report_lower, f"Forbidden word {word!r} in summary report"

    def test_empty_results_list(self):
        report = render_markdown_summary_report([])
        assert "# Public Corroboration Engine" in report
        assert "Total entities reviewed" in report
        for section in _REQUIRED_SUMMARY_SECTIONS:
            assert section in report, f"Missing section in empty-results report: {section!r}"

    def test_run_label_appears_in_report(self):
        report = render_markdown_summary_report(
            self._sample_results(),
            run_label="Q2 FY2024 OIG Batch",
        )
        assert "Q2 FY2024 OIG Batch" in report

    def test_source_coverage_table_has_all_sources(self):
        report = render_markdown_summary_report(self._sample_results())
        # At least the sources present in the sample results should appear
        assert "USASpending" in report
        assert "DOJ/Public Enforcement" in report


# ---------------------------------------------------------------------------
# CLI exit codes
# ---------------------------------------------------------------------------

class TestCliExitCodes:
    @patch.dict("os.environ", {}, clear=True)
    @patch("public_corroboration_engine.clients.usaspending.fetch_json", return_value={"results": []})
    @patch("public_corroboration_engine.clients.courtlistener.fetch_json", return_value={"results": []})
    @patch("public_corroboration_engine.clients.gao.fetch_json", return_value={"results": []})
    @patch("public_corroboration_engine.clients.doj_oig_search.fetch_json", return_value={"results": []})
    def test_exit_code_0_for_clean_entity(self, *mocks):
        code = main(["--name", "Clean Corp LLC"])
        assert code == 0 or code == 5  # 5 if SAM key missing and grade=0

    def test_exit_code_4_for_bad_source(self):
        code = main(["--name", "Test", "--sources", "invalid_source"])
        assert code == 4

    def test_exit_code_0_for_missing_name_and_candidates(self):
        # With neither --name nor --candidates, the CLI prints a helpful message and exits 0
        code = main([])
        assert code == 0

    @patch.dict("os.environ", {}, clear=True)
    @patch("public_corroboration_engine.clients.usaspending.fetch_json", return_value={"results": []})
    @patch("public_corroboration_engine.clients.courtlistener.fetch_json", return_value={"results": []})
    @patch("public_corroboration_engine.clients.gao.fetch_json", return_value={"results": []})
    @patch("public_corroboration_engine.clients.doj_oig_search.fetch_json", return_value={"results": []})
    def test_json_format_flag(self, *mocks):
        buf = StringIO()
        old_stdout = sys.stdout
        sys.stdout = buf
        try:
            code = main(["--name", "Test Corp", "--format", "json"])
        finally:
            sys.stdout = old_stdout
        output = buf.getvalue()
        try:
            parsed = json.loads(output)
            assert "composite_score" in parsed
        except json.JSONDecodeError:
            pytest.fail(
                f"--format json did not produce valid JSON on stdout. Got: {output[:200]}"
            )

    @patch.dict("os.environ", {}, clear=True)
    @patch("public_corroboration_engine.clients.usaspending.fetch_json", return_value={"results": []})
    @patch("public_corroboration_engine.clients.courtlistener.fetch_json", return_value={"results": []})
    @patch("public_corroboration_engine.clients.gao.fetch_json", return_value={"results": []})
    @patch("public_corroboration_engine.clients.doj_oig_search.fetch_json", return_value={"results": []})
    def test_md_format_flag_produces_dossier(self, *mocks):
        buf = StringIO()
        old_stdout = sys.stdout
        sys.stdout = buf
        try:
            code = main(["--name", "Test Corp", "--format", "md"])
        finally:
            sys.stdout = old_stdout
        output = buf.getvalue()
        assert "# Test Corp" in output
        assert "## Executive Summary" in output
        assert "## Recommended Next Step" in output
        assert "## Legal/Safety Note" in output

    @patch.dict("os.environ", {}, clear=True)
    @patch("public_corroboration_engine.clients.usaspending.fetch_json", return_value={"results": []})
    @patch("public_corroboration_engine.clients.courtlistener.fetch_json", return_value={"results": []})
    @patch("public_corroboration_engine.clients.gao.fetch_json", return_value={"results": []})
    @patch("public_corroboration_engine.clients.doj_oig_search.fetch_json", return_value={"results": []})
    def test_pipeline_flags_cli_arg(self, *mocks):
        buf = StringIO()
        old_stdout = sys.stdout
        sys.stdout = buf
        try:
            code = main([
                "--name", "Test Corp",
                "--format", "md",
                "--pipeline-flags", "NAICS mismatch,Sole-source concentration",
            ])
        finally:
            sys.stdout = old_stdout
        output = buf.getvalue()
        assert "NAICS mismatch" in output
        assert "Sole-source concentration" in output


# ---------------------------------------------------------------------------
# Source result dict structure
# ---------------------------------------------------------------------------

class TestSourceResultDict:
    def test_source_result_as_dict_complete(self):
        from public_corroboration_engine.clients.base import SourceResult
        r = SourceResult(
            source="test",
            status=STATUS_NOT_FOUND,
        )
        d = r.as_dict()
        assert "source" in d
        assert "status" in d
        assert "evidence" in d
        assert "incomplete" in d

    def test_source_result_error_in_dict_when_present(self):
        from public_corroboration_engine.clients.base import SourceResult
        r = SourceResult(
            source="test",
            status=STATUS_API_ERROR,
            error="Something went wrong",
            incomplete=True,
        )
        d = r.as_dict()
        assert d["error"] == "Something went wrong"
        assert d["incomplete"] is True


# ---------------------------------------------------------------------------
# Required new tests: network-disabled mode and dossier provenance fields
# ---------------------------------------------------------------------------

class TestNetworkDisabledMode:
    """CORROBORATION_NETWORK_DISABLED=1 must cause all network-backed sources to return
    skipped_network_disabled and mark the run as incomplete."""

    @patch.dict("os.environ", {"CORROBORATION_NETWORK_DISABLED": "1"}, clear=True)
    def test_network_disabled_all_sources_skipped(self):
        result = run_corroboration(
            name="Test Entity LLC",
            uei="ABC123456789",
        )
        statuses = result["composite_score"]["all_source_statuses"]
        incomplete = result["composite_score"]["incomplete_sources"]

        # At least the network-backed sources should be skipped
        for src in ("usaspending", "courtlistener", "gao", "doj", "oig"):
            assert statuses.get(src) == "skipped_network_disabled", (
                f"Expected skipped_network_disabled for {src}, got {statuses.get(src)!r}"
            )
            assert src in incomplete, f"{src} should be in incomplete_sources"

    @patch.dict("os.environ", {"CORROBORATION_NETWORK_DISABLED": "1"}, clear=True)
    def test_network_disabled_grade_is_zero(self):
        result = run_corroboration(name="Test Entity LLC")
        assert result["composite_score"]["composite_grade"] == 0

    @patch.dict("os.environ", {"CORROBORATION_NETWORK_DISABLED": "1"}, clear=True)
    def test_network_disabled_workflow_does_not_crash(self):
        result = run_corroboration(name="Test Entity LLC", uei="ABC123456789")
        assert "composite_score" in result
        assert "run_metadata" in result


class TestDossierProvenanceFields:
    """Dossier must display source_status and match_confidence in the evidence table
    and source-by-source section."""

    def _result_with_evidence(self) -> dict:
        return {
            "run_metadata": {
                "entity_name": "Provenance Test Corp",
                "uei": "PROV1234567A",
                "cage": "9Z9Z9",
                "naics": "541512",
                "award_start": "2022-01-01",
                "award_end": "2024-12-31",
                "run_timestamp": "2026-05-17T00:00:00+00:00",
                "sources_requested": ["doj"],
                "pipeline_flags": [],
                "tool_version": "1.0.0",
                "disclaimer": "public-source risk indicators only",
            },
            "composite_score": {
                "composite_grade": 3,
                "grade_basis": ["doj: procurement enforcement"],
                "evidence_count": 1,
                "evidence_items": [
                    {
                        "source": "doj",
                        "grade": 3,
                        "match_type": "exact_legal_name",
                        "match_confidence": "medium",
                        "source_status": STATUS_FOUND,
                        "finding": (
                            "Publicly recorded enforcement action: DOJ press release "
                            "references 'Provenance Test Corp'."
                        ),
                        "source_url": "https://www.justice.gov/opa/pr/2023/test",
                        "source_retrieved_at": "2026-05-17T00:00:00Z",
                        "downgrade_reason": None,
                        "public_explanation": None,
                        "finding_type": "doj_enforcement_procurement",
                        "endpoint_or_method": "GET https://www.justice.gov/api/search",
                        "raw_excerpt": "title='DOJ Press Release' date='2023-01-15'",
                    }
                ],
                "incomplete_sources": [],
                "skipped_sources": [],
                "all_source_statuses": {"doj": STATUS_FOUND},
                "summary": "Strong public-source risk indicator.",
            },
            "source_results": [],
        }

    def test_dossier_evidence_table_has_match_confidence_column(self):
        dossier = render_markdown_dossier(self._result_with_evidence())
        assert "Confidence" in dossier or "confidence" in dossier.lower(), (
            "Evidence table should include a confidence column"
        )

    def test_dossier_evidence_table_shows_confidence_value(self):
        dossier = render_markdown_dossier(self._result_with_evidence())
        assert "medium" in dossier, (
            "Evidence table should show 'medium' confidence for the test item"
        )

    def test_dossier_evidence_table_has_source_status_column(self):
        dossier = render_markdown_dossier(self._result_with_evidence())
        assert "Source Status" in dossier or "source_status" in dossier.lower(), (
            "Evidence table should include a Source Status column"
        )

    def test_dossier_source_by_source_shows_source_status(self):
        dossier = render_markdown_dossier(self._result_with_evidence())
        assert "source_status" in dossier.lower() or STATUS_FOUND in dossier, (
            "Source-by-source section should display the source_status of each evidence item"
        )

    def test_dossier_source_by_source_shows_finding_type(self):
        dossier = render_markdown_dossier(self._result_with_evidence())
        assert "doj_enforcement_procurement" in dossier, (
            "Source-by-source section should show finding_type"
        )
