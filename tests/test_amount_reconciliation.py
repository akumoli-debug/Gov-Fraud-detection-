from __future__ import annotations

import sys
import unittest
from pathlib import Path

import pandas as pd


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.amount_reconciliation import reconcile_row
from src.triage_features import add_amount_features


class AmountReconciliationTests(unittest.TestCase):
    def test_borealis_tet_style_relationship_contamination_is_corrected(self) -> None:
        row = {
            "candidate_id": "relationship-test",
            "candidate_type": "relationship",
            "prime_awardee_name": "BOREALIS ENTERPRISES LLC",
            "subawardee_name": "TET TITAN ELECTRIC TEXAS LLC",
            "prime_award_unique_key": "CONT_AWD_70B01C23C00000130_7014_-NONE-_-NONE-",
            "subaward_amount": "330750",
            "best_available_prime_value": "5000000",
            "amount_at_issue": "24907591.63",
            "amount_at_issue_source": "entity_aggregate",
            "amount_at_issue_award_key": "CONT_AWD_70B01C23C00000142_7014_-NONE-_-NONE-",
            "amount_at_issue_piid": "70B01C23C00000142",
        }
        corrected, warning = reconcile_row(row)
        self.assertEqual(float(corrected["amount_at_issue"]), 330750.0)
        self.assertEqual(corrected["amount_at_issue_award_key"], row["prime_award_unique_key"])
        self.assertEqual(corrected["amount_at_issue_piid"], "70B01C23C00000130")
        self.assertEqual(corrected["amount_reconciliation_status"], "mismatch")
        self.assertIsNotNone(warning)
        self.assertIn("different award key/piid", warning["warning"])

    def test_valid_same_award_relationship_uses_subaward_amount(self) -> None:
        row = {
            "candidate_id": "relationship-valid",
            "candidate_type": "relationship",
            "prime_award_unique_key": "CONT_AWD_70TEST25F0001_7000_-NONE-_-NONE-",
            "subawardee_name": "Sub LLC",
            "subaward_amount": "1200000",
            "best_available_prime_value": "5000000",
            "amount_at_issue": "5000000",
            "amount_at_issue_award_key": "CONT_AWD_70TEST25F0001_7000_-NONE-_-NONE-",
        }
        corrected, warning = reconcile_row(row)
        self.assertEqual(float(corrected["amount_at_issue"]), 1_200_000.0)
        self.assertEqual(float(corrected["prime_award_total_for_matched_key"]), 5_000_000.0)
        self.assertEqual(corrected["amount_at_issue_source"], "subaward_amount")
        self.assertEqual(corrected["amount_reconciliation_status"], "corrected")
        self.assertIsNotNone(warning)
        self.assertIn("same-award prime total", warning["warning"])

    def test_prime_only_candidate_can_use_prime_total(self) -> None:
        corrected, warning = reconcile_row(
            {
                "candidate_id": "prime-1",
                "candidate_type": "prime",
                "contract_award_unique_key": "CONT_AWD_70TEST25C0002_7000_-NONE-_-NONE-",
                "best_available_value": "4200000",
            }
        )
        self.assertEqual(float(corrected["amount_at_issue"]), 4_200_000.0)
        self.assertEqual(corrected["amount_at_issue_source"], "prime_award_total/current/potential")
        self.assertIsNone(warning)

    def test_entity_aggregate_is_not_labeled_relationship_amount(self) -> None:
        corrected, warning = reconcile_row(
            {
                "candidate_id": "entity-1",
                "candidate_type": "entity",
                "entity_name": "Aggregate LLC",
                "award_count": "3",
                "total_dollars": "9000000",
            }
        )
        self.assertEqual(float(corrected["amount_at_issue"]), 9_000_000.0)
        self.assertEqual(corrected["amount_at_issue_source"], "entity_aggregate")
        self.assertEqual(corrected["amount_at_issue_basis"], "aggregate across 3 awards")
        self.assertEqual(corrected["amount_at_issue_award_key"], "")
        self.assertIsNone(warning)

    def test_missing_relationship_award_key_is_unresolved(self) -> None:
        corrected, warning = reconcile_row(
            {
                "candidate_id": "relationship-missing",
                "candidate_type": "relationship",
                "subawardee_name": "Sub LLC",
                "subaward_amount": "1250000",
            }
        )
        self.assertEqual(corrected["amount_reconciliation_status"], "unresolved")
        self.assertIsNotNone(warning)
        self.assertIn("missing award-key provenance", warning["warning"])

    def test_scoring_amount_features_use_relationship_subaward_amount(self) -> None:
        df = pd.DataFrame(
            [
                {
                    "candidate_id": "relationship-test",
                    "candidate_type": "relationship",
                    "prime_award_unique_key": "AWARD-A",
                    "subawardee_name": "Sub LLC",
                    "subaward_amount": "330750",
                    "best_available_prime_value": "24907591.63",
                }
            ]
        )
        scored = add_amount_features(df, min_award_amount=1_000_000)
        self.assertEqual(float(scored["best_award_amount"].iloc[0]), 330750.0)
        self.assertFalse(bool(scored["amount_meets_min_award"].iloc[0]))


if __name__ == "__main__":
    unittest.main()
