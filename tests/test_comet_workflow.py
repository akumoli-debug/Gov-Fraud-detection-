"""Tests for the Comet-assisted public-evidence workflow.

Covers:
  - missing SERPAPI/GOOGLE keys does not fail (web_search returns Comet-mode record)
  - Comet prompt + evidence template are generated
  - valid Comet JSON evidence ingests
  - uncited Comet claim has low impact (capped at ±5)
  - cited official contradiction can raise concern
  - cited benign evidence can lower concern
  - not_checked negative searches do not increase concern
  - high concern requires cited evidence
  - final report preserves source URLs
"""

from __future__ import annotations

import json
import os
import csv
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.clients import web_search  # noqa: E402
from src.reviewer.comet_evidence import (  # noqa: E402
    coverage_grade_from_comet,
    ingest,
    load_evidence_file,
    score_record,
    validate_record,
)
from workflows.run_survivor_conviction_review import (  # noqa: E402
    resolve_recommended_next_step,
)


def _scrub_search_env() -> dict[str, str]:
    """Return an env dict with the optional web-search keys removed."""
    env = os.environ.copy()
    for k in ("SERPAPI_API_KEY", "GOOGLE_CSE_API_KEY", "GOOGLE_CSE_ID"):
        env.pop(k, None)
    return env


class TestOptionalSearchKeys(unittest.TestCase):
    def test_missing_keys_returns_comet_mode_record(self):
        old = {}
        for k in ("SERPAPI_API_KEY", "GOOGLE_CSE_API_KEY", "GOOGLE_CSE_ID"):
            old[k] = os.environ.pop(k, None)
        try:
            records = web_search.search("alpha marine services llc capability statement")
        finally:
            for k, v in old.items():
                if v is not None:
                    os.environ[k] = v
        self.assertEqual(len(records), 1)
        rec = records[0]
        # No scary error and not flagged as negative evidence.
        self.assertEqual(rec.get("status"), "skipped_no_key")
        self.assertEqual(rec.get("provider_status"), "disabled_manual_comet_mode")
        self.assertFalse(rec.get("matched", True))
        self.assertNotIn("error", str(rec.get("notes", "")).lower())


class TestCometValidation(unittest.TestCase):
    def test_validate_record_normalizes(self):
        raw = {
            "candidate_id": "x-1",
            "prime_name": "X CORP",
            "piid": "PIID-1",
            "evidence_items": [
                {
                    "claim_type": "award_linkage",
                    "source_title": "USASpending Award",
                    "source_url": "https://usaspending.gov/award/PIID-1",
                    "source_quality": "official",
                    "finding": "Award present.",
                    "supports_benign_explanation": True,
                    "raises_public_concern": False,
                    "is_public_contradiction": False,
                    "confidence": "high",
                }
            ],
            "negative_searches_completed": [
                {"query": "X CORP site:oversight.gov", "result": "no_relevant_hits", "notes": ""}
            ],
            "bottom_line": "Looks clean.",
            "recommended_tier": "low_public_concern",
        }
        norm, warnings = validate_record(raw)
        self.assertEqual(warnings, [])
        self.assertEqual(norm["candidate_id"], "x-1")
        self.assertEqual(norm["evidence_items"][0]["source_quality"], "official")

    def test_missing_url_makes_item_uncited(self):
        raw = {
            "candidate_id": "x-2",
            "evidence_items": [
                {"claim_type": "capability_fit", "source_url": "", "source_quality": "official"}
            ],
        }
        norm, _ = validate_record(raw)
        self.assertEqual(norm["evidence_items"][0]["source_quality"], "uncited")


class TestCometScoring(unittest.TestCase):
    def test_uncited_claim_is_capped(self):
        rec = {
            "candidate_id": "u-1",
            "prime_name": "U",
            "piid": "P",
            "evidence_items": [
                {
                    "claim_type": "public_contradiction",
                    "source_url": "",
                    "source_quality": "uncited",
                    "finding": "uncited big claim",
                    "supports_benign_explanation": False,
                    "raises_public_concern": True,
                    "is_public_contradiction": True,
                    "confidence": "low",
                }
            ],
            "negative_searches_completed": [],
        }
        out = score_record(rec)
        self.assertLessEqual(out["score_from_comet_evidence"], 5)
        self.assertEqual(out["conviction_tier_from_comet_evidence"], "low_public_concern")
        # Uncited evidence must not flag as contradiction-cited.
        self.assertFalse(out["cited_contradiction"])

    def test_cited_official_contradiction_raises_concern(self):
        rec = {
            "candidate_id": "c-1",
            "prime_name": "C",
            "piid": "P",
            "evidence_items": [
                {
                    "claim_type": "public_contradiction",
                    "source_url": "https://sam.gov/exclusion/123",
                    "source_quality": "official",
                    "finding": "Official SAM record contradicts award entry.",
                    "supports_benign_explanation": False,
                    "raises_public_concern": True,
                    "is_public_contradiction": True,
                    "confidence": "high",
                }
            ],
            "negative_searches_completed": [],
        }
        out = score_record(rec)
        self.assertGreaterEqual(out["score_from_comet_evidence"], 41)
        self.assertIn(
            out["conviction_tier_from_comet_evidence"],
            {"elevated_public_concern", "high_public_record_concern", "public_record_contradiction_review_needed"},
        )
        self.assertTrue(out["cited_contradiction"])

    def test_cited_benign_lowers_concern(self):
        rec = {
            "candidate_id": "b-1",
            "prime_name": "B",
            "piid": "P",
            "evidence_items": [
                {
                    "claim_type": "sam_registration",
                    "source_url": "https://sam.gov/entity/abc",
                    "source_quality": "official",
                    "finding": "Active SAM with relevant NAICS.",
                    "supports_benign_explanation": True,
                    "raises_public_concern": False,
                    "is_public_contradiction": False,
                    "confidence": "high",
                },
                {
                    "claim_type": "capability_fit",
                    "source_url": "https://example.com/capabilities",
                    "source_quality": "company_source",
                    "finding": "Website lists awarded scope as core service.",
                    "supports_benign_explanation": True,
                    "raises_public_concern": False,
                    "is_public_contradiction": False,
                    "confidence": "medium",
                },
            ],
            "negative_searches_completed": [
                {"query": "B site:oversight.gov", "result": "no_relevant_hits", "notes": ""}
            ],
        }
        out = score_record(rec)
        # Strong benign weight + completed negative searches → score floored at 0.
        self.assertEqual(out["score_from_comet_evidence"], 0)
        self.assertEqual(out["conviction_tier_from_comet_evidence"], "low_public_concern")

    def test_not_checked_negative_searches_do_not_increase(self):
        baseline = score_record({
            "candidate_id": "n-1",
            "prime_name": "N", "piid": "P",
            "evidence_items": [],
            "negative_searches_completed": [],
        })["score_from_comet_evidence"]
        with_unchecked = score_record({
            "candidate_id": "n-1",
            "prime_name": "N", "piid": "P",
            "evidence_items": [],
            "negative_searches_completed": [
                {"query": "x", "result": "not_checked", "notes": ""},
                {"query": "y", "result": "not_checked", "notes": ""},
            ],
        })["score_from_comet_evidence"]
        self.assertEqual(baseline, with_unchecked)

    def test_high_concern_requires_cited_evidence(self):
        # Many uncited concern items should not break out of low/moderate.
        items = []
        for _ in range(10):
            items.append({
                "claim_type": "capability_fit",
                "source_url": "",
                "source_quality": "uncited",
                "finding": "uncited concern",
                "raises_public_concern": True,
                "supports_benign_explanation": False,
                "is_public_contradiction": False,
                "confidence": "low",
            })
        # Each item is also de-duplicated by (cid, claim_type, finding[:80]) when uncited.
        rec = {
            "candidate_id": "u-2", "prime_name": "U", "piid": "P",
            "evidence_items": items,
            "negative_searches_completed": [],
        }
        # Dedup first via ingest.
        scored, _ = ingest([rec])
        out = scored[0]
        self.assertNotIn(
            out["conviction_tier_from_comet_evidence"],
            {"high_public_record_concern", "public_record_contradiction_review_needed"},
        )


class TestPromptGeneration(unittest.TestCase):
    def test_export_workflow_runs(self):
        # Use the real final_candidates.csv from the repo if available; otherwise build a temp one.
        with tempfile.TemporaryDirectory() as td:
            outdir = Path(td)
            input_csv = outdir / "final_candidates.csv"
            input_csv.write_text(
                "rank,candidate_id,candidate_type,source_pipeline,prime_name,subawardee_name,matched_prime_piid,"
                "awarding_sub_agency,amount_at_issue,amount_at_issue_source,amount_reconciliation_status,"
                "automated_review_label,confirmation_status,final_queue,final_fluid_score,source_coverage_complete,"
                "amount_provenance_clean,materiality_threshold_met,confirmed_public_records_count,"
                "source_families_count,benign_explanations_tested_count,final_promotion_gate_result,"
                "recommended_conservative_next_step,gate_failures\n"
                "1,test-1,prime_award_profile,ardent_profile,TEST CORP,,PIID-TEST-1,U.S. Coast Guard,1000000,"
                "prime_award_value,ok,unresolved,confirmed_public_record_gap,confirmed_public_record_gap,43.0,True,True,True,4,2,8,not passed,public-record follow-up,fewer than 3 confirmed public-record findings\n"
            )
            env = _scrub_search_env()
            result = subprocess.run(
                [
                    sys.executable,
                    str(PROJECT_ROOT / "workflows" / "export_comet_research_prompts.py"),
                    "--input", str(input_csv),
                    "--output-dir", str(outdir),
                    "--case-packets-dir", str(outdir / "nonexistent_packets"),
                ],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, msg=result.stderr)
            self.assertTrue((outdir / "comet_research_prompts.md").exists())
            self.assertTrue((outdir / "comet_research_tasks.csv").exists())
            self.assertTrue((outdir / "comet_evidence_template.jsonl").exists())
            self.assertTrue((outdir / "comet_evidence_template.csv").exists())
            self.assertTrue((outdir / "comet_task_pack_for_user.md").exists())
            self.assertTrue((outdir / "comet_empty_filled_file.jsonl").exists())
            # Template should be valid JSON, one object per line.
            with (outdir / "comet_evidence_template.jsonl").open() as f:
                lines = [json.loads(l) for l in f if l.strip()]
            self.assertEqual(len(lines), 1)
            self.assertEqual(lines[0]["candidate_id"], "test-1")
            with (outdir / "comet_empty_filled_file.jsonl").open() as f:
                empty_lines = [json.loads(l) for l in f if l.strip()]
            self.assertEqual(len(empty_lines), 1)
            self.assertEqual(empty_lines[0]["evidence_items"], [])
            self.assertEqual(empty_lines[0]["bottom_line"], "not_yet_filled")


class TestCometValidator(unittest.TestCase):
    def test_validator_writes_cleaned_copy(self):
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            evidence_path = td_path / "comet_evidence_filled.jsonl"
            expected_path = td_path / "expected.jsonl"
            output_path = td_path / "validated.jsonl"
            payload = {
                "candidate_id": "validate-1",
                "prime_name": "VALIDATE LLC",
                "piid": "VAL-1",
                "evidence_items": [
                    {
                        "claim_type": "award_linkage",
                        "source_title": "USAspending",
                        "source_url": "https://usaspending.gov/award/VAL-1",
                        "source_quality": "official",
                        "finding": "Award is present.",
                        "supports_benign_explanation": True,
                        "raises_public_concern": False,
                        "is_public_contradiction": False,
                        "confidence": "high",
                    }
                ],
                "negative_searches_completed": [],
                "bottom_line": "Cited evidence returned.",
                "recommended_tier": "low_public_concern",
            }
            evidence_path.write_text(json.dumps(payload) + "\n")
            expected_path.write_text(json.dumps({"candidate_id": "validate-1"}) + "\n")
            result = subprocess.run(
                [
                    sys.executable,
                    str(PROJECT_ROOT / "workflows" / "validate_comet_evidence.py"),
                    "--input", str(evidence_path),
                    "--output", str(output_path),
                    "--expected-template", str(expected_path),
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, msg=result.stderr)
            self.assertTrue(output_path.exists())
            cleaned = [json.loads(line) for line in output_path.read_text().splitlines() if line.strip()]
            self.assertEqual(cleaned[0]["candidate_id"], "validate-1")
            self.assertIn("source_url presence: 1/1", result.stdout)

    def test_validator_reports_json_line_numbers(self):
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            evidence_path = td_path / "bad.jsonl"
            expected_path = td_path / "expected.jsonl"
            output_path = td_path / "validated.jsonl"
            evidence_path.write_text('{"candidate_id": "ok"}\n{"candidate_id":\n')
            expected_path.write_text(json.dumps({"candidate_id": "ok"}) + "\n")
            result = subprocess.run(
                [
                    sys.executable,
                    str(PROJECT_ROOT / "workflows" / "validate_comet_evidence.py"),
                    "--input", str(evidence_path),
                    "--output", str(output_path),
                    "--expected-template", str(expected_path),
                ],
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("line 2: JSON parse error", result.stderr)
            self.assertFalse(output_path.exists())


class TestIngestPreservesUrls(unittest.TestCase):
    def test_final_report_preserves_source_urls(self):
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            evidence_path = td_path / "comet_evidence_filled.jsonl"
            url = "https://sam.gov/entity/ABC123"
            payload = {
                "candidate_id": "preserve-1",
                "prime_name": "PRESERVE LLC",
                "piid": "PRES-1",
                "evidence_items": [
                    {
                        "claim_type": "sam_registration",
                        "source_title": "SAM entity",
                        "source_url": url,
                        "source_quality": "official",
                        "finding": "Active SAM record with NAICS 488330.",
                        "supports_benign_explanation": True,
                        "raises_public_concern": False,
                        "is_public_contradiction": False,
                        "confidence": "high",
                    }
                ],
                "negative_searches_completed": [],
                "bottom_line": "URL preserved.",
                "recommended_tier": "low_public_concern",
            }
            with evidence_path.open("w") as f:
                f.write(json.dumps(payload) + "\n")
            # Minimal final_candidates.csv for the workflow to load (optional).
            fc_path = td_path / "final_candidates.csv"
            fc_path.write_text("candidate_id,prime_name\npreserve-1,PRESERVE LLC\n")
            env = _scrub_search_env()
            result = subprocess.run(
                [
                    sys.executable,
                    str(PROJECT_ROOT / "workflows" / "ingest_comet_evidence.py"),
                    "--input", str(evidence_path),
                    "--final-candidates", str(fc_path),
                    "--prior-scores", str(td_path / "nonexistent_scores.csv"),
                    "--output-dir", str(td_path),
                ],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, msg=result.stderr)
            md = (td_path / "comet_augmented_conviction_review.md").read_text()
            self.assertIn(url, md)
            matrix = (td_path / "comet_source_matrix.csv").read_text()
            self.assertIn(url, matrix)

    def test_dedupe_by_candidate_url_claim(self):
        recs = [
            {
                "candidate_id": "d-1",
                "evidence_items": [
                    {
                        "claim_type": "award_linkage",
                        "source_url": "https://x/1",
                        "source_quality": "official",
                        "finding": "first",
                        "supports_benign_explanation": True,
                        "raises_public_concern": False,
                        "is_public_contradiction": False,
                        "confidence": "high",
                    },
                    {
                        "claim_type": "award_linkage",
                        "source_url": "https://x/1",
                        "source_quality": "official",
                        "finding": "duplicate",
                        "supports_benign_explanation": True,
                        "raises_public_concern": False,
                        "is_public_contradiction": False,
                        "confidence": "high",
                    },
                ],
                "negative_searches_completed": [],
            }
        ]
        scored, _ = ingest(recs)
        self.assertEqual(len(scored[0]["evidence_items"]), 1)


class TestCoverageGrade(unittest.TestCase):
    def test_coverage_d_to_a_with_full_comet(self):
        rec = {
            "candidate_id": "a-1",
            "evidence_items": [
                {"claim_type": "award_linkage", "source_url": "https://usaspending.gov/x",
                 "source_quality": "official", "finding": "x", "supports_benign_explanation": True,
                 "raises_public_concern": False, "is_public_contradiction": False, "confidence": "high"},
                {"claim_type": "sam_registration", "source_url": "https://sam.gov/x",
                 "source_quality": "official", "finding": "x", "supports_benign_explanation": True,
                 "raises_public_concern": False, "is_public_contradiction": False, "confidence": "high"},
                {"claim_type": "capability_fit", "source_url": "https://example.com",
                 "source_quality": "high_quality_secondary", "finding": "x", "supports_benign_explanation": True,
                 "raises_public_concern": False, "is_public_contradiction": False, "confidence": "medium"},
            ],
            "negative_searches_completed": [
                {"query": "q", "result": "no_relevant_hits", "notes": ""},
            ],
        }
        scored = score_record(rec)
        self.assertEqual(coverage_grade_from_comet(scored), "A")


class TestSurvivorRouting(unittest.TestCase):
    def test_resolved_survivor_fixture_stays_benign_downgrade(self):
        path = PROJECT_ROOT / "tests" / "fixtures" / "comet_augmented_survivor_resolved_routes.csv"
        with path.open(encoding="utf-8-sig", newline="") as fh:
            rows = list(csv.DictReader(fh))

        self.assertEqual(len(rows), 5)
        for row in rows:
            with self.subTest(candidate_id=row["candidate_id"]):
                self.assertEqual(int(row["public_evidence_concern_score"]), 0)
                self.assertEqual(row["public_record_conviction_tier"], "low_public_concern")
                self.assertEqual(row["source_coverage_grade"], "A")
                self.assertEqual(row["has_documented_official_concern"], "false")
                self.assertEqual(
                    row["recommended_next_step"],
                    "downgrade_public_records_support_benign_explanation",
                )
                self.assertNotEqual(row["recommended_next_step"], "elevated_public_concern_review")

    def test_low_score_low_tier_cannot_route_elevated(self):
        step = resolve_recommended_next_step(
            score=0,
            tier="low_public_concern",
            default_next_step="elevated_public_concern_review",
            prior_final_queue="agency_file_needed_not_publicly_confirmable",
            has_meaningful_benign=True,
            has_documented_official_concern=False,
        )
        self.assertNotEqual(step, "elevated_public_concern_review")

    def test_score_zero_agency_file_dependency_routes_keep_agency_file(self):
        step = resolve_recommended_next_step(
            score=0,
            tier="low_public_concern",
            default_next_step="elevated_public_concern_review",
            prior_final_queue="agency_file_needed_not_publicly_confirmable",
            has_meaningful_benign=True,
            has_documented_official_concern=False,
        )
        self.assertEqual(step, "keep_agency_file_needed")

    def test_score_zero_public_gap_routes_public_gap_followup(self):
        step = resolve_recommended_next_step(
            score=0,
            tier="low_public_concern",
            default_next_step="elevated_public_concern_review",
            prior_final_queue="confirmed_public_record_gap",
            has_meaningful_benign=True,
            has_documented_official_concern=False,
        )
        self.assertEqual(step, "public_gap_followup_needed")

    def test_elevated_routing_requires_score_tier_or_official_concern(self):
        blocked = resolve_recommended_next_step(
            score=20,
            tier="low_public_concern",
            default_next_step="elevated_public_concern_review",
            prior_final_queue="other",
            has_meaningful_benign=False,
            has_documented_official_concern=False,
        )
        self.assertNotEqual(blocked, "elevated_public_concern_review")

        by_score = resolve_recommended_next_step(
            score=41,
            tier="elevated_public_concern",
            default_next_step="elevated_public_concern_review",
            prior_final_queue="other",
            has_meaningful_benign=False,
            has_documented_official_concern=False,
        )
        self.assertEqual(by_score, "elevated_public_concern_review")

        by_official_concern = resolve_recommended_next_step(
            score=0,
            tier="low_public_concern",
            default_next_step="elevated_public_concern_review",
            prior_final_queue="other",
            has_meaningful_benign=False,
            has_documented_official_concern=True,
        )
        self.assertEqual(by_official_concern, "elevated_public_concern_review")

    def test_score_zero_low_tier_with_benign_and_no_dependency_downgrades(self):
        step = resolve_recommended_next_step(
            score=0,
            tier="low_public_concern",
            default_next_step="elevated_public_concern_review",
            prior_final_queue="other",
            has_meaningful_benign=True,
            has_documented_official_concern=False,
        )
        self.assertEqual(step, "downgrade_public_records_support_benign_explanation")

    def test_current_benign_default_supersedes_stale_agency_file_prior_queue(self):
        step = resolve_recommended_next_step(
            score=0,
            tier="low_public_concern",
            default_next_step="downgrade_public_records_support_benign_explanation",
            prior_final_queue="agency_file_needed_not_publicly_confirmable",
            has_meaningful_benign=True,
            has_documented_official_concern=False,
        )
        self.assertEqual(step, "downgrade_public_records_support_benign_explanation")

    def test_generated_survivor_csv_has_no_zero_low_elevated_route(self):
        path = PROJECT_ROOT / "outputs" / "fluid_review" / "survivor_5_conviction_scores.csv"
        if not path.exists():
            self.skipTest("survivor_5_conviction_scores.csv not generated")

        with path.open(encoding="utf-8-sig") as fh:
            rows = list(csv.DictReader(fh))
        offenders = [
            row
            for row in rows
            if int(float(row.get("public_evidence_concern_score") or 0)) <= 20
            and row.get("public_record_conviction_tier") == "low_public_concern"
            and row.get("recommended_next_step") == "elevated_public_concern_review"
        ]
        self.assertEqual(offenders, [])


if __name__ == "__main__":
    unittest.main()
