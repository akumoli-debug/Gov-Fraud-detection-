from __future__ import annotations

import sys
import unittest
from pathlib import Path

import pandas as pd


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.triage_features import add_typology_scoring


class ScoringGuardrailTests(unittest.TestCase):
    def test_zero_dollar_subaward_suppresses_ratio_scoring(self) -> None:
        df = add_typology_scoring(
            pd.DataFrame(
                [
                    {
                        "candidate_id": "zero",
                        "awarding_agency_name": "DHS",
                        "best_award_amount": "1000000",
                        "subaward_amount": "0",
                        "same_uei_zero_dollar_data_quality_artifact": True,
                        "pass_through_review_flag": True,
                        "subaward_to_prime_ratio": "1.0",
                    }
                ]
            )
        )
        names = df["scoring_feature_names"].iloc[0]
        self.assertIn("zero_dollar_subaward_record", names)
        self.assertIn("same_uei_zero_dollar_data_quality_artifact", names)
        self.assertNotIn("subaward_ratio_over_50_percent", names)
        self.assertNotIn("pass_through_review", names)

    def test_operating_reality_positive_effect_requires_hard_anomaly(self) -> None:
        base = pd.DataFrame(
            [
                {
                    "candidate_id": "soft",
                    "awarding_agency_name": "DHS",
                    "best_award_amount": "2000000",
                    "operating_reality_score": 20,
                },
                {
                    "candidate_id": "hard",
                    "awarding_agency_name": "DHS",
                    "best_award_amount": "2000000",
                    "operating_reality_score": 20,
                    "subaward_to_prime_ratio_deduped": "0.60",
                    "pass_through_review_flag": True,
                },
            ]
        )
        scored = add_typology_scoring(base)
        effects = dict(zip(scored["candidate_id"], scored["operating_reality_priority_effect"], strict=False))
        self.assertEqual(float(effects["soft"]), 0.0)
        self.assertEqual(float(effects["hard"]), 20.0)


if __name__ == "__main__":
    unittest.main()
