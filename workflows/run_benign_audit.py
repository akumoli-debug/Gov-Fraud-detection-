"""
Wrapper: Benign-classification adversarial audit for the fluid procurement-integrity pipeline.

Reads outputs/fluid_review/final_candidates.csv plus supporting evidence files,
runs the benign_audit helper, and writes _top100 audit output files.

These are public-source anomaly triage and procurement-integrity review candidates only.
They are not fraud findings or conclusions of wrongdoing.
"""

from __future__ import annotations

import csv
import sys
from pathlib import Path

# Allow running from repo root
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.reviewer.benign_audit import (  # noqa: E402
    AUDIT_COLUMNS,
    build_benign_audit_rows,
    false_negative_watchlist_rows,
    load_audit_inputs,
    _audit_markdown,
    _watchlist_markdown,
    _write_csv,
)


TOP_N = 100
FLUID_DIR = Path("outputs/fluid_review")
AUDIT_DIR = FLUID_DIR / "audit"


def _top_n_final_rows(fluid_dir: Path, top_n: int) -> list[dict]:
    """Return up to top_n final rows sorted by final_fluid_score descending."""
    path = fluid_dir / "final_candidates.csv"
    if not path.exists():
        print(f"ERROR: {path} does not exist. Run the main pipeline first.")
        sys.exit(1)
    rows: list[dict] = []
    with path.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    def _score(row: dict) -> float:
        try:
            return float(str(row.get("final_fluid_score", 0) or 0))
        except (ValueError, TypeError):
            return 0.0
    rows.sort(key=_score, reverse=True)
    return rows[:top_n]


def main() -> None:
    print(f"Benign-classification audit (top {TOP_N})")
    print(f"Fluid review dir: {FLUID_DIR.resolve()}")
    AUDIT_DIR.mkdir(parents=True, exist_ok=True)

    # Load full evidence / negative / packet data once
    _, evidence_rows, negative_rows, packets = load_audit_inputs(FLUID_DIR)

    # Restrict to top-N final rows
    final_rows = _top_n_final_rows(FLUID_DIR, TOP_N)
    print(f"  Final rows loaded (top {TOP_N}): {len(final_rows)}")
    print(f"  Evidence rows: {len(evidence_rows)}")
    print(f"  Negative-search rows: {len(negative_rows)}")
    print(f"  Case-packet JSON files: {len(packets)}")

    audit_rows = build_benign_audit_rows(final_rows, evidence_rows, negative_rows, packets)
    watchlist_rows = false_negative_watchlist_rows(audit_rows)

    # Write _top100 outputs
    audit_csv = AUDIT_DIR / "benign_classification_audit_top100.csv"
    audit_md  = AUDIT_DIR / "benign_classification_audit_top100.md"
    watch_csv = AUDIT_DIR / "false_negative_watchlist_top100.csv"
    watch_md  = AUDIT_DIR / "false_negative_watchlist_top100.md"

    _write_csv(audit_csv, audit_rows)
    _write_csv(watch_csv, watchlist_rows)
    audit_md.write_text(_audit_markdown(audit_rows, watchlist_rows), encoding="utf-8")
    watch_md.write_text(_watchlist_markdown(watchlist_rows), encoding="utf-8")

    print(f"\nAudit rows written: {len(audit_rows)}")
    print(f"False-negative watchlist rows: {len(watchlist_rows)}")
    print(f"\nOutputs:")
    for p in [audit_csv, audit_md, watch_csv, watch_md]:
        print(f"  {p}")

    # Summary by benign_support_quality
    from collections import Counter
    quality_counts = Counter(str(r["benign_support_quality"]) for r in audit_rows)
    print("\nAudit by benign_support_quality:")
    for quality, count in sorted(quality_counts.items(), key=lambda x: -x[1]):
        print(f"  {quality}: {count}")

    if watchlist_rows:
        print("\nFalse-negative watchlist candidates:")
        for row in watchlist_rows:
            print(f"  [{row['candidate_id']}] {row['prime']} -> {row['subawardee']} "
                  f"(${float(row['amount_at_issue'] or 0):,.0f}) quality={row['benign_support_quality']}")
    else:
        print("\nFalse-negative watchlist: empty")

    print("\nDone. These are public-source anomaly triage candidates only.")


if __name__ == "__main__":
    main()
