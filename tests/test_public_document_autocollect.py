from __future__ import annotations

import csv
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.reviewer.public_document_autocollect import build_query_attempts, classify_attachment, direct_or_related, run_autocollect


class MockSamClient:
    def __init__(self, *, key: bool = True, with_attachment: bool = True) -> None:
        self.key = key
        self.with_attachment = with_attachment
        self.download_calls: list[str] = []

    def has_key(self) -> bool:
        return self.key

    def search_opportunities(self, query: str, **kwargs):
        if "70TEST" not in query and "TEST VENDOR" not in query:
            return []
        result = {
            "noticeId": "abc-123",
            "title": "Test Notice",
            "solicitationNumber": "70TEST25C0001",
            "department": "Department of Homeland Security",
            "office": "Test Office",
            "postedDate": "2025-01-01",
            "type": "Award Notice",
            "description": "Public test notice.",
            "naicsCode": "541611",
            "classificationCode": "R499",
            "uiLink": "https://sam.gov/opp/abc/view",
        }
        if self.with_attachment:
            result["resourceLinks"] = ["https://sam.gov/api/prod/opps/v3/opportunities/resources/files/ja.pdf"]
        return [result]

    def search_contract_awards(self, **kwargs):
        return [{"piid": "70TEST25C0001", "awardeeName": "TEST VENDOR LLC", "ueiSAM": "ABC123", "numberOfOffersReceived": "1"}]

    def search_entities(self, **kwargs):
        return [{"legalBusinessName": "TEST VENDOR LLC", "ueiSAM": "ABC123", "cageCode": "1ABC2", "entityType": "Business"}]

    def search_exclusions(self, **kwargs):
        return []

    def download(self, url: str):
        self.download_calls.append(url)
        return type("Downloaded", (), {"url": url, "content": b"%PDF-not-real", "content_type": "application/pdf"})()


class MockNoAwardClient(MockSamClient):
    def search_contract_awards(self, **kwargs):
        return []


def write_plan(path: Path) -> None:
    rows = [
        {
            "acquisition_priority_rank": "1",
            "candidate_id": "cand-1",
            "entity": "TEST VENDOR LLC",
            "PIID": "70TEST25C0001",
            "referenced_idv": "70TESTIDV",
            "amount": "25000000",
            "DHS component": "U.S. Customs and Border Protection",
            "NAICS": "541611",
            "PSC": "R499",
            "acquisition_priority_reasons": "possible J&A/justification needed",
            "selected_for_manual_collection": "yes",
            "evidence_gap": "J&A/justification",
        }
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


class PublicDocumentAutocollectTests(unittest.TestCase):
    def test_query_generation_includes_required_terms(self) -> None:
        candidate = {"PIID": "70TEST25C0001", "entity": "TEST VENDOR LLC", "referenced_idv": "70TESTIDV", "DHS component": "ICE", "NAICS": "541611", "PSC": "R499"}
        queries = [row["query"] for row in build_query_attempts(candidate)]
        self.assertIn("70TEST25C0001", queries)
        self.assertIn('"70TEST25C0001" "TEST VENDOR LLC"', queries)
        self.assertIn("70TESTIDV", queries)
        self.assertIn('"TEST VENDOR LLC" "J&A"', queries)
        self.assertIn('"TEST VENDOR LLC" "sole source"', queries)

    def test_attachment_classifier_routes_ja(self) -> None:
        self.assertEqual(classify_attachment("Redacted_J&A_sole_source.pdf"), "sole_source_justification")
        self.assertEqual(classify_attachment("sources_sought_notice.pdf"), "sources_sought")

    def test_exact_piid_match_is_direct_and_idv_only_is_related(self) -> None:
        candidate = {"PIID": "70TEST25C0001", "referenced_idv": "70TESTIDV"}
        self.assertEqual(direct_or_related({"solicitationNumber": "70TEST25C0001"}, candidate), "direct")
        self.assertEqual(direct_or_related({"referencedIDVPIID": "70TESTIDV"}, candidate), "related")

    def test_autocollect_writes_metadata_sidecars_and_downloads_ja(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plan = root / "plan.csv"
            write_plan(plan)
            summary = run_autocollect(plan, root / "public_documents", root / "manifest", top_n=1, client=MockSamClient(), sleep_seconds=0)
            self.assertEqual(summary["notices_found"], 1)
            self.assertEqual(summary["attachments_downloaded"], 1)
            self.assertEqual(summary["jas_downloaded"], 1)
            self.assertEqual(summary["award_records_found"], 1)
            self.assertEqual(summary["entity_records_found"], 1)
            self.assertEqual(summary["exclusions_searched"], 1)
            self.assertTrue((root / "manifest" / "autocollection_manifest.csv").exists())
            self.assertTrue(list((root / "public_documents" / "justifications").glob("*.pdf")))
            self.assertTrue(list((root / "public_documents" / "other").glob("*sam_award*.txt")))

    def test_failures_create_manual_fallback_tasks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plan = root / "plan.csv"
            write_plan(plan)
            summary = run_autocollect(plan, root / "public_documents", root / "manifest", top_n=1, client=MockSamClient(key=False), sleep_seconds=0)
            self.assertEqual(summary["failure_count"], 1)
            tasks = (root / "manifest" / "manual_fallback_tasks.md").read_text(encoding="utf-8")
            self.assertIn("exact PIID not found", tasks)
            self.assertIn("SAM_API_KEY", tasks)
            self.assertIn("https://sam.gov/search/", tasks)

    def test_dry_run_writes_planned_queries_and_downloads_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plan = root / "plan.csv"
            write_plan(plan)
            client = MockSamClient()
            summary = run_autocollect(plan, root / "public_documents", root / "manifest", top_n=1, dry_run=True, client=client, sleep_seconds=0)
            self.assertEqual(summary["attachments_downloaded"], 0)
            self.assertEqual(client.download_calls, [])
            manifest = (root / "manifest" / "autocollection_manifest.csv").read_text(encoding="utf-8")
            self.assertIn("planned_query", manifest)
            self.assertIn("dry_run", manifest)

    def test_pdf_extraction_failure_does_not_crash(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plan = root / "plan.csv"
            write_plan(plan)
            with patch("src.reviewer.public_document_autocollect.write_pdf_sidecar", return_value={"parse_status": "pdf_downloaded_text_extraction_failed"}):
                summary = run_autocollect(plan, root / "public_documents", root / "manifest", top_n=1, client=MockSamClient(), sleep_seconds=0)
            self.assertEqual(summary["attachments_downloaded"], 1)
            manifest = (root / "manifest" / "autocollection_manifest.csv").read_text(encoding="utf-8")
            self.assertIn("pdf_downloaded_text_extraction_failed", manifest)

    def test_rerun_core_is_not_called_unless_requested(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plan = root / "plan.csv"
            write_plan(plan)
            with patch("src.reviewer.public_document_autocollect.subprocess.run") as mocked:
                run_autocollect(plan, root / "public_documents", root / "manifest", top_n=1, client=MockSamClient(), sleep_seconds=0)
            mocked.assert_not_called()
            with patch("src.reviewer.public_document_autocollect.subprocess.run") as mocked:
                run_autocollect(plan, root / "public_documents2", root / "manifest2", top_n=1, client=MockSamClient(), sleep_seconds=0, rerun_core=True, run_core_command=["python3", "fake.py"])
            mocked.assert_called_once()

    def test_local_award_fallback_prevents_award_not_found_label(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plan = root / "plan.csv"
            raw = root / "raw"
            raw.mkdir()
            write_plan(plan)
            with (raw / "awards.csv").open("w", newline="", encoding="utf-8") as fh:
                writer = csv.DictWriter(fh, fieldnames=["award_id_piid", "recipient_name", "total_dollars_obligated"])
                writer.writeheader()
                writer.writerow({"award_id_piid": "70TEST25C0001", "recipient_name": "TEST VENDOR LLC", "total_dollars_obligated": "1000"})
            summary = run_autocollect(plan, root / "public_documents", root / "manifest", top_n=1, client=MockNoAwardClient(), sleep_seconds=0, raw_dir=raw)
            manifest = (root / "manifest" / "autocollection_manifest.csv").read_text(encoding="utf-8")
            failures = (root / "manifest" / "autocollection_failures.csv").read_text(encoding="utf-8")
            self.assertIn("local_usaspending_or_fpds_export", manifest)
            self.assertIn("award_linkage_only", manifest)
            self.assertIn("sam_award_api_zero_local_award_available", failures)
            self.assertNotIn(",award_not_found,", failures)
            self.assertEqual(summary["award_records_found"], 1)


if __name__ == "__main__":
    unittest.main()
