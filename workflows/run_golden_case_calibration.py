#!/usr/bin/env python3
"""Run the golden-case calibration replay."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.reviewer.golden_case_calibration import run_calibration


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, default=PROJECT_ROOT / "tests" / "fixtures" / "ardent_style_case.json")
    parser.add_argument("--output-dir", type=Path, default=PROJECT_ROOT / "outputs" / "calibration")
    return parser.parse_args(argv)


def project_path(path: Path) -> Path:
    return path if path.is_absolute() else PROJECT_ROOT / path


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    result = run_calibration(project_path(args.fixture), project_path(args.output_dir))
    final = result["final_row"]
    print(f"Calibration route: {final['final_route']}")
    print(f"Calibration bounded score: {final['final_score_0_100']}")
    print(f"Calibration raw signal score: {final['raw_signal_score']}")
    print(f"Ardent-style fixture caught: {'yes' if result['caught'] else 'no'}")
    print("Files created:")
    print(f"- {project_path(args.output_dir) / 'ardent_style_calibration_report.md'}")
    print(f"- {project_path(args.output_dir) / 'ardent_style_calibration_scorecard.csv'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
