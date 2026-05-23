from __future__ import annotations

import sys
import unittest
from pathlib import Path

import pandas as pd


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.reviewer.ardent_profile_scorer import (
    DERIVABLE_SIGNALS,
    DISCLAIMER,
    HIGH_SUSPICION_MIN_CATEGORIES,
    HIGH_SUSPICION_MIN_SIGNALS,
    score_dataframe,
    select_top_candidates,
)


def _row(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "amount_at_issue_piid": "70BENIGN25C0001",
        "award_id_piid": "70BENIGN25C0001",
        "recipient_uei_first_non_empty": "BENIGN111111",
        "recipient_name_first_non_empty": "Established Federal Vendor Inc",
        "recipient_parent_uei_first_non_empty": "BENIGN111111",
        "recipient_parent_name_first_non_empty": "Established Federal Vendor Inc",
        "awarding_agency_name_first_non_empty": "Department of Homeland Security",
        "awarding_sub_agency_name_first_non_empty": "Federal Emergency Management Agency",
        "extent_competed_first_non_empty": "FULL AND OPEN COMPETITION",
        "type_of_set_aside_first_non_empty": "NO SET ASIDE USED",
        "number_of_offers_received_first_non_empty": "5",
        "type_of_contract_pricing_first_non_empty": "FIRM FIXED PRICE",
        "award_type_first_non_empty": "DEFINITIVE CONTRACT",
        "contracting_officers_determination_of_business_size_first_non_empty": "OTHER THAN SMALL BUSINESS",
        "naics_code_first_non_empty": "541512",
        "naics_description_first_non_empty": "COMPUTER SYSTEMS DESIGN SERVICES",
        "product_or_service_code_first_non_empty": "D316",
        "product_or_service_code_description_first_non_empty": "IT AND TELECOM- ENTERPRISE SECURITY",
        "recipient_address_line_1_first_non_empty": "100 MAIN ST",
        "transaction_count": "1",
        "first_action_date": "2026-01-15",
        "latest_action_date": "2026-01-15",
        "best_available_value": "950000",
        "amount_at_issue": "950000",
    }
    base.update(overrides)
    return base


def _ardent_like_row(**overrides: object) -> dict[str, object]:
    """Synthetic row matching most of the Ardent-profile signals."""
    base = _row(
        amount_at_issue_piid="70CDCR26C00000003",
        award_id_piid="70CDCR26C00000003",
        recipient_uei_first_non_empty="SHELLUEISYNTH",
        recipient_name_first_non_empty="Shell Group LLC",
        recipient_parent_uei_first_non_empty="",
        recipient_parent_name_first_non_empty="",
        awarding_sub_agency_name_first_non_empty="U.S. Immigration and Customs Enforcement",
        extent_competed_first_non_empty="NOT COMPETED",
        type_of_set_aside_first_non_empty="URGENCY",
        number_of_offers_received_first_non_empty="1",
        award_type_first_non_empty="LETTER CONTRACT",
        contracting_officers_determination_of_business_size_first_non_empty="",
        naics_code_first_non_empty="621498",
        naics_description_first_non_empty="ALL OTHER OUTPATIENT CARE CENTERS",
        product_or_service_code_first_non_empty="Q201",
        product_or_service_code_description_first_non_empty="MEDICAL- GENERAL HEALTHCARE",
        recipient_address_line_1_first_non_empty="123 ANY ST PMB 200",
        transaction_count="7",
        first_action_date="2026-01-10",
        latest_action_date="2026-09-30",
        best_available_value="32400000",
        amount_at_issue="32400000",
    )
    base.update(overrides)
    return base


class TestArdentProfileScorer(unittest.TestCase):
    def test_benign_candidate_scores_low(self) -> None:
        # Build a population with many awards from the same established vendor so
        # the vendor-history lookups do not falsely light up A1/A2 for the benign row.
        rows: list[dict[str, object]] = []
        for i in range(10):
            rows.append(_row(amount_at_issue_piid=f"70BENIGN25C{i:04d}", award_id_piid=f"70BENIGN25C{i:04d}"))
        df = pd.DataFrame(rows)
        scored = score_dataframe(df)
        result = scored.iloc[0]
        self.assertFalse(bool(result["ardent_profile_high_suspicion"]),
                         msg=f"Benign row should not be high_suspicion; lit={result['ardent_profile_lit_signals']}")
        # Benign should not light the core sole-source / urgency or one-offer signals.
        self.assertFalse(bool(result["B1_sole_source_or_urgency_authority"]))
        self.assertFalse(bool(result["B2_one_offer_received"]))
        self.assertFalse(bool(result["A1_no_prior_prime_history"]),
                         msg="Vendor with multiple loaded awards should not light A1")
        self.assertLess(int(result["ardent_profile_score"]), 40,
                        msg=f"Benign row score should be modest; got {result['ardent_profile_score']}")

    def test_ardent_like_candidate_lights_core_signals(self) -> None:
        df = pd.DataFrame([_ardent_like_row()])
        scored = score_dataframe(df)
        result = scored.iloc[0]
        lit = set((result["ardent_profile_lit_signals"] or "").split("; "))
        # Core signals from the methodology.
        for core in (
            "A1_no_prior_prime_history",
            "A2_no_prior_subaward_history_needs_live_check",
            "B1_sole_source_or_urgency_authority",
            "B2_one_offer_received",
            "D4_subcontracting_plan_missing_subawards",
            "E1_mission_critical_psc_naics",
            "E2_large_single_vendor_exposure",
        ):
            self.assertIn(core, lit, msg=f"expected {core} in lit signals: {lit}")
        self.assertGreaterEqual(int(result["ardent_profile_score"]), 60,
                                msg=f"Ardent-like row should score >=60: actual={result['ardent_profile_score']}")
        self.assertTrue(bool(result["ardent_profile_high_suspicion"]),
                        msg=f"Ardent-like row should be high_suspicion; lit={lit}")
        # High-suspicion gate sanity.
        cats = result["ardent_profile_lit_categories"]
        self.assertGreaterEqual(len(set(cats)), HIGH_SUSPICION_MIN_CATEGORIES,
                                msg=f"expected >={HIGH_SUSPICION_MIN_CATEGORIES} categories, got {cats}")

    def test_disclaimer_is_attached(self) -> None:
        df = pd.DataFrame([_row()])
        scored = score_dataframe(df)
        self.assertEqual(scored.iloc[0]["ardent_profile_disclaimer"], DISCLAIMER)
        # The disclaimer must NOT assert fraud / criminal / guilt as findings.
        # It correctly uses the word "fraud" only to say these are NOT fraud findings.
        self.assertIn("not fraud findings", DISCLAIMER.lower())
        self.assertNotIn("confirmed fraud", DISCLAIMER.lower())
        self.assertNotIn("criminal", DISCLAIMER.lower())
        self.assertNotIn("guilty", DISCLAIMER.lower())

    def test_select_top_candidates_orders_by_score(self) -> None:
        df = pd.DataFrame([_row(), _ardent_like_row()])
        scored = score_dataframe(df)
        top = select_top_candidates(scored, top_n=2)
        self.assertEqual(len(top), 2)
        scores = pd.to_numeric(top["ardent_profile_score"], errors="coerce").tolist()
        self.assertGreaterEqual(scores[0], scores[1])
        # The Ardent-like row should be first.
        self.assertEqual(top.iloc[0]["recipient_uei_first_non_empty"], "SHELLUEISYNTH")

    def test_empty_dataframe_handled(self) -> None:
        scored = score_dataframe(pd.DataFrame())
        for sig in DERIVABLE_SIGNALS:
            self.assertIn(sig, scored.columns)
        self.assertIn("ardent_profile_score", scored.columns)
        self.assertEqual(len(scored), 0)


if __name__ == "__main__":
    unittest.main()
