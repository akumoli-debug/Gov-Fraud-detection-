from __future__ import annotations

import json
import unittest
from pathlib import Path

from src.reviewer.public_document_autocollect import classify_result_relationship, direct_or_related
from src.reviewer.sam_api_client import (
    SamApiAttempt,
    SamApiClient,
    SamApiQuotaError,
    classify_contract_award_context,
    extract_contract_award_fields,
    fiscal_year_from_identifier,
    opportunity_date_window,
)
from workflows.debug_sam_api_lookup import build_summary


FIXTURE = Path(__file__).resolve().parent / "fixtures" / "sam_known_positive_award_alutiiq.json"


class RecordingSamClient(SamApiClient):
    def __init__(self) -> None:
        super().__init__("test-key", prefer_curl=False)
        self.recorded: list[tuple[str, str, dict[str, object]]] = []

    def _attempt_json(self, family: str, purpose: str, url: str, params: dict[str, object]) -> SamApiAttempt:
        self.recorded.append((family, purpose, params))
        payload = {"data": []}
        return SamApiAttempt(
            family=family,
            purpose=purpose,
            url=url,
            redacted_url=url,
            http_status=200,
            response_bytes=2,
            top_level_keys=["data"],
            result_count=0,
            payload=payload,
            raw_response=b"{}",
        )


class SamApiClientTests(unittest.TestCase):
    def load_fixture(self) -> dict[str, object]:
        return json.loads(FIXTURE.read_text(encoding="utf-8"))

    def test_contract_award_parser_extracts_known_positive_fields(self) -> None:
        fields = extract_contract_award_fields(self.load_fixture())
        self.assertEqual(fields["piid"], "HSCG2317JPFP022")
        self.assertEqual(fields["referenced_idv"], "HSCG2317DPGC002")
        self.assertEqual(fields["uei"], "KE2XM24AMAG8")
        self.assertEqual(fields["cage"], "6YRV5")
        self.assertEqual(fields["competition"], "FULL AND OPEN COMPETITION AFTER EXCLUSION OF SOURCES")
        self.assertEqual(fields["number_of_offers"], "8")
        self.assertEqual(fields["set_aside"], "8A COMPETED")

    def test_known_positive_is_benign_procurement_context(self) -> None:
        self.assertEqual(classify_contract_award_context(self.load_fixture()), "benign_procurement_context")

    def test_related_p022_is_not_direct_evidence_for_p024(self) -> None:
        candidate = {
            "PIID": "HSCG2317JPFP024",
            "referenced_idv": "HSCG2317DPGC002",
            "UEI": "KE2XM24AMAG8",
            "CAGE": "6YRV5",
            "entity": "ALUTIIQ ADVANCED SECURITY SOLUTIONS, LLC",
        }
        result = self.load_fixture()
        self.assertEqual(classify_result_relationship(result, candidate), "related_award_family_context")
        self.assertEqual(direct_or_related(result, candidate), "related")

    def test_contract_award_search_uses_award_domain_params_without_extract_format(self) -> None:
        client = RecordingSamClient()
        client.search_contract_awards(
            piid="HSCG2317JPFP022",
            referenced_idv="HSCG2317DPGC002",
            uei="KE2XM24AMAG8",
            cage="6YRV5",
            legal_name="ALUTIIQ ADVANCED SECURITY SOLUTIONS, LLC",
            max_results=10,
        )
        params = [entry[2] for entry in client.recorded if entry[0] == "contract_awards"]
        self.assertTrue(any(row.get("piid") == "HSCG2317JPFP022" for row in params))
        self.assertTrue(any(row.get("referencedIdvPiid") == "HSCG2317DPGC002" for row in params))
        self.assertTrue(any(row.get("awardeeUniqueEntityId") == "KE2XM24AMAG8" for row in params))
        self.assertTrue(any(row.get("awardeeCageCode") == "6YRV5" for row in params))
        self.assertTrue(any(row.get("awardeeLegalBusinessName") == "ALUTIIQ ADVANCED SECURITY SOLUTIONS, LLC" for row in params))
        self.assertFalse(any("format" in row for row in params))

    def test_entity_search_prioritizes_uei_and_includes_cage_and_name(self) -> None:
        client = RecordingSamClient()
        client.search_entities(uei="KE2XM24AMAG8", cage="6YRV5", legal_name="ALUTIIQ ADVANCED SECURITY SOLUTIONS, LLC")
        params = [entry[2] for entry in client.recorded if entry[0] == "entity"]
        self.assertEqual(params[0].get("ueiSAM"), "KE2XM24AMAG8")
        self.assertTrue(any(row.get("cageCode") == "6YRV5" for row in params))
        self.assertTrue(any(row.get("legalBusinessName") == "ALUTIIQ ADVANCED SECURITY SOLUTIONS, LLC" for row in params))

    def test_opportunity_window_infers_fiscal_year_from_piid_not_agency_code(self) -> None:
        self.assertEqual(fiscal_year_from_identifier("HSCG2317JPFP022"), 2017)
        self.assertEqual(opportunity_date_window(piid="HSCG2317JPFP022"), {"postedFrom": "10/01/2016", "postedTo": "09/30/2017"})

    def test_all_throttled_attempts_raise_quota_error(self) -> None:
        client = RecordingSamClient()

        def throttled(family: str, purpose: str, url: str, params: dict[str, object]) -> SamApiAttempt:
            return SamApiAttempt(
                family=family,
                purpose=purpose,
                url=url,
                redacted_url=url,
                http_status=429,
                response_bytes=10,
                top_level_keys=["message"],
                result_count=0,
                payload={"message": "Message throttled out", "nextAccessTime": "2026-May-24 00:00:00+0000 UTC"},
                raw_response=b"{}",
                error_message="Message throttled out; next access time: 2026-May-24 00:00:00+0000 UTC",
            )

        client._attempt_json = throttled  # type: ignore[method-assign]
        with self.assertRaises(SamApiQuotaError):
            client.search_contract_awards(piid="HSCG2317JPFP022", max_results=10)

    def test_debug_summary_marks_all_quota_attempts_as_retry_condition(self) -> None:
        rows = [
            {
                "endpoint_family": "contract_awards",
                "http_status": "429",
                "error_message": "Message throttled out; next access time: 2026-May-25 00:00:00+0000 UTC",
            },
            {
                "endpoint_family": "entity",
                "http_status": "429",
                "error_message": "Message throttled out; next access time: 2026-May-25 00:00:00+0000 UTC",
            },
        ]
        summary = build_summary(rows, {"contract_awards": [], "entity": [], "opportunities": [], "exclusions": []})
        self.assertIn("SAM API quota/access limited all attempts: yes", summary)
        self.assertIn("Next SAM API access time reported: 2026-May-25 00:00:00+0000 UTC", summary)
        self.assertIn("not public-record concern evidence", summary)


if __name__ == "__main__":
    unittest.main()
