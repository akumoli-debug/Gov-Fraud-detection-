from __future__ import annotations

import csv
import http.client
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.clients import address_check, opencorporates, public_operating_reality, sam_entity, usaspending, web_search
from workflows import build_public_corroboration_worklist as worklist_builder
from workflows.run_public_corroboration import (
    classify_candidate_context,
    collect_evidence,
    evidence_corroboration_analysis,
    explanation_tests,
    local_usaspending_relationship_records,
    parse_candidate_identity,
    suggest_tier,
    summarize_confirmations,
    write_memo,
)
from workflows.run_subaward_network_triage import add_relationship_features
from src.triage_features import add_typology_scoring, filter_dhs, official_enforcement_history_found, top_review_candidates


PROHIBITED_MEMO_TERMS = ["fraudulent", "criminal", "guilty", "proved", "proves wrongdoing"]
PROHIBITED_SAFETY_PHRASES = ["fraud confirmed", "confirms fraud", "guilty", "criminal", "corrupt"]


class PublicCorroborationWorkflowTests(unittest.TestCase):
    def write_sample_worklist(self, path: Path) -> None:
        rows = [
            {
                "candidate_id": "sample-001",
                "entity_name": "Example Vendor LLC",
                "entity_uei": "ABC123EXAMPLE",
                "anomaly_score": "95",
                "current_tier": "Tier 3 - contract-data candidate only",
                "flags_fired": "high_pass_through_ratio",
                "awarding_agency_name": "Department of Homeland Security",
                "awarding_sub_agency_name": "Federal Emergency Management Agency",
                "best_award_amount": "1500000",
                "recipient_address_line_1": "100 Main St",
                "recipient_city_name": "Washington",
                "recipient_state_code": "DC",
                "recipient_zip_4_code": "20001",
            },
            {
                "candidate_id": "sample-002",
                "entity_name": "Second Example Inc",
                "entity_uei": "",
                "anomaly_score": "10",
                "current_tier": "Tier 3 - contract-data candidate only",
                "flags_fired": "data_quality_warning",
                "awarding_agency_name": "Department of Homeland Security",
                "awarding_sub_agency_name": "U.S. Customs and Border Protection",
                "best_award_amount": "",
                "recipient_address_line_1": "",
                "recipient_city_name": "",
                "recipient_state_code": "",
                "recipient_zip_4_code": "",
            },
        ]
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)

    def write_candidate_builder_inputs(self, output_dir: Path, count: int = 150) -> None:
        rows = [
            {
                "prime_award_unique_key": f"CONT_AWD_TEST_{idx}",
                "subaward_unique_key": f"SUB_TEST_{idx}",
                "prime_awardee_name": f"Prime Vendor {idx}",
                "subawardee_name": f"Sub Vendor {idx}",
                "subawardee_uei": f"UEI{idx:09d}",
                "high_pass_through_ratio": "true",
                "prime_award_awarding_agency_name": "Department of Homeland Security",
                "prime_award_awarding_sub_agency_name": "Federal Emergency Management Agency",
                "subaward_amount": str(1_000_000 + idx),
            }
            for idx in range(count)
        ]
        pd.DataFrame(rows).to_csv(output_dir / "subaward_candidates_for_public_corroboration.csv", index=False)

    def test_build_worklist_writes_all_candidates_by_default(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            output_dir = Path(tmp)
            self.write_candidate_builder_inputs(output_dir, count=150)

            result = worklist_builder.run(output_dir)

            self.assertEqual(result, 0)
            worklist = pd.read_csv(output_dir / "public_corroboration_worklist.csv")
            master = pd.read_csv(output_dir / "master_candidates.csv")
            self.assertEqual(len(master), 150)
            self.assertEqual(len(worklist), 150)

    def test_build_worklist_max_candidates_caps_output(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            output_dir = Path(tmp)
            self.write_candidate_builder_inputs(output_dir, count=150)

            result = worklist_builder.run(output_dir, max_candidates=100)

            self.assertEqual(result, 0)
            worklist = pd.read_csv(output_dir / "public_corroboration_worklist.csv")
            master = pd.read_csv(output_dir / "master_candidates.csv")
            self.assertEqual(len(master), 150)
            self.assertEqual(len(worklist), 100)

    def test_dhs_only_filter_keeps_dhs_and_removes_non_dhs(self) -> None:
        df = pd.DataFrame(
            [
                {"candidate_id": "dhs", "awarding_agency_name": "Department of Homeland Security", "best_award_amount": "1000000"},
                {"candidate_id": "other", "awarding_agency_name": "Department of Agriculture", "best_award_amount": "1000000"},
            ]
        )
        filtered, removed = filter_dhs(df, dhs_only=True)
        self.assertEqual(removed, 1)
        self.assertEqual(filtered["candidate_id"].tolist(), ["dhs"])

    def test_min_award_amount_keeps_unknown_and_flags_below_min(self) -> None:
        df = add_typology_scoring(
            pd.DataFrame(
                [
                    {"candidate_id": "large", "awarding_agency_name": "DHS", "best_award_amount": "1500000"},
                    {"candidate_id": "small", "awarding_agency_name": "DHS", "best_award_amount": "500000"},
                    {"candidate_id": "unknown", "awarding_agency_name": "DHS", "best_award_amount": ""},
                ]
            ),
            min_award_amount=1_000_000,
        )
        self.assertTrue(df.loc[df["candidate_id"].eq("large"), "amount_meets_min_award"].iloc[0])
        self.assertFalse(df.loc[df["candidate_id"].eq("small"), "amount_meets_min_award"].iloc[0])
        self.assertTrue(df.loc[df["candidate_id"].eq("unknown"), "amount_unknown"].iloc[0])

    def test_threshold_and_repeated_split_pattern_flags(self) -> None:
        df = add_typology_scoring(
            pd.DataFrame(
                [
                    {
                        "candidate_id": "a",
                        "recipient_uei": "UEI1",
                        "awarding_agency_name": "DHS",
                        "naics_code": "541611",
                        "product_or_service_code": "R499",
                        "action_date": "2026-01-15",
                        "best_award_amount": "99999",
                    },
                    {
                        "candidate_id": "b",
                        "recipient_uei": "UEI1",
                        "awarding_agency_name": "DHS",
                        "naics_code": "541611",
                        "product_or_service_code": "R499",
                        "action_date": "2026-01-20",
                        "best_award_amount": "99500",
                    },
                ]
            )
        )
        self.assertTrue(df["near_threshold_flag"].all())
        self.assertTrue(df["possible_split_pattern"].all())
        self.assertEqual(set(pd.to_numeric(df["nearest_threshold"])), {100000.0})

    def test_top_10_selected_after_full_scoring_not_input_order(self) -> None:
        rows = [
            {"candidate_id": f"low-{idx}", "current_tier": "Tier 3 - contract-data candidate only", "priority_score": idx, "best_award_amount": 1_000_000}
            for idx in range(20)
        ]
        rows.append({"candidate_id": "tier2", "current_tier": "Tier 2 - public-source corroboration found", "priority_score": 1, "best_award_amount": 1_000_000})
        top = top_review_candidates(pd.DataFrame(rows), top_n=10)
        self.assertEqual(top.iloc[0]["candidate_id"], "tier2")
        self.assertIn("low-19", set(top["candidate_id"]))
        self.assertNotIn("low-0", set(top["candidate_id"]))

    def test_duplicate_self_reporting_artifact_excluded_from_cumulative_totals(self) -> None:
        subawards = pd.DataFrame(
            [
                {
                    "prime_award_unique_key": "AWARD-1",
                    "subaward_number": "SUB-1",
                    "subaward_amount": "600",
                    "subaward_action_date": "2026-01-10",
                    "prime_awardee_uei": "PRIMEUEI",
                    "prime_awardee_name": "Prime LLC",
                    "subawardee_uei": "PRIMEUEI",
                    "subawardee_name": "Prime LLC",
                },
                {
                    "prime_award_unique_key": "AWARD-1",
                    "subaward_number": "SUB-1",
                    "subaward_amount": "600",
                    "subaward_action_date": "2026-01-10",
                    "prime_awardee_uei": "PRIMEUEI",
                    "prime_awardee_name": "Prime LLC",
                    "subawardee_uei": "SUBUEI",
                    "subawardee_name": "Specialist Sub LLC",
                },
            ]
        )
        prime_agg = pd.DataFrame(
            [
                {
                    "contract_award_unique_key": "AWARD-1",
                    "prime_first_action_date": pd.Timestamp("2026-01-01"),
                    "best_available_prime_value": 1000.0,
                    "normalized_loaded_prime_uei": "PRIMEUEI",
                }
            ]
        )

        scored = add_relationship_features(subawards, prime_agg, prime_matching_incomplete=False)
        self_row = scored[scored["subawardee_uei"].eq("PRIMEUEI")].iloc[0]
        real_row = scored[scored["subawardee_uei"].eq("SUBUEI")].iloc[0]

        self.assertTrue(bool(self_row["probable_duplicate_self_reporting_artifact"]))
        self.assertTrue(bool(self_row["excluded_from_cumulative_subaward_totals"]))
        self.assertFalse(bool(real_row["probable_duplicate_self_reporting_artifact"]))
        self.assertEqual(float(self_row["subaward_amount_counted_for_cumulative"]), 0.0)
        self.assertEqual(float(real_row["subaward_amount_counted_for_cumulative"]), 600.0)
        self.assertEqual(float(self_row["cumulative_subawards_for_loaded_prime"]), 600.0)
        self.assertEqual(float(real_row["cumulative_subawards_for_loaded_prime"]), 600.0)

    def test_ellumen_zero_dollar_same_uei_artifact_suppresses_ratio_flags(self) -> None:
        subawards = pd.DataFrame(
            [
                {
                    "prime_award_unique_key": "ELLUMEN-AWARD",
                    "subaward_number": "ZERO",
                    "subaward_amount": "0",
                    "subaward_action_date": "2024-01-10",
                    "prime_awardee_uei": "RJJBQYVTU8A3",
                    "prime_awardee_name": "Ellumen Inc",
                    "subawardee_uei": "RJJBQYVTU8A3",
                    "subawardee_name": "Ellumen Inc",
                }
            ]
        )
        prime_agg = pd.DataFrame(
            [
                {
                    "contract_award_unique_key": "ELLUMEN-AWARD",
                    "prime_first_action_date": pd.Timestamp("2024-01-01"),
                    "best_available_prime_value": 1000.0,
                    "normalized_loaded_prime_uei": "RJJBQYVTU8A3",
                }
            ]
        )
        scored = add_relationship_features(subawards, prime_agg, prime_matching_incomplete=False)
        row = scored.iloc[0]
        self.assertTrue(bool(row["same_uei_zero_dollar_data_quality_artifact"]))
        self.assertFalse(bool(row["pass_through_review_flag"]))
        self.assertEqual(row["ratio_calculation_status"], "not_calculated_due_to_missing_or_zero_subaward_amount")

        typology = add_typology_scoring(scored)
        names = typology["scoring_feature_names"].iloc[0]
        self.assertIn("same_uei_zero_dollar_data_quality_artifact", names)
        self.assertNotIn("subaward_ratio_over_50_percent", names)
        self.assertNotIn("pass_through_review", names)

        evidence = local_usaspending_relationship_records(parse_candidate_identity(scored.iloc[0]))
        tier, _ = suggest_tier(evidence)
        self.assertTrue(tier.startswith("Tier 3"))

    def test_cadmus_style_duplicate_same_uei_row_excluded_and_memo_cautious(self) -> None:
        subawards = pd.DataFrame(
            [
                {
                    "prime_award_unique_key": "CADMUS-AWARD",
                    "subaward_number": "06M",
                    "subaward_amount": "6895288.67",
                    "subaward_action_date": "2022-10-01",
                    "prime_awardee_uei": "PRIMEUEI",
                    "prime_awardee_name": "Cadmus Prime",
                    "subawardee_uei": "WSEZME8NNBA8",
                    "subawardee_name": "Real Sub",
                },
                {
                    "prime_award_unique_key": "CADMUS-AWARD",
                    "subaward_number": "06M",
                    "subaward_amount": "6895288.67",
                    "subaward_action_date": "2022-10-01",
                    "prime_awardee_uei": "PRIMEUEI",
                    "prime_awardee_name": "Cadmus Prime",
                    "subawardee_uei": "PRIMEUEI",
                    "subawardee_name": "Cadmus Prime",
                },
            ]
        )
        prime_agg = pd.DataFrame(
            [
                {
                    "contract_award_unique_key": "CADMUS-AWARD",
                    "prime_first_action_date": pd.Timestamp("2022-01-01"),
                    "best_available_prime_value": 7_000_000.0,
                    "normalized_loaded_prime_uei": "PRIMEUEI",
                }
            ]
        )
        scored = add_relationship_features(subawards, prime_agg, prime_matching_incomplete=False)
        self_row = scored[scored["subawardee_uei"].eq("PRIMEUEI")].iloc[0]
        self.assertTrue(bool(self_row["probable_duplicate_self_reporting_artifact"]))
        self.assertTrue(bool(self_row["excluded_from_ratio"]))
        self.assertEqual(self_row["exclusion_reason"], "probable_duplicate_self_reporting_artifact")
        self.assertAlmostEqual(float(self_row["deduped_cumulative_subaward_amount"]), 6_895_288.67)
        self.assertFalse(bool(self_row["cumulative_subawards_exceed_prime_value"]))

        with tempfile.TemporaryDirectory() as tmp:
            identity = parse_candidate_identity(self_row)
            evidence = local_usaspending_relationship_records(identity)
            confirms, not_confirms = summarize_confirmations(evidence)
            tests = explanation_tests(evidence)
            tier, rationale = suggest_tier(evidence)
            memo_path = Path(tmp) / "memo.md"
            write_memo(memo_path, identity, evidence, confirms, not_confirms, tests, tier, rationale)
            memo = memo_path.read_text(encoding="utf-8")
            self.assertIn("excluded from cumulative ratio calculations unless separately validated", memo)
            self.assertNotIn("cumulative subawards exceed loaded prime value", memo.lower())

    def test_positive_real_subaward_ratio_flags_workshare_review(self) -> None:
        df = add_typology_scoring(
            pd.DataFrame(
                [
                    {
                        "candidate_id": "real-ratio",
                        "awarding_agency_name": "DHS",
                        "best_award_amount": "1000000",
                        "subaward_amount": "600000",
                        "subaward_to_prime_ratio_deduped": "0.60",
                        "pass_through_review_flag": True,
                    }
                ]
            )
        )
        names = df["scoring_feature_names"].iloc[0]
        self.assertIn("subaward_ratio_over_50_percent", names)
        self.assertIn("pass_through_review", names)

    def test_operating_reality_cannot_promote_alone(self) -> None:
        operating = public_operating_reality.evaluate(
            {
                "entity_name": "Thin Footprint LLC",
                "best_award_amount": "2000000",
                "website_signal_status": "thin_website",
                "capability_alignment_status": "no_relevant_public_capability_found",
                "linkedin_manual_headcount_observed": "1-5",
                "careers_signal_status": "no_active_jobs_found",
            }
        )
        df = add_typology_scoring(
            pd.DataFrame(
                [
                    {
                        "candidate_id": "thin-only",
                        "current_tier": "Tier 3 - contract-data candidate only",
                        "awarding_agency_name": "DHS",
                        "best_award_amount": "2000000",
                        "operating_reality_score": operating["operating_reality_score"],
                    }
                ]
            )
        )
        self.assertGreater(operating["operating_reality_score"], 0)
        self.assertEqual(float(df["operating_reality_priority_effect"].iloc[0]), 0.0)
        tier, _ = suggest_tier([])
        self.assertTrue(tier.startswith("Tier 3"))

    def test_operating_reality_plus_hard_anomaly_increases_priority_without_prohibited_language(self) -> None:
        operating = public_operating_reality.evaluate(
            {
                "entity_name": "Thin With Hard Signal LLC",
                "best_award_amount": "2000000",
                "website_signal_status": "thin_website",
                "capability_alignment_status": "no_relevant_public_capability_found",
            }
        )
        df = add_typology_scoring(
            pd.DataFrame(
                [
                    {
                        "candidate_id": "hard",
                        "current_tier": "Tier 3 - contract-data candidate only",
                        "awarding_agency_name": "DHS",
                        "best_award_amount": "2000000",
                        "subaward_to_prime_ratio_deduped": "0.75",
                        "pass_through_review_flag": True,
                        "operating_reality_score": operating["operating_reality_score"],
                    }
                ]
            )
        )
        self.assertGreater(float(df["operating_reality_priority_effect"].iloc[0]), 0.0)
        self.assertNotIn("fraudulent", json.dumps(operating).lower())

    def test_offline_script_generates_outputs_and_valid_jsonl(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            worklist = tmp_path / "sample.csv"
            output_dir = tmp_path / "outputs"
            memo_dir = output_dir / "memos"
            self.write_sample_worklist(worklist)

            result = subprocess.run(
                [
                    sys.executable,
                    str(PROJECT_ROOT / "workflows" / "run_public_corroboration.py"),
                    "--worklist",
                    str(worklist),
                    "--output-dir",
                    str(output_dir),
                    "--limit",
                    "1",
                    "--offline",
                    "--memo-dir",
                    str(memo_dir),
                    "--cache-dir",
                    str(tmp_path / "cache"),
                ],
                cwd=PROJECT_ROOT,
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Selected candidate count: 1", result.stdout)

            evidence_path = output_dir / "public_corroboration_evidence.jsonl"
            self.assertTrue(evidence_path.exists())
            evidence = [json.loads(line) for line in evidence_path.read_text(encoding="utf-8").splitlines()]
            self.assertTrue(evidence)
            self.assertTrue(all(item["candidate_id"] == "sample-001" for item in evidence))

            enriched = (output_dir / "public_corroboration_enriched.csv").read_text(encoding="utf-8")
            self.assertNotIn("Tier 1", enriched)
            self.assertIn("Tier 3 - contract-data candidate only", enriched)

            memo_text = "\n".join(path.read_text(encoding="utf-8") for path in memo_dir.glob("*.md")).lower()
            for term in PROHIBITED_MEMO_TERMS:
                self.assertNotIn(term, memo_text)
            output_text = "\n".join(
                path.read_text(encoding="utf-8").lower()
                for path in [
                    output_dir / "public_corroboration_enriched.csv",
                    output_dir / "public_corroboration_evidence.jsonl",
                    output_dir / "public_corroboration_summary.md",
                    *memo_dir.glob("*.md"),
                ]
                if path.exists()
            )
            for phrase in PROHIBITED_SAFETY_PHRASES:
                self.assertNotIn(phrase, output_text)
            self.assertIn(
                "This public-source review identifies review signals only. It does not establish fraud, misconduct, or legal violation.",
                "\n".join(path.read_text(encoding="utf-8") for path in memo_dir.glob("*.md")),
            )

    def test_resume_skips_already_processed_candidates_and_keeps_outputs_unique(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            worklist = tmp_path / "sample.csv"
            output_dir = tmp_path / "outputs"
            output_dir.mkdir()
            self.write_sample_worklist(worklist)
            pd.DataFrame(
                [
                    {
                        "candidate_id": "sample-001",
                        "entity_name": "Example Vendor LLC",
                        "tier_after_suggested": "Tier 3 - contract-data candidate only",
                        "corroboration_checked": "yes",
                    }
                ]
            ).to_csv(output_dir / "public_corroboration_enriched.csv", index=False)
            (output_dir / "public_corroboration_evidence.jsonl").write_text(
                json.dumps(
                    {
                        "candidate_id": "sample-001",
                        "source_name": "USASpending",
                        "status": "checked",
                        "matched": False,
                        "evidence_type": "no_match",
                    }
                )
                + "\n",
                encoding="utf-8",
            )

            result = subprocess.run(
                [
                    sys.executable,
                    str(PROJECT_ROOT / "workflows" / "run_public_corroboration.py"),
                    "--worklist",
                    str(worklist),
                    "--output-dir",
                    str(output_dir),
                    "--offline",
                    "--resume",
                    "--sleep-seconds",
                    "0",
                    "--cache-dir",
                    str(tmp_path / "cache"),
                ],
                cwd=PROJECT_ROOT,
                text=True,
                capture_output=True,
                check=False,
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Resume skip count: 1", result.stdout)
            enriched = pd.read_csv(output_dir / "public_corroboration_enriched.csv", dtype="string", keep_default_na=False)
            self.assertEqual(len(enriched), 2)
            self.assertEqual(set(enriched["candidate_id"]), {"sample-001", "sample-002"})
            evidence = [json.loads(line) for line in (output_dir / "public_corroboration_evidence.jsonl").read_text(encoding="utf-8").splitlines()]
            self.assertEqual(len({item["candidate_id"] for item in evidence}), 2)

    def test_missing_api_keys_return_status_without_crashing(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            primary_records = []
            primary_records.extend(sam_entity.search_entity(entity_name="Example Vendor LLC", offline=False))
            primary_records.extend(opencorporates.search_company("Example Vendor LLC", offline=False))
            primary_records.extend(address_check.geocode_address("100 Main St, Washington, DC", offline=False))
            web_records = web_search.search('"Example Vendor LLC" official website', offline=False)
        # Primary providers (SAM, OpenCorporates, address geocoder) still
        # surface missing_api_key for missing required keys.
        self.assertTrue(primary_records)
        self.assertTrue(
            all(item["status"] == "not_checked_missing_api_key" for item in primary_records)
        )
        self.assertTrue(
            all(item["evidence_type"] == "missing_api_key" for item in primary_records)
        )
        # Web search is OPTIONAL — missing keys must not crash and must
        # return a benign Comet-mode skip record that is not negative
        # evidence and carries provider_status=disabled_manual_comet_mode.
        self.assertEqual(len(web_records), 1)
        web_rec = web_records[0]
        self.assertEqual(web_rec["status"], "skipped_no_key")
        self.assertEqual(web_rec.get("provider_status"), "disabled_manual_comet_mode")
        self.assertFalse(web_rec.get("matched", True))

    def test_tier_two_requires_corroborating_public_source_match(self) -> None:
        no_match_evidence = [
            {"matched": False, "evidence_type": "no_match", "status": "checked", "source_name": "USASpending"},
            {"matched": True, "evidence_type": "address_reuse", "status": "checked_local_worklist", "source_name": "Address check"},
            {"matched": True, "evidence_type": "web_presence", "status": "checked", "source_name": "Web search"},
        ]
        tier, _rationale = suggest_tier(no_match_evidence)
        self.assertTrue(tier.startswith("Tier 3"))

        matched_evidence = [
            {
                "matched": True,
                "evidence_type": "award_history",
                "status": "checked",
                "source_name": "USASpending",
                "url": "https://www.usaspending.gov/award/CONT_AWD_TEST/",
                "raw_reference": "CONT_AWD_TEST",
                "notes": "External USAspending record ties the source result to the candidate relationship.",
                "evidence_origin": "external_checked_source",
                "match_basis": "relationship_context",
                "corroboration_scope": "relationship_specific",
                "tier_relevance": "high",
            }
        ]
        tier, _rationale = suggest_tier(matched_evidence)
        self.assertTrue(tier.startswith("Tier 2"))
        self.assertFalse(tier.startswith("Tier 1"))

    def test_tier_one_requires_official_enforcement_style_evidence(self) -> None:
        generic_public = [
            {
                "matched": True,
                "source_name": "Web search",
                "evidence_type": "adverse_media",
                "notes": "A public article mentions a procurement concern.",
                "evidence_origin": "external_checked_source",
                "match_basis": "award_id_exact",
                "corroboration_scope": "award_specific",
                "tier_relevance": "high",
                "url": "https://example.com/story",
            }
        ]
        self.assertFalse(official_enforcement_history_found(generic_public))
        tier, _ = suggest_tier(generic_public)
        self.assertTrue(tier.startswith("Tier 2"))

        official = [
            {
                "matched": True,
                "source_name": "DOJ",
                "evidence_type": "official_enforcement",
                "notes": "Official settlement involving procurement claims.",
                "evidence_origin": "external_checked_source",
                "match_basis": "award_id_exact",
                "corroboration_scope": "award_specific",
                "tier_relevance": "high",
                "url": "https://justice.gov/example",
            }
        ]
        self.assertTrue(official_enforcement_history_found(official))
        tier, _ = suggest_tier(official)
        self.assertTrue(tier.startswith("Tier 1-eligible"))

    def test_political_conflict_signal_requires_public_source_field(self) -> None:
        no_source = add_typology_scoring(pd.DataFrame([{"candidate_id": "c1", "entity_name": "Lobby Name LLC", "awarding_agency_name": "DHS", "best_award_amount": "2000000"}]))
        self.assertNotIn("political_or_conflict_of_interest_public_signal", no_source["scoring_feature_names"].iloc[0])
        with_source = add_typology_scoring(
            pd.DataFrame(
                [
                    {
                        "candidate_id": "c2",
                        "awarding_agency_name": "DHS",
                        "best_award_amount": "2000000",
                        "conflict_signal_public_source": "Credible public source links lobbying to this award.",
                    }
                ]
            )
        )
        self.assertIn("political_or_conflict_of_interest_public_signal", with_source["scoring_feature_names"].iloc[0])

    def test_legal_8a_structure_adds_innocent_explanation_discount(self) -> None:
        df = add_typology_scoring(
            pd.DataFrame(
                [
                    {
                        "candidate_id": "8a",
                        "awarding_agency_name": "DHS",
                        "best_award_amount": "2000000",
                        "extent_competed": "8a sole source",
                        "type_of_set_aside": "8(a)",
                    }
                ]
            )
        )
        self.assertIn("innocent_explanation_present", df["scoring_feature_names"].iloc[0])
        self.assertGreater(float(df["innocent_explanation_discount"].iloc[0]), 0)

    def test_pass_through_over_50_flags_workshare_not_finding(self) -> None:
        df = add_typology_scoring(
            pd.DataFrame(
                [
                    {
                        "candidate_id": "pt",
                        "awarding_agency_name": "DHS",
                        "best_award_amount": "2000000",
                        "subaward_to_prime_ratio": "0.75",
                        "pass_through_review_flag": True,
                    }
                ]
            )
        )
        self.assertIn("subaward_ratio_over_50_percent", df["scoring_feature_names"].iloc[0])
        self.assertNotIn("fraud", df["scoring_features_json"].iloc[0].lower())

    def test_usaspending_successful_uei_match(self) -> None:
        payload = {
            "results": [
                {
                    "Recipient Name": "EAGLE HILL CONSULTING, LLC",
                    "Recipient UEI": "PEGRG88NN3T8",
                    "Award ID": "70TEST25F0001",
                    "Award Amount": 125000,
                    "Awarding Agency": "Department of Homeland Security",
                    "generated_internal_id": "CONT_AWD_70TEST25F0001_7000_TEST_7000",
                }
            ]
        }
        with patch("src.clients.usaspending.post_json", return_value=("checked", payload, "")):
            evidence = usaspending.search_award_or_recipient(entity_name="EAGLE HILL CONSULTING, LLC", uei="PEGRG88NN3T8")

        self.assertEqual(len(evidence), 1)
        self.assertTrue(evidence[0]["matched"])
        self.assertEqual(evidence[0]["confidence"], "high")
        self.assertEqual(evidence[0]["evidence_type"], "award_history")
        self.assertEqual(evidence[0]["match_basis"], "uei_exact")
        self.assertEqual(evidence[0]["corroboration_scope"], "award_history_only")
        self.assertEqual(evidence[0]["tier_relevance"], "low")
        self.assertEqual(evidence[0]["query"], "PEGRG88NN3T8")
        tier, _rationale = suggest_tier(evidence)
        self.assertTrue(tier.startswith("Tier 3 - identity corroborated"))

    def test_usaspending_ambiguous_name_only_result(self) -> None:
        payload = {
            "results": [
                {"Recipient Name": "EAGLE HILL CONSULTING, LLC", "Award ID": "70TEST25F0001", "Award Amount": 125000},
                {"Recipient Name": "EAGLE HILL ADVISORS, LLC", "Award ID": "70TEST25F0002", "Award Amount": 50000},
            ]
        }
        with patch("src.clients.usaspending.post_json", return_value=("checked", payload, "")):
            evidence = usaspending.search_award_or_recipient(entity_name="EAGLE HILL CONSULTING, LLC")

        self.assertTrue(evidence)
        self.assertTrue(all(not item["matched"] for item in evidence))
        self.assertTrue(all(item["evidence_type"] == "ambiguous_match" for item in evidence))

    def test_usaspending_request_failure(self) -> None:
        with patch("src.clients.usaspending.post_json", return_value=("network_error", None, "temporary DNS failure")):
            evidence = usaspending.search_award_or_recipient(entity_name="EAGLE HILL CONSULTING, LLC")

        self.assertEqual(len(evidence), 1)
        self.assertFalse(evidence[0]["matched"])
        self.assertEqual(evidence[0]["status"], "network_error")
        self.assertEqual(evidence[0]["evidence_type"], "request_error")

    def test_remote_disconnected_from_usaspending_does_not_crash_collect_evidence(self) -> None:
        row = pd.Series(
            {
                "candidate_id": "sample-001",
                "entity_name": "Example Vendor LLC",
                "entity_uei": "ABC123EXAMPLE",
                "flags_fired": "high_pass_through_ratio",
            }
        )
        identity = parse_candidate_identity(row)
        with patch(
            "workflows.run_public_corroboration.usaspending.search_award_or_recipient",
            side_effect=http.client.RemoteDisconnected("Remote end closed connection without response"),
        ):
            evidence, _domain = collect_evidence(identity, address_reuse_count=0, offline=False, sleep_seconds=0)

        usaspending_errors = [item for item in evidence if item.get("source_name") == "USASpending"]
        self.assertTrue(usaspending_errors)
        self.assertTrue(any(item["status"] == "source_error" for item in usaspending_errors))
        self.assertTrue(all(item["tier_relevance"] == "none" for item in usaspending_errors if item["status"] == "source_error"))
        self.assertTrue(all(item["match_basis"] == "no_match" for item in usaspending_errors if item["status"] == "source_error"))
        self.assertTrue(any("transient source error, requires source validation" in item["note"] for item in usaspending_errors))
        tier, _rationale = suggest_tier(usaspending_errors)
        self.assertTrue(tier.startswith("Tier 3"))

    def test_usaspending_offline_mode_unchanged(self) -> None:
        with patch("src.clients.usaspending.post_json") as mocked_post:
            evidence = usaspending.search_award_or_recipient(entity_name="EAGLE HILL CONSULTING, LLC", uei="PEGRG88NN3T8", offline=True)

        mocked_post.assert_not_called()
        self.assertEqual(len(evidence), 1)
        self.assertEqual(evidence[0]["status"], "offline_search_url_generated")
        self.assertFalse(evidence[0]["matched"])
        self.assertEqual(evidence[0]["query"], "PEGRG88NN3T8")

    def test_generic_usaspending_entity_profile_does_not_trigger_tier_two(self) -> None:
        payload = {
            "results": [
                {
                    "Recipient Name": "EAGLE HILL CONSULTING, LLC",
                    "Award ID": "70TEST25F0001",
                    "Award Amount": 125000,
                    "Awarding Agency": "Department of Homeland Security",
                }
            ]
        }
        with patch("src.clients.usaspending.post_json", return_value=("checked", payload, "")):
            evidence = usaspending.search_award_or_recipient(entity_name="EAGLE HILL CONSULTING, LLC")

        self.assertTrue(evidence[0]["matched"])
        self.assertEqual(evidence[0]["evidence_type"], "entity_award_profile")
        self.assertEqual(evidence[0]["match_basis"], "normalized_name_with_award_context")
        self.assertEqual(evidence[0]["corroboration_scope"], "award_history_only")
        self.assertEqual(evidence[0]["tier_relevance"], "low")
        tier, _rationale = suggest_tier(evidence)
        self.assertTrue(tier.startswith("Tier 3 - identity corroborated"))

    def test_meaningful_usaspending_award_match_can_suggest_tier_two(self) -> None:
        payload = {
            "results": [
                {
                    "Recipient Name": "EAGLE HILL CONSULTING, LLC",
                    "Award ID": "70TEST25F0001",
                    "Award Amount": 125000,
                    "Awarding Agency": "Department of Homeland Security",
                }
            ]
        }
        with patch("src.clients.usaspending.post_json", return_value=("checked", payload, "")):
            evidence = usaspending.search_award_or_recipient(award_id="70TEST25F0001")

        self.assertTrue(evidence[0]["matched"])
        self.assertEqual(evidence[0]["evidence_type"], "award_history")
        self.assertEqual(evidence[0]["match_basis"], "award_id_exact")
        self.assertEqual(evidence[0]["corroboration_scope"], "award_specific")
        self.assertEqual(evidence[0]["tier_relevance"], "high")
        tier, _rationale = suggest_tier(evidence)
        self.assertTrue(tier.startswith("Tier 2"))
        self.assertFalse(tier.startswith("Tier 1"))

    def test_unrelated_award_id_match_does_not_suggest_tier_two(self) -> None:
        payload = {
            "results": [
                {
                    "Recipient Name": "EAGLE HILL CONSULTING, LLC",
                    "Award ID": "70OTHER25F0009",
                    "Award Amount": 125000,
                    "Awarding Agency": "Department of Homeland Security",
                }
            ]
        }
        with patch("src.clients.usaspending.post_json", return_value=("checked", payload, "")):
            evidence = usaspending.search_award_or_recipient(award_id="70TEST25F0001")

        self.assertFalse(evidence[0]["matched"])
        self.assertEqual(evidence[0]["corroboration_scope"], "ambiguous")
        tier, _rationale = suggest_tier(evidence)
        self.assertTrue(tier.startswith("Tier 3"))

    def test_relationship_specific_match_can_suggest_tier_two(self) -> None:
        evidence = [
            {
                "matched": True,
                "evidence_type": "award_history",
                "status": "checked",
                "source_name": "USASpending",
                "url": "https://www.usaspending.gov/award/CONT_AWD_TEST/",
                "raw_reference": "CONT_AWD_TEST",
                "notes": "External USAspending record ties the source result to the candidate relationship.",
                "evidence_origin": "external_checked_source",
                "match_basis": "relationship_context",
                "corroboration_scope": "relationship_specific",
                "tier_relevance": "high",
            }
        ]
        tier, _rationale = suggest_tier(evidence)
        self.assertTrue(tier.startswith("Tier 2"))
        self.assertFalse(tier.startswith("Tier 1"))

    def test_generic_prime_award_history_does_not_suggest_tier_two(self) -> None:
        evidence = [
            {
                "matched": True,
                "evidence_type": "entity_award_profile",
                "status": "checked",
                "source_name": "USASpending",
                "match_basis": "normalized_name_with_award_context",
                "corroboration_scope": "award_history_only",
                "tier_relevance": "low",
            }
        ]
        tier, _rationale = suggest_tier(evidence)
        self.assertTrue(tier.startswith("Tier 3 - identity corroborated"))

    def test_generic_subawardee_award_history_does_not_suggest_tier_two(self) -> None:
        evidence = [
            {
                "matched": True,
                "evidence_type": "award_history",
                "status": "checked",
                "source_name": "USASpending",
                "match_basis": "uei_exact",
                "corroboration_scope": "award_history_only",
                "tier_relevance": "low",
            }
        ]
        tier, _rationale = suggest_tier(evidence)
        self.assertTrue(tier.startswith("Tier 3 - identity corroborated"))

    def test_value_pass_through_context_requires_candidate_award_or_relationship(self) -> None:
        identity = {
            "candidate_id": "relationship-001",
            "prime_entity_name": "SYSTEMS PLANNING AND ANALYSIS, INC.",
            "subawardee_entity_name": "EAGLE HILL CONSULTING, LLC",
            "prime_uei": "TRE8LWVNNXL3",
            "subawardee_uei": "PEGRG88NN3T8",
            "award_identifiers": ["70B02C25F00000140"],
            "anomaly_categories": "value_or_pass_through",
        }
        generic = {
            "source_name": "USASpending",
            "matched": True,
            "match_basis": "normalized_name_with_award_context",
            "corroboration_scope": "award_history_only",
            "tier_relevance": "low",
            "query": "SYSTEMS PLANNING AND ANALYSIS, INC.",
            "title": "SYSTEMS PLANNING AND ANALYSIS, INC. | HDTRA121C0054",
            "snippet": "Award amount: 1",
            "raw_reference": "HDTRA121C0054",
        }
        classified = classify_candidate_context(identity, generic)
        self.assertEqual(classified["corroboration_scope"], "award_history_only")
        tier, _rationale = suggest_tier([classified])
        self.assertTrue(tier.startswith("Tier 3"))

        specific = dict(generic)
        specific.update(
            {
                "match_basis": "award_id_exact",
                "corroboration_scope": "award_specific",
                "tier_relevance": "high",
                "query": "70B02C25F00000140",
                "url": "https://www.usaspending.gov/award/70B02C25F00000140/",
                "title": "SYSTEMS PLANNING AND ANALYSIS, INC. | 70B02C25F00000140",
                "raw_reference": "70B02C25F00000140",
                "notes": "External USAspending award identifier exactly matched the candidate award identifier.",
                "evidence_origin": "external_checked_source",
            }
        )
        classified = classify_candidate_context(identity, specific)
        tier, _rationale = suggest_tier([classified])
        self.assertTrue(tier.startswith("Tier 2"))

    def test_benign_explanation_support_does_not_escalate_by_default(self) -> None:
        evidence = [
            {
                "matched": True,
                "evidence_type": "award_history",
                "status": "checked",
                "source_name": "USASpending",
                "match_basis": "anomaly_context",
                "corroboration_scope": "benign_explanation_support",
                "tier_relevance": "high",
            }
        ]
        tier, _rationale = suggest_tier(evidence)
        self.assertTrue(tier.startswith("Tier 3"))
        self.assertFalse(tier.startswith("Tier 1"))

    def test_data_quality_local_context_supports_benign_explanation_without_escalation(self) -> None:
        identity = {
            "candidate_id": "relationship-001",
            "relationship_label": "PRIME LLC -> SUB LLC",
            "prime_entity_name": "PRIME LLC",
            "subawardee_entity_name": "SUB LLC",
            "prime_uei": "PRIMEUEI",
            "subawardee_uei": "SUBUEI",
            "anomaly_categories": "data_quality",
            "detail_fields": {
                "prime_award_unique_key": "CONT_AWD_70TEST25F0001_7000_-NONE-_-NONE-",
                "prime_awardee_name": "PRIME LLC",
                "subawardee_name": "SUB LLC",
                "prime_awardee_uei": "PRIMEUEI",
                "subawardee_uei": "SUBUEI",
                "subaward_number": "SUB-1",
                "subaward_amount": "100",
            },
        }
        evidence = local_usaspending_relationship_records(identity)
        self.assertTrue(evidence)
        self.assertTrue(all(item["evidence_origin"] == "local_candidate_context" for item in evidence))
        self.assertTrue(all(item["corroboration_scope"] == "local_context_only" for item in evidence))
        tier, _rationale = suggest_tier(evidence)
        self.assertTrue(tier.startswith("Tier 3"))
        self.assertFalse(tier.startswith("Tier 1"))

    def test_local_relationship_context_alone_does_not_suggest_tier_two(self) -> None:
        identity = {
            "candidate_id": "relationship-001",
            "relationship_label": "PRIME LLC -> SUB LLC",
            "prime_entity_name": "PRIME LLC",
            "subawardee_entity_name": "SUB LLC",
            "prime_uei": "PRIMEUEI",
            "subawardee_uei": "SUBUEI",
            "anomaly_categories": "value_or_pass_through",
            "detail_fields": {
                "prime_award_unique_key": "CONT_AWD_70TEST25F0001_7000_-NONE-_-NONE-",
                "prime_awardee_name": "PRIME LLC",
                "subawardee_name": "SUB LLC",
                "prime_awardee_uei": "PRIMEUEI",
                "subawardee_uei": "SUBUEI",
                "subaward_number": "SUB-1",
                "subaward_amount": "100",
            },
        }
        evidence = local_usaspending_relationship_records(identity)
        analysis = evidence_corroboration_analysis(evidence)
        self.assertGreater(analysis["local_context_only_evidence_count"], 0)
        self.assertFalse(analysis["relationship_match_found"])
        self.assertFalse(analysis["anomaly_context_match_found"])
        self.assertFalse(analysis["external_corroboration_found"])
        tier, _rationale = suggest_tier(evidence)
        self.assertTrue(tier.startswith("Tier 3"))

    def test_source_none_evidence_never_suggests_tier_two(self) -> None:
        evidence = [
            {
                "matched": True,
                "source_name": None,
                "source": None,
                "status": "checked",
                "url": "https://www.usaspending.gov/award/CONT_AWD_TEST/",
                "raw_reference": "CONT_AWD_TEST",
                "notes": "This should be ignored because the source is missing.",
                "match_basis": "award_id_exact",
                "corroboration_scope": "award_specific",
                "tier_relevance": "high",
            }
        ]
        analysis = evidence_corroboration_analysis(evidence)
        self.assertFalse(analysis["exact_award_match_found"])
        self.assertEqual(analysis["strongest_corroboration_scope"], "none")
        self.assertEqual(analysis["strongest_tier_relevance"], "none")
        tier, _rationale = suggest_tier(evidence)
        self.assertTrue(tier.startswith("Tier 3"))

    def test_tier_two_candidate_with_note_none_does_not_qualify(self) -> None:
        evidence = [
            {
                "matched": True,
                "source_name": "USASpending",
                "source": "USASpending",
                "status": "checked",
                "url": "https://www.usaspending.gov/award/CONT_AWD_TEST/",
                "raw_reference": "CONT_AWD_TEST",
                "note": None,
                "notes": None,
                "evidence_origin": "external_checked_source",
                "match_basis": "relationship_context",
                "corroboration_scope": "relationship_specific",
                "tier_relevance": "high",
            }
        ]
        analysis = evidence_corroboration_analysis(evidence)
        self.assertEqual(analysis["tier2_eligible_evidence_count"], 0)
        self.assertFalse(analysis["relationship_match_found"])
        tier, _rationale = suggest_tier(evidence)
        self.assertTrue(tier.startswith("Tier 3"))

    def test_tier_two_candidate_with_empty_note_does_not_qualify(self) -> None:
        evidence = [
            {
                "matched": True,
                "source_name": "USASpending",
                "source": "USASpending",
                "status": "checked",
                "url": "https://www.usaspending.gov/award/CONT_AWD_TEST/",
                "raw_reference": "CONT_AWD_TEST",
                "note": "   ",
                "notes": "",
                "evidence_origin": "external_checked_source",
                "match_basis": "award_id_exact",
                "corroboration_scope": "award_specific",
                "tier_relevance": "high",
            }
        ]
        analysis = evidence_corroboration_analysis(evidence)
        self.assertEqual(analysis["tier2_eligible_evidence_count"], 0)
        self.assertFalse(analysis["exact_award_match_found"])
        tier, _rationale = suggest_tier(evidence)
        self.assertTrue(tier.startswith("Tier 3"))

    def test_external_flags_require_external_checked_evidence(self) -> None:
        local_evidence = [
            {
                "matched": True,
                "source_name": "USASpending",
                "status": "checked_local_usaspending_subaward_data",
                "url": "https://www.usaspending.gov/award/CONT_AWD_TEST/",
                "raw_reference": "CONT_AWD_TEST",
                "notes": "Local context only.",
                "evidence_origin": "local_candidate_context",
                "match_basis": "award_id_exact",
                "corroboration_scope": "award_specific",
                "tier_relevance": "high",
            }
        ]
        analysis = evidence_corroboration_analysis(local_evidence)
        self.assertFalse(analysis["exact_award_match_found"])
        self.assertFalse(analysis["relationship_match_found"])
        self.assertFalse(analysis["anomaly_context_match_found"])
        self.assertEqual(analysis["tier2_eligible_evidence_count"], 0)

    def test_external_usaspending_relationship_specific_match_can_suggest_tier_two(self) -> None:
        evidence = [
            {
                "matched": True,
                "evidence_type": "award_history",
                "status": "checked",
                "source_name": "USASpending",
                "source": "USASpending",
                "url": "https://www.usaspending.gov/award/CONT_AWD_TEST/",
                "raw_reference": "CONT_AWD_TEST",
                "notes": "External USAspending record references the candidate prime, subawardee, and award context.",
                "evidence_origin": "external_checked_source",
                "match_basis": "relationship_context",
                "corroboration_scope": "relationship_specific",
                "tier_relevance": "high",
            }
        ]
        analysis = evidence_corroboration_analysis(evidence)
        self.assertTrue(analysis["relationship_match_found"])
        self.assertTrue(analysis["external_corroboration_found"])
        tier, _rationale = suggest_tier(evidence)
        self.assertTrue(tier.startswith("Tier 2"))
        self.assertFalse(tier.startswith("Tier 1"))

    def test_memo_includes_external_source_rationale_for_tier_two(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            identity = {
                "candidate_id": "relationship-001",
                "entity_name": "PRIME LLC -> SUB LLC",
                "relationship_label": "PRIME LLC -> SUB LLC",
                "prime_entity_name": "PRIME LLC",
                "subawardee_entity_name": "SUB LLC",
                "prime_uei": "PRIMEUEI",
                "subawardee_uei": "SUBUEI",
                "award_identifiers": ["CONT_AWD_TEST"],
                "anomaly_flags": "relationship context requires review",
            }
            evidence = [
                {
                    "matched": True,
                    "evidence_type": "award_history",
                    "status": "checked",
                    "source_name": "USASpending",
                    "source": "USASpending",
                    "url": "https://www.usaspending.gov/award/CONT_AWD_TEST/",
                    "raw_reference": "CONT_AWD_TEST",
                    "notes": "External USAspending record references the candidate prime, subawardee, and award context.",
                    "note": "External USAspending record references the candidate prime, subawardee, and award context.",
                    "evidence_origin": "external_checked_source",
                    "match_basis": "relationship_context",
                    "corroboration_scope": "relationship_specific",
                    "tier_relevance": "high",
                }
            ]
            confirms, not_confirms = summarize_confirmations(evidence)
            tests = explanation_tests(evidence)
            tier, rationale = suggest_tier(evidence)
            memo_path = Path(tmp) / "memo.md"
            write_memo(memo_path, identity, evidence, confirms, not_confirms, tests, tier, rationale)

            memo = memo_path.read_text(encoding="utf-8")
            self.assertIn("- External relationship-specific corroboration: Yes", memo)
            self.assertIn("- Source: USASpending", memo)
            self.assertIn("- Why it qualifies: External USAspending record references the candidate prime, subawardee, and award context.", memo)
            self.assertIn("- Remaining uncertainty:", memo)
            self.assertNotIn("Suggested tier after public-source review: Tier 1", memo)

    def test_external_usaspending_exact_award_match_can_suggest_tier_two(self) -> None:
        evidence = [
            {
                "matched": True,
                "evidence_type": "award_history",
                "status": "checked",
                "source_name": "USASpending",
                "source": "USASpending",
                "url": "https://www.usaspending.gov/award/CONT_AWD_TEST/",
                "raw_reference": "CONT_AWD_TEST",
                "notes": "External USAspending award identifier exactly matches the candidate award.",
                "evidence_origin": "external_checked_source",
                "match_basis": "award_id_exact",
                "corroboration_scope": "award_specific",
                "tier_relevance": "high",
            }
        ]
        analysis = evidence_corroboration_analysis(evidence)
        self.assertTrue(analysis["exact_award_match_found"])
        tier, _rationale = suggest_tier(evidence)
        self.assertTrue(tier.startswith("Tier 2"))
        self.assertFalse(tier.startswith("Tier 1"))

    def test_relationship_identity_parses_prime_and_subawardee(self) -> None:
        row = pd.Series(
            {
                "candidate_id": "relationship-001",
                "candidate_type": "relationship",
                "entity_name": "SYSTEMS PLANNING AND ANALYSIS, INC. -> EAGLE HILL CONSULTING, LLC",
                "entity_uei": "PEGRG88NN3T8",
            }
        )
        identity = parse_candidate_identity(row)
        self.assertEqual(identity["relationship_label"], "SYSTEMS PLANNING AND ANALYSIS, INC. -> EAGLE HILL CONSULTING, LLC")
        self.assertEqual(identity["prime_entity_name"], "SYSTEMS PLANNING AND ANALYSIS, INC.")
        self.assertEqual(identity["subawardee_entity_name"], "EAGLE HILL CONSULTING, LLC")
        self.assertEqual(identity["subawardee_uei"], "PEGRG88NN3T8")

    def test_relationship_offline_queries_use_individual_legal_names(self) -> None:
        row = pd.Series(
            {
                "candidate_id": "relationship-001",
                "candidate_type": "relationship",
                "entity_name": "SYSTEMS PLANNING AND ANALYSIS, INC. -> EAGLE HILL CONSULTING, LLC",
                "entity_uei": "PEGRG88NN3T8",
                "flags_fired": "high_pass_through_ratio",
            }
        )
        identity = parse_candidate_identity(row)
        evidence, _domain = collect_evidence(identity, address_reuse_count=0, offline=True, sleep_seconds=0)

        self.assertTrue(evidence)
        self.assertTrue(all("->" not in str(item.get("query", "")) for item in evidence))
        self.assertTrue(all("-%3E" not in str(item.get("url", "")) for item in evidence))
        self.assertTrue(all(item["relationship_label"] == identity["relationship_label"] for item in evidence))
        self.assertIn("prime", {item["subject_role"] for item in evidence})
        self.assertIn("subawardee", {item["subject_role"] for item in evidence})
        self.assertTrue(any(item["subject_name"] == "SYSTEMS PLANNING AND ANALYSIS, INC." for item in evidence))
        self.assertTrue(any(item["subject_name"] == "EAGLE HILL CONSULTING, LLC" for item in evidence))

        tier, _rationale = suggest_tier(evidence)
        self.assertTrue(tier.startswith("Tier 3"))
        self.assertFalse(tier.startswith("Tier 1"))

    def test_relationship_live_usaspending_queries_prime_and_subawardee_separately(self) -> None:
        row = pd.Series(
            {
                "candidate_id": "relationship-001",
                "candidate_type": "relationship",
                "entity_name": "SYSTEMS PLANNING AND ANALYSIS, INC. -> EAGLE HILL CONSULTING, LLC",
                "entity_uei": "PEGRG88NN3T8",
                "flags_fired": "high_pass_through_ratio",
            }
        )
        identity = parse_candidate_identity(row)
        with patch(
            "workflows.run_public_corroboration.usaspending.search_award_or_recipient",
            return_value=[
                {
                    "source_name": "USASpending",
                    "query": "mocked",
                    "url": "",
                    "status": "checked",
                    "matched": False,
                    "confidence": "none",
                    "evidence_type": "no_match",
                    "title": "",
                    "snippet": "",
                    "retrieved_at": "",
                    "raw_reference": "",
                    "notes": "",
                }
            ],
        ) as mocked_search:
            collect_evidence(identity, address_reuse_count=0, offline=False, sleep_seconds=0)

        call_kwargs = [call.kwargs for call in mocked_search.call_args_list]
        self.assertIn({"entity_name": "SYSTEMS PLANNING AND ANALYSIS, INC.", "uei": "", "offline": False}, call_kwargs)
        self.assertIn({"entity_name": "EAGLE HILL CONSULTING, LLC", "uei": "PEGRG88NN3T8", "offline": False}, call_kwargs)
        self.assertTrue(all("->" not in str(kwargs) for kwargs in call_kwargs))

    def test_relationship_memo_shows_label_but_queries_stay_split(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            row = pd.Series(
                {
                    "candidate_id": "relationship-001",
                    "candidate_type": "relationship",
                    "entity_name": "SYSTEMS PLANNING AND ANALYSIS, INC. -> EAGLE HILL CONSULTING, LLC",
                    "entity_uei": "PEGRG88NN3T8",
                    "flags_fired": "high_pass_through_ratio",
                }
            )
            identity = parse_candidate_identity(row)
            evidence, _domain = collect_evidence(identity, address_reuse_count=0, offline=True, sleep_seconds=0)
            confirms, not_confirms = summarize_confirmations(evidence)
            tests = explanation_tests(evidence)
            tier, rationale = suggest_tier(evidence)
            memo_path = Path(tmp) / "memo.md"
            write_memo(memo_path, identity, evidence, confirms, not_confirms, tests, tier, rationale)

            memo = memo_path.read_text(encoding="utf-8")
            self.assertIn("- Relationship: SYSTEMS PLANNING AND ANALYSIS, INC. -> EAGLE HILL CONSULTING, LLC", memo)
            self.assertIn("- Prime entity: SYSTEMS PLANNING AND ANALYSIS, INC.", memo)
            self.assertIn("- Subawardee entity: EAGLE HILL CONSULTING, LLC", memo)
            self.assertIn('"SYSTEMS PLANNING AND ANALYSIS, INC." official website capabilities NAICS PSC', memo)
            self.assertIn('"EAGLE HILL CONSULTING, LLC" official website capabilities NAICS PSC', memo)
            public_records_table = memo.split("## Public records checked", 1)[1]
            self.assertNotIn("SYSTEMS PLANNING AND ANALYSIS, INC. -> EAGLE HILL CONSULTING, LLC official website", public_records_table)


if __name__ == "__main__":
    unittest.main()
