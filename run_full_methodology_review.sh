#!/usr/bin/env bash
set -euo pipefail

echo "=== Repo ==="
pwd

echo "=== Step 1: Check worklist ==="
python3 - <<'PY'
import pandas as pd
from pathlib import Path

p = Path("outputs/public_corroboration_worklist.csv")
if not p.exists():
    raise SystemExit("Missing outputs/public_corroboration_worklist.csv")

df = pd.read_csv(p)
print("Worklist rows:", len(df))
print("Columns:", list(df.columns)[:20])
PY

echo "=== Step 2: Run full public corroboration with resume ==="
mkdir -p outputs/live_full_methodology_hardened

if command -v caffeinate >/dev/null 2>&1; then
  caffeinate -dimsu python3 workflows/run_public_corroboration.py \
    --worklist outputs/public_corroboration_worklist.csv \
    --output-dir outputs/live_full_methodology_hardened \
    --sleep-seconds 1.0 \
    --resume 2>&1 | tee -a outputs/live_full_methodology_hardened/run.log
else
  python3 workflows/run_public_corroboration.py \
    --worklist outputs/public_corroboration_worklist.csv \
    --output-dir outputs/live_full_methodology_hardened \
    --sleep-seconds 1.0 \
    --resume 2>&1 | tee -a outputs/live_full_methodology_hardened/run.log
fi

echo "=== Step 3: Check public corroboration progress ==="
python3 - <<'PY'
import pandas as pd
from pathlib import Path

worklist = pd.read_csv("outputs/public_corroboration_worklist.csv")
print("Total worklist rows:", len(worklist))

enriched_path = Path("outputs/live_full_methodology_hardened/public_corroboration_enriched.csv")
evidence_path = Path("outputs/live_full_methodology_hardened/public_corroboration_evidence.jsonl")

if enriched_path.exists():
    enriched = pd.read_csv(enriched_path)
    print("Enriched rows:", len(enriched))
    if "candidate_id" in enriched.columns:
        print("Unique candidates enriched:", enriched["candidate_id"].astype(str).nunique())
else:
    print("No enriched CSV yet")

if evidence_path.exists():
    with open(evidence_path, "r", encoding="utf-8") as f:
        print("Evidence records:", sum(1 for _ in f))
else:
    print("No evidence JSONL yet")
PY

echo "=== Step 4: Run automatic reviewer with DHS + \$1M threshold ==="
python3 workflows/run_automatic_review.py \
  --input-dir outputs/live_full_methodology_hardened \
  --master-candidates outputs/master_candidates.csv \
  --worklist outputs/public_corroboration_worklist.csv \
  --output-dir outputs/reviewer_full_methodology_hardened_1m \
  --strict-safety \
  --min-high-priority-amount 1000000

echo "=== Step 5: Create top 10 DHS high-priority file ==="
python3 - <<'PY'
import pandas as pd
from pathlib import Path

base = Path("outputs/reviewer_full_methodology_hardened_1m")

path = base / "high_priority_dhs_agency_file_review.csv"
if not path.exists():
    path = base / "high_priority_agency_file_review.csv"

if not path.exists():
    raise SystemExit("No high-priority review CSV found.")

df = pd.read_csv(path)

sort_cols = [
    c for c in [
        "ardent_style_stack_score",
        "high_suspicion_score",
        "priority_score",
        "amount_at_issue",
        "anomaly_score",
        "tier2_eligible_evidence_count",
    ]
    if c in df.columns
]

if sort_cols:
    df = df.sort_values(sort_cols, ascending=[False] * len(sort_cols))

top = df.head(10)
out = base / "top_10_dhs_high_priority_after_full_review.csv"
top.to_csv(out, index=False)

print(top.to_string(index=False))
print(f"\nWrote {out}")
PY

echo "=== Done ==="
echo "Outputs:"
ls -lh outputs/reviewer_full_methodology_hardened_1m | head -50
