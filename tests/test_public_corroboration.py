from __future__ import annotations

import csv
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

from src.clients import address_check, opencorporates, sam_entity, usaspending, web_search
from workflows.run_public_corroboration import (
    collect_evidence,
    explanation_tests,
    parse_candidate_identity,
    suggest_tier,
    summarize_confirmations,
    write_memo,
)


PROHIBITED_MEMO_TERMS = ["fraud", "fraudulent", "criminal", "guilty", "proved", "proves wrongdoing"]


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

    def test_missing_api_keys_return_status_without_crashing(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            records = []
            records.extend(sam_entity.search_entity(entity_name="Example Vendor LLC", offline=False))
            records.extend(opencorporates.search_company("Example Vendor LLC", offline=False))
            records.extend(address_check.geocode_address("100 Main St, Washington, DC", offline=False))
            records.extend(web_search.search('"Example Vendor LLC" official website', offline=False))
        self.assertTrue(records)
        self.assertTrue(all(item["status"] == "not_checked_missing_api_key" for item in records))
        self.assertTrue(all(item["evidence_type"] == "missing_api_key" for item in records))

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
                "match_basis": "relationship_context",
                "corroboration_scope": "relationship_specific",
                "tier_relevance": "high",
            }
        ]
        tier, _rationale = suggest_tier(matched_evidence)
        self.assertTrue(tier.startswith("Tier 2"))
        self.assertFalse(tier.startswith("Tier 1"))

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

    def test_relationship_specific_match_can_suggest_tier_two(self) -> None:
        evidence = [
            {
                "matched": True,
                "evidence_type": "award_history",
                "status": "checked",
                "source_name": "USASpending",
                "match_basis": "relationship_context",
                "corroboration_scope": "relationship_specific",
                "tier_relevance": "high",
            }
        ]
        tier, _rationale = suggest_tier(evidence)
        self.assertTrue(tier.startswith("Tier 2"))
        self.assertFalse(tier.startswith("Tier 1"))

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
