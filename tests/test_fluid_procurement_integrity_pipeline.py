from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.reviewer.case_packet_writer import write_case_packet, write_final_outputs
from src.reviewer.benign_audit import false_negative_watchlist_rows
from src.reviewer.confirmation_classifier import (
    DISCLAIMER,
    classify_candidate,
    markdown_contains_forbidden_conclusion_language,
)
from src.reviewer.live_source_search import collect_candidate_evidence
from workflows.check_live_source_health import run_healthcheck


def candidate(**overrides: object) -> dict:
    row = {
        "candidate_id": "c1",
        "candidate_type": "relationship",
        "prime_name": "Prime LLC",
        "subawardee_name": "Sub LLC",
        "prime_uei": "PRIMEUEI",
        "subawardee_uei": "SUBUEI",
        "matched_prime_piid": "70TEST25C0001",
        "matched_prime_award_unique_key": "CONT_AWD_70TEST25C0001_7000_-NONE-_-NONE-",
        "amount_at_issue": "30000000",
        "amount_at_issue_source": "subaward_amount",
        "amount_at_issue_award_key": "CONT_AWD_70TEST25C0001_7000_-NONE-_-NONE-",
        "amount_at_issue_piid": "70TEST25C0001",
        "subaward_amount": "30000000",
        "amount_reconciliation_status": "ok",
        "amount_reconciliation_warning": "",
    }
    row.update(overrides)
    return row


def auto(label: str = "public_record_contradiction_review_needed", **overrides: object) -> dict:
    row = {
        "candidate_id": "c1",
        "automated_review_label": label,
        "strongest_public_contradiction": "",
        "strongest_public_gap": "",
        "recommended_next_step": "review",
    }
    row.update(overrides)
    return row


def coverage(**overrides: object) -> dict:
    row = {
        "candidate_id": "c1",
        "google_cse_attempted": True,
        "google_cse_success": True,
        "serpapi_attempted": True,
        "serpapi_success": True,
        "sam_api_attempted": True,
        "sam_api_success": True,
        "usaspending_attempted": True,
        "usaspending_success": True,
        "negative_searches_attempted": True,
        "negative_searches_success": True,
        "amount_reconciliation_attempted": True,
        "amount_reconciliation_success": True,
        "live_web_provider_success": True,
        "primary_live_web_provider": "serpapi",
        "google_cse_provider_status": "available",
        "google_cse_error_category": "",
        "google_cse_required_for_strict_mode": False,
        "serpapi_provider_status": "available",
        "serpapi_error_category": "",
        "serpapi_required_for_strict_mode": True,
        "sam_api_provider_status": "available",
        "sam_api_error_category": "",
        "usaspending_provider_status": "available",
        "usaspending_error_category": "",
        "required_source_coverage_complete": True,
    }
    row.update(overrides)
    return row


def evidence(
    source_name: str,
    family: str,
    evidence_type: str,
    *,
    contradiction: bool = False,
    gap: bool = False,
    benign: bool = False,
    title: str = "public record",
) -> dict:
    return {
        "candidate_id": "c1",
        "source_name": source_name,
        "source_family": family,
        "provider": "google_cse",
        "query": "query",
        "url": f"https://example.com/{source_name}",
        "title": title,
        "snippet": title,
        "retrieved_at": "2026-05-21T00:00:00Z",
        "entity_searched": "Sub LLC",
        "uei_searched": "SUBUEI",
        "piid_searched": "70TEST25C0001",
        "evidence_type": evidence_type,
        "supports_benign_explanation": benign,
        "supports_contradiction": contradiction,
        "supports_gap": gap,
        "confidence": "high",
        "limitation": "public source lead",
        "status": "checked",
        "matched": True,
    }


def negative_rows(count: int = 3) -> list[dict]:
    return [
        {
            "candidate_id": "c1",
            "query": f"negative {idx}",
            "provider": "google_cse",
            "source_domain": "gao.gov",
            "timestamp": "2026-05-21T00:00:00Z",
            "run_id": "run",
            "entity_searched": "Sub LLC",
            "uei_searched": "SUBUEI",
            "piid_searched": "70TEST25C0001",
            "what_was_not_found": "no record found",
            "why_it_matters": "coverage only",
            "limitation": "not proof of absence",
        }
        for idx in range(count)
    ]


def promotion_evidence() -> list[dict]:
    return [
        evidence("GAO", "core_federal_spending_procurement", "public_record_contradiction", contradiction=True, title="direct government-record contradiction"),
        evidence("SAM.gov", "core_federal_spending_procurement", "confirmed_sam_entity", title="entity registration"),
        evidence("DHS", "dhs_component", "confirmed_j_and_a_or_notice", title="J&A notice"),
        evidence("CourtListener", "legal_public_proceedings", "confirmed_legal_record", title="public proceeding"),
    ]


class FluidProcurementIntegrityPipelineTests(unittest.TestCase):
    def test_google_cse_vendor_restriction_with_serpapi_and_sam_success_completes_coverage(self) -> None:
        result = classify_candidate(
            candidate(),
            auto(),
            promotion_evidence(),
            coverage(
                google_cse_success=False,
                google_cse_provider_status="unavailable_vendor_restriction",
                google_cse_error_category="api_not_available_to_project",
                required_source_coverage_complete=False,
            ),
            negative_rows(),
        )
        self.assertNotEqual(result.confirmation_status, "source_incomplete_hold")

    def test_google_cse_vendor_restriction_with_serpapi_failure_routes_to_hold(self) -> None:
        partial_coverage = coverage(
            google_cse_success=False,
            google_cse_provider_status="unavailable_vendor_restriction",
            google_cse_error_category="api_not_available_to_project",
            serpapi_attempted=True,
            serpapi_success=False,
            live_web_provider_success=False,
            required_source_coverage_complete=False,
        )
        held = classify_candidate(candidate(), auto(), promotion_evidence(), partial_coverage, negative_rows())
        self.assertEqual(held.confirmation_status, "source_incomplete_hold")

    def test_sam_unavailable_routes_to_source_incomplete_hold(self) -> None:
        result = classify_candidate(candidate(), auto(), promotion_evidence(), coverage(sam_api_success=False, required_source_coverage_complete=False), negative_rows())
        self.assertEqual(result.confirmation_status, "source_incomplete_hold")

    def test_serpapi_zero_results_is_provider_success_and_negative_for_checked_query_only(self) -> None:
        with patch.dict(
            "os.environ",
            {
                "GOOGLE_CSE_API_KEY": "set",
                "GOOGLE_CSE_ID": "set",
                "SERPAPI_API_KEY": "set",
                "SAM_API_KEY": "set",
            },
            clear=False,
        ), patch(
            "src.reviewer.live_source_search._collect_direct_source_records",
            return_value=_direct_records("checked"),
        ):
            evidence_rows, neg_rows, cov = collect_candidate_evidence(
                candidate(),
                live=True,
                google_search=lambda _q: [_google_vendor_restriction_record()],
                serpapi_search=lambda _q: [_checked_no_result_record()],
                run_id="run",
            )
        self.assertTrue(cov["serpapi_success"])
        self.assertTrue(cov["required_source_coverage_complete"])
        self.assertEqual(len(neg_rows), 1)
        self.assertEqual(neg_rows[0]["provider"], "serpapi")
        self.assertEqual(len([r for r in evidence_rows if r["provider"] == "serpapi" and r["evidence_type"] == "negative_search"]), 1)

    def test_sam_200_is_provider_success(self) -> None:
        result = classify_candidate(candidate(), auto(), promotion_evidence(), coverage(sam_api_success=True, sam_api_provider_status="available"), negative_rows())
        self.assertNotEqual(result.confirmation_status, "source_incomplete_hold")

    def test_sam_no_data_is_provider_available_not_fatal(self) -> None:
        result = classify_candidate(candidate(), auto(), promotion_evidence(), coverage(sam_api_success=True, sam_api_provider_status="available", sam_api_error_category="no_data"), negative_rows())
        self.assertNotEqual(result.confirmation_status, "source_incomplete_hold")

    def test_google_cse_provider_failure_is_not_candidate_negative_evidence(self) -> None:
        with patch.dict(
            "os.environ",
            {
                "GOOGLE_CSE_API_KEY": "set",
                "GOOGLE_CSE_ID": "set",
                "SERPAPI_API_KEY": "set",
                "SAM_API_KEY": "set",
            },
            clear=False,
        ), patch(
            "src.reviewer.live_source_search._collect_direct_source_records",
            return_value=_direct_records("checked"),
        ):
            evidence_rows, neg_rows, cov = collect_candidate_evidence(
                candidate(),
                live=True,
                google_search=lambda _q: [_google_vendor_restriction_record()],
                serpapi_search=lambda _q: [_checked_no_result_record()],
                run_id="run",
            )
        self.assertEqual(cov["google_cse_provider_status"], "unavailable_vendor_restriction")
        self.assertFalse(any(r["provider"] == "google_cse" and r["evidence_type"] == "negative_search" for r in evidence_rows))
        self.assertFalse(any(r["provider"] == "google_cse" for r in neg_rows))
        self.assertTrue(any(r["provider"] == "google_cse" and r["evidence_type"] == "source_unavailable" for r in evidence_rows))

    def test_entity_aggregate_relationship_amount_routes_to_data_quality(self) -> None:
        result = classify_candidate(
            candidate(amount_at_issue_source="entity_aggregate"),
            auto(),
            promotion_evidence(),
            coverage(),
            negative_rows(),
        )
        self.assertEqual(result.confirmation_status, "confirmed_data_quality_issue")

    def test_clean_amount_and_complete_source_coverage_can_proceed(self) -> None:
        result = classify_candidate(candidate(), auto(), promotion_evidence(), coverage(), negative_rows())
        self.assertNotEqual(result.confirmation_status, "source_incomplete_hold")
        self.assertNotEqual(result.confirmation_status, "confirmed_data_quality_issue")

    def test_negative_searches_alone_cannot_promote(self) -> None:
        neg_evidence = [
            evidence("Negative search log", "negative_search_coverage", "negative_search", gap=True, title="not found")
            for _ in range(3)
        ]
        result = classify_candidate(candidate(), auto(), neg_evidence, coverage(), negative_rows())
        self.assertNotIn(result.confirmation_status, {"ardent_grade_case_candidate", "reporter_grade_case_candidate"})

    def test_missing_linkedin_or_website_alone_cannot_promote(self) -> None:
        weak = [
            evidence("LinkedIn", "entity_operational_footprint", "public_record_gap", gap=True, title="no LinkedIn/company footprint found"),
            evidence("Web search", "general_web", "public_record_gap", gap=True, title="no company website found"),
        ]
        result = classify_candidate(candidate(), auto("public_record_gap_agency_file_needed"), weak, coverage(), negative_rows())
        self.assertNotIn(result.confirmation_status, {"ardent_grade_case_candidate", "reporter_grade_case_candidate"})

    def test_large_established_contractor_relationship_needs_independent_contradiction(self) -> None:
        ev = [
            evidence("USASpending", "core_federal_spending_procurement", "confirmed_award_record", title="award relationship"),
            evidence("SAM.gov", "core_federal_spending_procurement", "confirmed_sam_entity", title="entity active"),
            evidence("HigherGov", "govcon_market_intelligence", "confirmed_prior_work", title="prior work"),
        ]
        result = classify_candidate(
            candidate(large_established_contractor_relationship="true", amount_at_issue="5000000"),
            auto("public_record_gap_agency_file_needed"),
            ev,
            coverage(),
            negative_rows(),
        )
        self.assertNotIn(result.confirmation_status, {"ardent_grade_case_candidate", "reporter_grade_case_candidate"})

    def test_supported_benign_explanation_blocks_promotion(self) -> None:
        ev = promotion_evidence() + [
            evidence("USASpending", "core_federal_spending_procurement", "confirmed_subaward_record", benign=True, title="normal subcontract/vendor relationship"),
            evidence("Vendor capability", "general_web", "confirmed_capability_record", benign=True, title="subawardee capability matches contract scope"),
        ]
        result = classify_candidate(candidate(), auto(), ev, coverage(), negative_rows())
        self.assertEqual(result.confirmation_status, "confirmed_benign_explanation")

    def test_no_bad_evidence_plus_generic_website_is_not_benign(self) -> None:
        ev = [
            evidence("Company website", "general_web", "confirmed_company_website", benign=True, title="Sub LLC website exists"),
        ]
        result = classify_candidate(candidate(amount_at_issue="5000000"), auto("unresolved_public_evidence_deeper_review_needed"), ev, coverage(), negative_rows())
        self.assertNotEqual(result.confirmation_status, "confirmed_benign_explanation")
        self.assertEqual(result.confirmation_status, "insufficient_public_evidence")

    def test_large_established_contractor_alone_is_not_benign(self) -> None:
        ev = [
            evidence("SAM.gov", "core_federal_spending_procurement", "confirmed_sam_entity", benign=True, title="large established contractor active registration"),
            evidence("Company website", "general_web", "confirmed_company_website", benign=True, title="large established contractor website"),
        ]
        result = classify_candidate(
            candidate(large_established_contractor_relationship="true", amount_at_issue="5000000"),
            auto("unresolved_public_evidence_deeper_review_needed"),
            ev,
            coverage(),
            negative_rows(),
        )
        self.assertNotEqual(result.confirmation_status, "confirmed_benign_explanation")

    def test_affirmative_relationship_specific_public_record_can_support_benign(self) -> None:
        ev = [
            evidence("USASpending", "core_federal_spending_procurement", "confirmed_subaward_record", benign=True, title="public subaward record links Prime LLC to Sub LLC"),
        ]
        result = classify_candidate(candidate(amount_at_issue="5000000"), auto("unresolved_public_evidence_deeper_review_needed"), ev, coverage(), negative_rows())
        self.assertEqual(result.confirmation_status, "confirmed_benign_explanation")

    def test_high_dollar_generic_support_routes_to_non_benign_review(self) -> None:
        ev = [
            evidence("Company website", "general_web", "confirmed_company_website", benign=True, title="Sub LLC website describes general services"),
            evidence("SAM.gov", "core_federal_spending_procurement", "confirmed_sam_entity", benign=True, title="Sub LLC active registration"),
        ]
        result = classify_candidate(candidate(amount_at_issue="30000000"), auto("public_record_gap_agency_file_needed"), ev, coverage(), negative_rows())
        self.assertIn(result.confirmation_status, {"agency_file_needed_not_publicly_confirmable", "insufficient_public_evidence", "confirmed_public_record_gap"})
        self.assertNotEqual(result.confirmation_status, "confirmed_benign_explanation")

    def test_positive_score_benign_queue_watchlisted_unless_strong_support(self) -> None:
        rows = [
            {
                "candidate_id": "c1",
                "current_final_queue": "confirmed_benign_explanation",
                "benign_support_quality": "moderate_affirmative_public_support",
                "amount_at_issue": 17000000,
                "current_score": 8,
                "affirmative_benign_evidence_count": 1,
                "generic_evidence_count": 0,
                "negative_search_count": 0,
            },
            {
                "candidate_id": "c2",
                "current_final_queue": "confirmed_benign_explanation",
                "benign_support_quality": "strong_affirmative_public_support",
                "amount_at_issue": 17000000,
                "current_score": 8,
                "affirmative_benign_evidence_count": 2,
                "generic_evidence_count": 0,
                "negative_search_count": 0,
            },
        ]
        watchlist = false_negative_watchlist_rows(rows)
        self.assertEqual([row["candidate_id"] for row in watchlist], ["c1"])

    def test_direct_government_record_contradiction_can_promote(self) -> None:
        result = classify_candidate(candidate(), auto(), promotion_evidence(), coverage(), negative_rows())
        self.assertEqual(result.confirmation_status, "ardent_grade_case_candidate")
        self.assertGreaterEqual(result.final_fluid_score, 80)

    def test_case_packet_includes_required_sections(self) -> None:
        result = classify_candidate(candidate(), auto(), promotion_evidence(), coverage(), negative_rows())
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "packet.md"
            write_case_packet(path, result, candidate(), auto(), promotion_evidence(), negative_rows())
            text = path.read_text(encoding="utf-8")
        for section in [
            "Confirmed via Public Records",
            "Hypotheses Requiring Verification",
            "Not Found Despite Searching",
            "Benign Explanations Tested",
            "Agency-File Questions",
        ]:
            self.assertIn(section, text)
        self.assertIn(DISCLAIMER, text)

    def test_no_final_markdown_contains_forbidden_conclusion_language(self) -> None:
        result = classify_candidate(candidate(), auto(), promotion_evidence(), coverage(), negative_rows())
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            write_final_outputs(
                output_dir=out,
                candidates=[candidate()],
                auto_rows=[auto()],
                evidence_rows=promotion_evidence(),
                negative_rows=negative_rows(),
                coverage_rows=[coverage()],
                classifications=[result],
                run_id="run",
            )
            md_files = list((out / "fluid_review").glob("**/*.md"))
            self.assertTrue(md_files)
            for path in md_files:
                text = path.read_text(encoding="utf-8")
                self.assertEqual(markdown_contains_forbidden_conclusion_language(text), [], path.name)

    def test_final_summary_notes_google_vendor_restriction_when_serpapi_primary(self) -> None:
        result = classify_candidate(candidate(), auto(), promotion_evidence(), coverage(google_cse_success=False, required_source_coverage_complete=False), negative_rows())
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            cov = coverage(
                google_cse_success=False,
                google_cse_provider_status="unavailable_vendor_restriction",
                google_cse_error_category="api_not_available_to_project",
                serpapi_success=True,
            )
            paths = write_final_outputs(
                output_dir=out,
                candidates=[candidate()],
                auto_rows=[auto()],
                evidence_rows=promotion_evidence(),
                negative_rows=negative_rows(),
                coverage_rows=[cov],
                classifications=[result],
                run_id="run",
            )
            text = paths["final_summary_md"].read_text(encoding="utf-8")
        self.assertIn("Google CSE unavailable due to Custom Search JSON API project access restriction; SerpAPI used as primary live web-search provider.", text)
        self.assertIn(DISCLAIMER, text)
        self.assertEqual(markdown_contains_forbidden_conclusion_language(text), [])

    def test_healthcheck_google_vendor_restriction_is_warning_when_serpapi_and_sam_healthy(self) -> None:
        with patch.dict(
            "os.environ",
            {
                "GOOGLE_CSE_API_KEY": "set",
                "GOOGLE_CSE_ID": "set",
                "SERPAPI_API_KEY": "set",
                "SAM_API_KEY": "set",
            },
            clear=False,
        ):
            result = run_healthcheck(
                google_search=lambda _q: [_google_vendor_restriction_record()],
                serpapi_search=lambda _q: [{"status": "checked", "matched": False, "notes": "No results."}],
                sam_lookup=lambda _entity, _uei: [{"status": "checked", "matched": False, "notes": "No data."}],
            )
        self.assertTrue(result["strict_source_health_complete"])
        self.assertEqual(result["providers"]["google_cse"]["provider_status"], "unavailable_vendor_restriction")
        self.assertEqual(result["providers"]["google_cse"]["error_category"], "api_not_available_to_project")
        self.assertIn("SerpAPI used as primary live web-search provider", result["warnings"][0])

    def test_healthcheck_sam_no_data_counts_as_available(self) -> None:
        with patch.dict(
            "os.environ",
            {
                "GOOGLE_CSE_API_KEY": "set",
                "GOOGLE_CSE_ID": "set",
                "SERPAPI_API_KEY": "set",
                "SAM_API_KEY": "set",
            },
            clear=False,
        ):
            result = run_healthcheck(
                google_search=lambda _q: [_google_vendor_restriction_record()],
                serpapi_search=lambda _q: [{"status": "checked", "matched": False, "notes": "No results."}],
                sam_lookup=lambda _entity, _uei: [{"status": "no_data", "matched": False, "notes": "SAM no data."}],
            )
        self.assertTrue(result["providers"]["sam_api"]["success"])
        self.assertTrue(result["strict_source_health_complete"])


def _direct_records(sam_status: str) -> list[dict]:
    return [
        {
            "candidate_id": "c1",
            "source_name": "USASpending",
            "source_family": "core_federal_spending_procurement",
            "provider": "local_csv",
            "query": "70TEST25C0001",
            "url": "local_csv",
            "title": "local record",
            "snippet": "local record",
            "retrieved_at": "2026-05-21T00:00:00Z",
            "evidence_type": "confirmed_subaward_record",
            "supports_benign_explanation": False,
            "supports_contradiction": False,
            "supports_gap": False,
            "confidence": "medium",
            "limitation": "local",
            "status": "checked",
            "matched": True,
        },
        {
            "candidate_id": "c1",
            "source_name": "SAM.gov",
            "source_family": "core_federal_spending_procurement",
            "provider": "sam_api",
            "query": "SUBUEI",
            "url": "https://sam.gov",
            "title": "sam",
            "snippet": "sam",
            "retrieved_at": "2026-05-21T00:00:00Z",
            "evidence_type": "confirmed_sam_entity" if sam_status == "checked" else "public_record_gap",
            "supports_benign_explanation": sam_status == "checked",
            "supports_contradiction": False,
            "supports_gap": sam_status == "no_data",
            "confidence": "high" if sam_status == "checked" else "none",
            "limitation": "sam",
            "status": sam_status,
            "matched": sam_status == "checked",
        },
    ]


def _google_vendor_restriction_record() -> dict:
    return {
        "status": "http_error_403",
        "matched": False,
        "title": "",
        "snippet": "",
        "notes": "PERMISSION_DENIED: This project does not have the access to Custom Search JSON API.",
        "url": "",
    }


def _checked_no_result_record() -> dict:
    return {
        "status": "checked",
        "matched": False,
        "title": "",
        "snippet": "",
        "notes": "No results returned.",
        "url": "",
    }


def _ardent_candidate(**overrides: object) -> dict:
    row = candidate(
        candidate_id="ardent-AAA111BBB222",
        candidate_type="prime_award_profile",
        source_pipeline="ardent_profile",
        prime_name="Shell Group LLC",
        prime_uei="SHELLUEISYNTH",
        subawardee_name="",
        subawardee_uei="",
        amount_at_issue="32400000",
        amount_at_issue_source="prime_award_value",
        amount_at_issue_award_key="CONT_AWD_70CDCR26C00000003_7000_-NONE-_-NONE-",
        amount_at_issue_piid="70CDCR26C00000003",
        matched_prime_piid="70CDCR26C00000003",
        matched_prime_award_unique_key="CONT_AWD_70CDCR26C00000003_7000_-NONE-_-NONE-",
        amount_reconciliation_status="ok",
        amount_reconciliation_warning="",
        awarding_sub_agency="U.S. Immigration and Customs Enforcement",
        dhs_component="U.S. Immigration and Customs Enforcement",
        ardent_profile_score="78",
        ardent_profile_lit_signals="A1_no_prior_prime_history; B1_sole_source_or_urgency_authority",
    )
    row.update(overrides)
    return row


class ArdentProfileIntegrationTests(unittest.TestCase):
    def test_prime_award_profile_passes_amount_provenance(self) -> None:
        result = classify_candidate(
            _ardent_candidate(),
            auto(),
            promotion_evidence(),
            coverage(),
            negative_rows(),
        )
        self.assertTrue(result.amount_provenance_clean)
        self.assertNotEqual(result.confirmation_status, "confirmed_data_quality_issue")

    def test_relationship_amount_source_guard_still_fails_for_relationships(self) -> None:
        # Sanity: do NOT relax the relationship-only guard.
        result = classify_candidate(
            candidate(amount_at_issue_source="prime_award_value"),
            auto(),
            promotion_evidence(),
            coverage(),
            negative_rows(),
        )
        self.assertFalse(result.amount_provenance_clean)
        self.assertEqual(result.confirmation_status, "confirmed_data_quality_issue")

    def test_ardent_case_packet_renders_prime_award_line_and_no_forbidden_language(self) -> None:
        result = classify_candidate(
            _ardent_candidate(),
            auto(),
            promotion_evidence(),
            coverage(),
            negative_rows(),
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "packet.md"
            write_case_packet(path, result, _ardent_candidate(), auto(), promotion_evidence(), negative_rows())
            text = path.read_text(encoding="utf-8")
        self.assertIn("Prime award:", text)
        self.assertNotIn("subawardee:", text.lower().split("## 2")[0])
        self.assertIn(DISCLAIMER, text)
        self.assertEqual(markdown_contains_forbidden_conclusion_language(text), [])

    def test_ardent_final_outputs_preserve_source_pipeline_and_safety(self) -> None:
        result = classify_candidate(
            _ardent_candidate(),
            auto(),
            promotion_evidence(),
            coverage(),
            negative_rows(),
        )
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            paths = write_final_outputs(
                output_dir=out,
                candidates=[_ardent_candidate()],
                auto_rows=[auto()],
                evidence_rows=promotion_evidence(),
                negative_rows=negative_rows(),
                coverage_rows=[coverage()],
                classifications=[result],
                run_id="run",
            )
            final_csv = paths["final_candidates_csv"].read_text(encoding="utf-8")
            self.assertIn("source_pipeline", final_csv)
            self.assertIn("ardent_profile", final_csv)
            md_files = list((out / "fluid_review").glob("**/*.md"))
            self.assertTrue(md_files)
            for path in md_files:
                text = path.read_text(encoding="utf-8")
                self.assertEqual(markdown_contains_forbidden_conclusion_language(text), [], path.name)

    def test_ardent_loader_maps_columns_and_filters_dhs(self) -> None:
        import pandas as pd
        from src.reviewer.fluid_pipeline import load_ardent_candidates

        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "ardent.csv"
            df = pd.DataFrame([
                {
                    "contract_award_unique_key": "CONT_AWD_70TEST25C0001_7000_-NONE-_-NONE-",
                    "recipient_name_first_non_empty": "DHS Vendor",
                    "recipient_uei_first_non_empty": "DHSUEI11",
                    "awarding_agency_name_first_non_empty": "Department of Homeland Security",
                    "awarding_sub_agency_name_first_non_empty": "U.S. Customs and Border Protection",
                    "award_id_piid": "70TEST25C0001",
                    "best_available_value": "5000000",
                    "naics_code_first_non_empty": "541512",
                    "ardent_profile_score": "55",
                    "A1_no_prior_prime_history": True,
                    "A2_no_prior_subaward_history_needs_live_check": True,
                    "dhs_contract": "True",
                },
                {
                    "contract_award_unique_key": "CONT_AWD_OTHER_8000_-NONE-_-NONE-",
                    "recipient_name_first_non_empty": "Non-DHS Vendor",
                    "recipient_uei_first_non_empty": "OTHERUEI",
                    "awarding_agency_name_first_non_empty": "Department of State",
                    "awarding_sub_agency_name_first_non_empty": "Bureau of Random",
                    "award_id_piid": "STATE25C0002",
                    "best_available_value": "1000000",
                    "ardent_profile_score": "40",
                    "dhs_contract": "False",
                },
            ])
            df.to_csv(csv_path, index=False)
            loaded = load_ardent_candidates(csv_path)
        self.assertEqual(len(loaded), 1)
        self.assertEqual(loaded.iloc[0]["prime_name"], "DHS Vendor")
        self.assertEqual(loaded.iloc[0]["candidate_type"], "prime_award_profile")
        self.assertEqual(loaded.iloc[0]["source_pipeline"], "ardent_profile")
        self.assertEqual(loaded.iloc[0]["amount_at_issue_source"], "prime_award_value")
        self.assertEqual(loaded.iloc[0]["candidate_id"], "ardent-70TEST25C000")
        self.assertTrue(bool(loaded.iloc[0]["A1_no_prior_prime_history"]))


if __name__ == "__main__":
    unittest.main()
