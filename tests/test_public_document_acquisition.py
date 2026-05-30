from __future__ import annotations

import csv
import tempfile
import unittest
from pathlib import Path

from src.reviewer.public_document_acquisition import run_acquisition_plan
from workflows.run_public_document_acquisition import main as workflow_main


def write_csv(path: Path, rows: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fields: list[str] = []
    for row in rows:
        for key in row:
            if key not in fields:
                fields.append(key)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


class PublicDocumentAcquisitionTests(unittest.TestCase):
    def test_acquisition_plan_writes_expected_outputs_without_fabricating_results(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            queue = root / "final_triage_queue.csv"
            out = root / "document_acquisition"
            write_csv(
                queue,
                [
                    {
                        "candidate_id": "doc-1",
                        "entity": "DOC TEST LLC",
                        "PIID": "70TEST25C00000001",
                        "amount_at_issue": "25000000",
                        "raw_signal_score": "145",
                        "final_score_0_100": "59",
                        "final_route": "public_gap_only",
                        "primary_signals": "first-ever federal prime contract over $25M; one-off / one-offer / no-bid / sole-source flag; medical health staffing",
                    },
                    {
                        "candidate_id": "doc-2",
                        "entity": "LOW TEST LLC",
                        "PIID": "70TEST25C00000002",
                        "amount_at_issue": "1500000",
                        "raw_signal_score": "10",
                        "final_score_0_100": "10",
                        "final_route": "public_gap_only",
                        "primary_signals": "metadata context only",
                    },
                ],
            )

            summary = run_acquisition_plan(queue, out, top_n=1)
            self.assertEqual(summary["candidate_count"], 1)
            expected = [
                "document_acquisition_plan.csv",
                "sam_notice_candidates.csv",
                "sam_attachment_manifest.csv",
                "procurement_forecast_targets.csv",
                "state_entity_targets.csv",
                "regulated_registry_targets.csv",
                "manual_collection_tasks.md",
                "acquisition_summary.md",
            ]
            for name in expected:
                self.assertTrue((out / name).exists(), name)

            with (out / "sam_notice_candidates.csv").open(newline="", encoding="utf-8") as fh:
                rows = list(csv.DictReader(fh))
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["acquisition_status"], "manual_search_required")
            self.assertEqual(rows[0]["attachment_url"], "")
            self.assertIn("70TEST25C00000001", rows[0]["search_query"])

            manual = (out / "manual_collection_tasks.md").read_text(encoding="utf-8")
            self.assertIn("data/public_documents/justifications", manual)
            self.assertIn("DOC TEST LLC", manual)
            with (out / "document_acquisition_plan.csv").open(newline="", encoding="utf-8") as fh:
                plan = list(csv.DictReader(fh))
            self.assertIn("acquisition_priority_score", plan[0])
            self.assertIn("acquisition_priority_reasons", plan[0])
            self.assertTrue(plan[0]["acquisition_priority_reasons"])

    def test_workflow_entrypoint(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            queue = root / "queue.csv"
            out = root / "out"
            write_csv(
                queue,
                [
                    {
                        "candidate_id": "doc-3",
                        "entity": "WORKFLOW TEST LLC",
                        "PIID": "70TEST25C00000003",
                        "amount_at_issue": "12000000",
                        "raw_signal_score": "80",
                        "final_score_0_100": "59",
                        "final_route": "public_gap_only",
                        "primary_signals": "first-ever federal prime contract over $10M; construction",
                    }
                ],
            )
            workflow_main(["--core-queue", str(queue), "--output-dir", str(out), "--raw-dir", str(root / "missing_raw"), "--top-n", "1"])
            self.assertTrue((out / "acquisition_summary.md").exists())

    def test_acquisition_ranking_is_not_alphabetical_when_priority_differs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            queue = root / "queue.csv"
            out = root / "out"
            write_csv(
                queue,
                [
                    {"candidate_id": "a", "entity": "ALPHA LOW LLC", "PIID": "70A", "amount_at_issue": "1000000", "final_route": "public_gap_only", "primary_signals": "metadata context only"},
                    {"candidate_id": "z", "entity": "ZETA HIGH LLC", "PIID": "70Z", "amount_at_issue": "35000000", "final_route": "public_gap_only", "primary_signals": "first-ever federal prime contract over $25M; one-off / one-offer / no-bid / sole-source flag; unusual and compelling urgency; medical health staffing"},
                ],
            )
            summary = run_acquisition_plan(queue, out, top_n=2)
            self.assertEqual(summary["top_targets"][0]["entity"], "ZETA HIGH LLC")
            self.assertEqual(summary["alphabetical_warning"], "no")

    def test_freshness_no_bid_high_value_ranks_above_incumbent_price_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            queue = root / "queue.csv"
            out = root / "out"
            write_csv(
                queue,
                [
                    {"candidate_id": "inc", "entity": "BIG INCUMBENT LLC", "PIID": "70I", "amount_at_issue": "90000000", "final_route": "public_gap_only", "primary_signals": "price outlier only", "benign_explanation_summary": "incumbent with extensive similar federal history and many prior similar NAICS/PSC awards"},
                    {"candidate_id": "fresh", "entity": "FRESH NOBID LLC", "PIID": "70F", "amount_at_issue": "30000000", "final_route": "public_gap_only", "primary_signals": "first-ever federal prime contract over $25M; one-off / one-offer / no-bid / sole-source flag; first award in NAICS/PSC over $10M"},
                ],
            )
            summary = run_acquisition_plan(queue, out, top_n=2)
            self.assertEqual(summary["top_targets"][0]["entity"], "FRESH NOBID LLC")
            self.assertEqual(summary["excluded_price_only_count"], 1)

    def test_benign_explanation_confirmed_is_excluded_by_default(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            queue = root / "queue.csv"
            out = root / "out"
            write_csv(
                queue,
                [
                    {"candidate_id": "benign", "entity": "BENIGN LLC", "PIID": "70B", "amount_at_issue": "50000000", "final_route": "benign_explanation_confirmed", "primary_signals": "first-ever federal prime contract over $25M; no-bid", "benign_explanation_summary": "strong benign explanation"},
                    {"candidate_id": "active", "entity": "ACTIVE LLC", "PIID": "70A", "amount_at_issue": "12000000", "final_route": "public_gap_only", "primary_signals": "first-ever federal prime contract over $10M; no-bid"},
                ],
            )
            summary = run_acquisition_plan(queue, out, top_n=5)
            self.assertEqual(summary["excluded_benign_count"], 1)
            self.assertNotIn("BENIGN LLC", [row["entity"] for row in summary["top_targets"]])

    def test_price_only_excluded_unless_paired_with_high_signal_factor(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            queue = root / "queue.csv"
            out = root / "out"
            write_csv(
                queue,
                [
                    {"candidate_id": "price", "entity": "PRICE ONLY LLC", "PIID": "70P", "amount_at_issue": "70000000", "final_route": "public_gap_only", "primary_signals": "price outlier only"},
                    {"candidate_id": "price-plus", "entity": "PRICE PLUS LLC", "PIID": "70PP", "amount_at_issue": "70000000", "final_route": "public_gap_only", "primary_signals": "price outlier plus first-ever federal prime contract over $25M; no-bid"},
                ],
            )
            summary = run_acquisition_plan(queue, out, top_n=50)
            names = [row["entity"] for row in summary["top_targets"]]
            self.assertNotIn("PRICE ONLY LLC", names)
            self.assertIn("PRICE PLUS LLC", names)
            self.assertEqual(summary["excluded_price_only_count"], 1)

    def test_large_incumbent_loaded_first_ranks_below_small_new_no_bid_complex_vendor(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            queue = root / "queue.csv"
            out = root / "out"
            write_csv(
                queue,
                [
                    {"candidate_id": "gdit", "entity": "GENERAL DYNAMICS INFORMATION TECHNOLOGY, INC.", "PIID": "70G", "amount_at_issue": "95000000", "final_route": "public_gap_only", "award_history_scope": "loaded_dataset_only", "primary_signals": "first-ever federal prime contract over $25M; possible first DHS award; metadata context"},
                    {"candidate_id": "small", "entity": "NARROW BRIDGE HEALTH LLC", "PIID": "70S", "amount_at_issue": "28000000", "final_route": "public_gap_only", "award_history_scope": "loaded_dataset_only", "primary_signals": "first-ever federal prime contract over $25M; one-off / one-offer / no-bid / sole-source flag; formed under 90 days before award; medical staffing; registry missing; J&A claims prior experience; forecast says new requirement no contract"},
                ],
            )
            summary = run_acquisition_plan(queue, out, top_n=2)
            self.assertEqual(summary["top_targets"][0]["entity"], "NARROW BRIDGE HEALTH LLC")
            gdit = next(row for row in summary["top_targets"] if row["entity"].startswith("GENERAL DYNAMICS"))
            self.assertIn("obvious large integrator", gdit["deprioritization_reasons"])

    def test_utility_provider_without_non_utility_contradiction_is_deprioritized(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            queue = root / "queue.csv"
            out = root / "out"
            write_csv(
                queue,
                [
                    {"candidate_id": "util", "entity": "ALABAMA POWER COMPANY", "PIID": "70U", "amount_at_issue": "70000000", "final_route": "public_gap_only", "primary_signals": "first-ever federal prime contract over $25M; utility service metadata"},
                    {"candidate_id": "small", "entity": "SMALL URGENCY LLC", "PIID": "70N", "amount_at_issue": "12000000", "final_route": "public_gap_only", "primary_signals": "one-offer no-bid sole-source; unusual and compelling urgency; J&A claims prior experience; forecast says new requirement no contract"},
                ],
            )
            summary = run_acquisition_plan(queue, out, top_n=2)
            utility = next(row for row in summary["top_targets"] if row["entity"] == "ALABAMA POWER COMPANY")
            self.assertIn("utility/public service provider", utility["deprioritization_reasons"])
            self.assertEqual(summary["top_targets"][0]["entity"], "SMALL URGENCY LLC")

    def test_abilityone_style_provider_deprioritized_without_statutory_source_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            queue = root / "queue.csv"
            out = root / "out"
            write_csv(
                queue,
                [
                    {"candidate_id": "ab1", "entity": "SERVICESOURCE INC.", "PIID": "70A1", "amount_at_issue": "45000000", "final_route": "public_gap_only", "primary_signals": "first-ever federal prime contract over $25M; no-bid"},
                    {"candidate_id": "new", "entity": "THIN REGISTRY LLC", "PIID": "70T", "amount_at_issue": "14000000", "final_route": "public_gap_only", "primary_signals": "no-bid sole-source; security guard protective services; registry missing; SAM/state entity type mismatch"},
                ],
            )
            summary = run_acquisition_plan(queue, out, top_n=2)
            provider = next(row for row in summary["top_targets"] if row["entity"] == "SERVICESOURCE INC.")
            self.assertIn("AbilityOne/source-provider", provider["deprioritization_reasons"])
            self.assertEqual(summary["top_targets"][0]["entity"], "THIN REGISTRY LLC")

    def test_unverified_first_federal_status_does_not_get_full_points_or_label(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            queue = root / "queue.csv"
            out = root / "out"
            write_csv(
                queue,
                [
                    {"candidate_id": "loaded", "entity": "LOADED FIRST LLC", "PIID": "70L", "amount_at_issue": "30000000", "final_route": "public_gap_only", "award_history_scope": "loaded_dataset_only", "primary_signals": "first-ever federal prime contract over $25M; no-bid"},
                    {"candidate_id": "full", "entity": "CONFIRMED FIRST LLC", "PIID": "70C", "amount_at_issue": "30000000", "final_route": "public_gap_only", "award_history_scope": "full_usaspending_entity_history", "first_federal_claim_confidence": "high", "primary_signals": "first-ever federal prime contract over $25M; no-bid"},
                ],
            )
            summary = run_acquisition_plan(queue, out, top_n=2)
            loaded = next(row for row in summary["top_targets"] if row["entity"] == "LOADED FIRST LLC")
            full = next(row for row in summary["top_targets"] if row["entity"] == "CONFIRMED FIRST LLC")
            self.assertIn("possible first in loaded data", loaded["acquisition_priority_reasons"])
            self.assertNotIn("confirmed first federal prime", loaded["acquisition_priority_reasons"])
            self.assertIn("confirmed first federal prime contract over $25M", full["acquisition_priority_reasons"])
            self.assertGreater(int(full["acquisition_priority_score"]), int(loaded["acquisition_priority_score"]))

    def test_manual_reason_strings_use_possible_first_in_loaded_data(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            queue = root / "queue.csv"
            out = root / "out"
            write_csv(
                queue,
                [{"candidate_id": "loaded", "entity": "LOADED LABEL LLC", "PIID": "70LL", "amount_at_issue": "26000000", "final_route": "public_gap_only", "primary_signals": "first-ever federal prime contract over $25M; no-bid"}],
            )
            run_acquisition_plan(queue, out, top_n=1)
            manual = (out / "manual_collection_tasks.md").read_text(encoding="utf-8")
            self.assertIn("possible first in loaded data", manual)
            self.assertNotIn("first federal prime contract over $25M", manual)

    def test_regulated_construction_priority_requires_registry_check_or_high_confidence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            queue = root / "queue.csv"
            out = root / "out"
            write_csv(
                queue,
                [
                    {"candidate_id": "plain", "entity": "PLAIN CONSTRUCTION LLC", "PIID": "70P", "amount_at_issue": "2000000", "final_route": "public_gap_only", "primary_signals": "construction renovation metadata context"},
                    {"candidate_id": "licensed", "entity": "LICENSED CONTRACTOR LLC", "PIID": "70LC", "amount_at_issue": "15000000", "final_route": "public_gap_only", "primary_signals": "construction contractor license missing; no-bid; first-ever federal prime contract over $25M"},
                ],
            )
            summary = run_acquisition_plan(queue, out, top_n=2)
            plain = next(row for row in summary["top_targets"] if row["entity"] == "PLAIN CONSTRUCTION LLC")
            licensed = next(row for row in summary["top_targets"] if row["entity"] == "LICENSED CONTRACTOR LLC")
            self.assertEqual(plain["registry_check_required"], "no")
            self.assertEqual(plain["regulated_category_confidence"], "low")
            self.assertEqual(licensed["registry_check_required"], "yes")
            self.assertIn(licensed["regulated_category_confidence"], {"high", "medium"})


if __name__ == "__main__":
    unittest.main()
