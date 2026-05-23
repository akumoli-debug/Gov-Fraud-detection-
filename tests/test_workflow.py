from __future__ import annotations

import sys
import unittest
from pathlib import Path

import pandas as pd


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from workflows.run_subaward_network_triage import add_relationship_features


class WorkflowGuardrailTests(unittest.TestCase):
    def test_duplicate_self_subaward_row_is_preserved_but_excluded(self) -> None:
        subawards = pd.DataFrame(
            [
                {
                    "prime_award_unique_key": "AWARD-1",
                    "subaward_number": "06M",
                    "subaward_amount": "6895288.67",
                    "subaward_action_date": "2022-10-01",
                    "prime_awardee_uei": "PRIMEUEI",
                    "subawardee_uei": "WSEZME8NNBA8",
                    "prime_awardee_name": "Prime",
                    "subawardee_name": "Sub",
                },
                {
                    "prime_award_unique_key": "AWARD-1",
                    "subaward_number": "06M",
                    "subaward_amount": "6895288.67",
                    "subaward_action_date": "2022-10-01",
                    "prime_awardee_uei": "PRIMEUEI",
                    "subawardee_uei": "PRIMEUEI",
                    "prime_awardee_name": "Prime",
                    "subawardee_name": "Prime",
                },
            ]
        )
        prime_agg = pd.DataFrame(
            [
                {
                    "contract_award_unique_key": "AWARD-1",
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


if __name__ == "__main__":
    unittest.main()
