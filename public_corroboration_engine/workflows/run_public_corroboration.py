"""
Public Corroboration Workflow — main entry point.

Usage:
  python -m public_corroboration_engine.workflows.run_public_corroboration \\
      --uei ABCDE12345FG \\
      --name "Acme Federal Solutions LLC" \\
      --cage 1A2B3 \\
      --award-start 2021-01-01 \\
      --award-end 2023-12-31 \\
      --output results/acme_review.json \\
      --format json

  python -m public_corroboration_engine.workflows.run_public_corroboration \\
      --uei ABCDE12345FG --name "Acme Federal Solutions LLC" \\
      --format md \\
      --pipeline-flags "NAICS mismatch detected,Sole-source concentration above threshold" \\
      --output results/acme_dossier.md

  python -m public_corroboration_engine.workflows.run_public_corroboration \\
      --uei ABCDE12345FG --name "Acme Federal Solutions LLC" \\
      --format text

Options:
  --uei             SAM UEI (Unique Entity Identifier, 12-char alphanumeric)
  --name            Legal entity name as registered in SAM (required)
  --cage            CAGE code (5-char)
  --naics           Primary NAICS code for size-standard check
  --employees       Self-reported employee count (for SBA size check)
  --revenue-m       Self-reported annual revenue in $M (for SBA size check)
  --award-start     Award period start date YYYY-MM-DD (for exclusion overlap)
  --award-end       Award period end date YYYY-MM-DD
  --pipeline-flags  Comma-separated upstream anomaly flags that caused this entity
                    to be selected (e.g. "NAICS mismatch,sole-source concentration")
  --output          Write results to this file (default: stdout)
  --format          Output format: json | text | md (default: text)
                    md produces a structured Markdown dossier
  --no-cache        Bypass disk cache
  --log-level       Logging level (default: WARNING)
  --sources         Comma-separated list of sources to run (default: all)
                    Choices: usaspending,sam_entity,sam_exclusions,sba_size,
                             courtlistener,gao,doj,oig

Exit codes:
  0  No significant risk indicator (grade 0–1)
  1  Moderate risk indicator (grade 2)
  2  Strong risk indicator (grade 3)
  3  Very strong risk indicator (grade 4–5)
  4  Workflow error (API failures, bad arguments)
  5  Incomplete source coverage (at least one key-required source skipped)

IMPORTANT: This tool produces public-source risk indicators only.
It does NOT make determinations of fraud, ineligibility, or wrongdoing.
All output must be reviewed by a qualified contracting officer or OIG
investigator before any adverse action is taken.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

# Make sure the package root is on the path when run as __main__
if __name__ == "__main__":
    sys.path.insert(
        0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    )

from public_corroboration_engine.clients.usaspending import search_awards
from public_corroboration_engine.clients.sam_entity import get_entity
from public_corroboration_engine.clients.sam_exclusions import check_exclusions
from public_corroboration_engine.clients.sba_size import verify_size
from public_corroboration_engine.clients.courtlistener import search_cases
from public_corroboration_engine.clients.gao import search_decisions
from public_corroboration_engine.clients.doj_oig_search import search_doj, search_oig
import csv
from pathlib import Path
import re

from public_corroboration_engine.clients.base import SourceResult, STATUS_SKIPPED_NO_QUERY
from public_corroboration_engine.workflows.scoring import score, CompositeScore
from public_corroboration_engine.report import (
    render_text_report,
    render_json_report,
    render_markdown_dossier,
    render_markdown_summary_report,
)

log = logging.getLogger(__name__)

_ALL_SOURCES = [
    "usaspending",
    "sam_entity",
    "sam_exclusions",
    "sba_size",
    "courtlistener",
    "gao",
    "doj",
    "oig",
]


def run_corroboration(
    name: str,
    uei: Optional[str] = None,
    cage: Optional[str] = None,
    naics: Optional[str] = None,
    employees: Optional[int] = None,
    revenue_m: Optional[float] = None,
    award_start: Optional[str] = None,
    award_end: Optional[str] = None,
    sources: Optional[List[str]] = None,
    pipeline_flags: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """
    Run the full public-corroboration workflow and return a structured result dict.

    Callers can also use this function programmatically without the CLI.
    Missing API keys result in skipped sources with `skipped_missing_api_key` status
    rather than exceptions.  API errors result in `checked_api_error` status and
    the source is marked as incomplete but the workflow continues.

    pipeline_flags — optional list of upstream anomaly flags that caused this entity
    to be selected for review. Stored in run_metadata and surfaced in the Markdown
    dossier under "Why This Candidate Surfaced".
    """
    enabled = set(sources or _ALL_SOURCES)
    run_ts = datetime.now(timezone.utc).isoformat()
    results: List[SourceResult] = []

    log.info(
        "Starting public-corroboration run for '%s' (UEI: %s, CAGE: %s)", name, uei, cage
    )

    # ---- Run each source ----

    if "usaspending" in enabled:
        log.info("Checking USASpending...")
        r = search_awards(
            uei=uei, cage=cage, name=name,
            start_date=award_start, end_date=award_end,
        )
        results.append(r)
        log.info("USASpending: %s (%d evidence items)", r.status, len(r.evidence))

    if "sam_entity" in enabled:
        log.info("Checking SAM entity...")
        r = get_entity(uei=uei, cage=cage)
        results.append(r)
        log.info("SAM entity: %s", r.status)

    if "sam_exclusions" in enabled:
        log.info("Checking SAM exclusions...")
        r = check_exclusions(
            uei=uei, cage=cage, name=name,
            award_start=award_start, award_end=award_end,
        )
        results.append(r)
        log.info("SAM exclusions: %s (%d evidence items)", r.status, len(r.evidence))

    if "sba_size" in enabled and naics:
        log.info("Checking SBA size standard...")
        r = verify_size(
            naics=naics,
            claimed_employees=employees,
            claimed_revenue_millions=revenue_m,
        )
        results.append(r)
        log.info("SBA size: %s", r.status)
    elif "sba_size" in enabled:
        results.append(SourceResult(
            source="sba_size",
            status=STATUS_SKIPPED_NO_QUERY,
            error="No NAICS code provided; SBA size check skipped",
            incomplete=True,
        ))

    if "courtlistener" in enabled:
        log.info("Checking CourtListener...")
        r = search_cases(name=name, uei=uei, date_filed_after=award_start)
        results.append(r)
        log.info("CourtListener: %s (%d evidence items)", r.status, len(r.evidence))

    if "gao" in enabled:
        log.info("Checking GAO decisions...")
        r = search_decisions(name=name, date_issued_after=award_start)
        results.append(r)
        log.info("GAO: %s", r.status)

    if "doj" in enabled:
        log.info("Checking DOJ...")
        r = search_doj(name=name, date_after=award_start)
        results.append(r)
        log.info("DOJ: %s (%d evidence items)", r.status, len(r.evidence))

    if "oig" in enabled:
        log.info("Checking OIG...")
        r = search_oig(name=name, date_after=award_start)
        results.append(r)
        log.info("OIG: %s (%d evidence items)", r.status, len(r.evidence))

    # ---- Score ----
    composite = score(source_results=results, entity_name=name)
    log.info(
        "Composite grade: %d | Incomplete sources: %s",
        composite.composite_grade,
        composite.incomplete_sources,
    )

    return {
        "run_metadata": {
            "entity_name": name,
            "uei": uei,
            "cage": cage,
            "naics": naics,
            "award_start": award_start,
            "award_end": award_end,
            "run_timestamp": run_ts,
            "sources_requested": sorted(enabled),
            "pipeline_flags": pipeline_flags or [],
            "tool_version": "1.0.0",
            "disclaimer": (
                "This report contains public-source risk indicators only. "
                "It does NOT constitute a determination of fraud, ineligibility, or wrongdoing. "
                "All findings require non-public agency review before any adverse action. "
                "Produced by the Public Corroboration Engine for DHS/OIG procurement-risk review."
            ),
        },
        "composite_score": composite.as_dict(),
        "source_results": [r.as_dict() for r in results],
    }


# ---------------------------------------------------------------------------
# Batch-mode helpers
# ---------------------------------------------------------------------------

_COLUMN_ALIASES: Dict[str, List[str]] = {
    "name": ["recipient_name", "Recipient Name", "entity_name", "name", "vendor_name"],
    "uei": ["recipient_uei", "UEI", "uei", "Recipient UEI"],
    "cage": ["cage_code", "CAGE Code", "cage"],
    "naics": ["primary_naics_code", "NAICS Code", "naics"],
    "award_start": [
        "period_of_performance_start_date", "award_start", "start_date"
    ],
    "award_end": [
        "period_of_performance_current_end_date", "award_end", "end_date"
    ],
    "pipeline_flags": ["pipeline_flags", "flags", "anomaly_flags"],
}


def _make_safe_name(name: str, uei: Optional[str] = None) -> str:
    """Strip non-alphanumeric, replace spaces with _, lowercase, max 60 chars.  Append UEI suffix if available."""
    safe = re.sub(r"[^a-z0-9 ]", "", name.lower())
    safe = re.sub(r"\s+", "_", safe.strip())
    safe = safe[:60]
    if uei:
        safe = f"{safe}_{uei}"
    return safe


def _resolve_column(row: Dict[str, Any], field: str) -> Optional[str]:
    """Return the first non-empty value found among the aliases for *field*."""
    for alias in _COLUMN_ALIASES.get(field, [field]):
        val = row.get(alias, "").strip()
        if val:
            return val
    return None


def _read_csv_dicts(path: Path) -> List[Dict[str, str]]:
    """Read a CSV file and return a list of row dicts."""
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        return [dict(row) for row in reader]


def run_batch(
    candidates_path: Path,
    awards_path: Optional[Path] = None,
    entities_path: Optional[Path] = None,
    limit: int = 50,
    output_dir: Path = Path("outputs"),
    sources: Optional[List[str]] = None,
) -> int:
    """
    Process a CSV of candidate entities in batch mode.

    Returns the number of entities processed.
    This function is callable programmatically (not just from CLI).
    The caller is responsible for setting CORROBORATION_NETWORK_DISABLED before calling.
    """
    # ---- Validate candidates file ----
    if not candidates_path.exists():
        print(
            f"WARNING: Candidates file not found: {candidates_path}",
            file=sys.stderr,
        )
        return 0

    # ---- Optional context files (warn but continue) ----
    if awards_path is not None and not awards_path.exists():
        print(
            f"WARNING: Awards file not found (continuing without it): {awards_path}",
            file=sys.stderr,
        )
        awards_path = None
    if entities_path is not None and not entities_path.exists():
        print(
            f"WARNING: Entities file not found (continuing without it): {entities_path}",
            file=sys.stderr,
        )
        entities_path = None

    # ---- Ensure output directories exist ----
    dossier_dir = output_dir / "dossiers"
    evidence_dir = output_dir / "evidence"
    cache_dir = Path("data") / "cache"
    for d in (dossier_dir, evidence_dir, cache_dir):
        d.mkdir(parents=True, exist_ok=True)

    # ---- Load candidates ----
    candidates = _read_csv_dicts(candidates_path)
    if len(candidates) > limit:
        log.info(
            "Limiting batch to %d entities (file has %d rows)", limit, len(candidates)
        )
        print(
            f"[batch] Processing {limit} of {len(candidates)} entities (--limit {limit})",
            file=sys.stderr,
        )
        candidates = candidates[:limit]

    all_results: List[Dict[str, Any]] = []
    run_ts = datetime.now(timezone.utc).isoformat()

    for i, row in enumerate(candidates, 1):
        name = _resolve_column(row, "name")
        if not name:
            log.warning("Row %d has no resolvable name — skipping", i)
            print(f"[batch] Row {i}: no name found — skipping", file=sys.stderr)
            continue

        uei = _resolve_column(row, "uei")
        cage = _resolve_column(row, "cage")
        naics = _resolve_column(row, "naics")
        award_start = _resolve_column(row, "award_start")
        award_end = _resolve_column(row, "award_end")
        flags_raw = _resolve_column(row, "pipeline_flags")
        pipeline_flags: Optional[List[str]] = (
            [f.strip() for f in flags_raw.split(",") if f.strip()]
            if flags_raw
            else None
        )

        print(
            f"[batch] [{i}/{len(candidates)}] {name} (UEI: {uei or '—'})",
            file=sys.stderr,
        )

        try:
            result = run_corroboration(
                name=name,
                uei=uei,
                cage=cage,
                naics=naics,
                award_start=award_start,
                award_end=award_end,
                sources=sources,
                pipeline_flags=pipeline_flags,
            )
        except Exception as exc:
            log.exception("Workflow failed for '%s'", name)
            print(
                f"[batch] ERROR for '{name}': {exc}", file=sys.stderr
            )
            continue

        safe_name = _make_safe_name(name, uei)

        # Write evidence JSON
        evidence_path = evidence_dir / f"{safe_name}.json"
        try:
            evidence_path.write_text(
                json.dumps(result, indent=2, sort_keys=True, default=str),
                encoding="utf-8",
            )
        except OSError as exc:
            print(f"[batch] WARNING: could not write evidence file: {exc}", file=sys.stderr)

        # Write dossier Markdown
        dossier_path = dossier_dir / f"{safe_name}.md"
        try:
            dossier_path.write_text(
                render_markdown_dossier(result, pipeline_flags=pipeline_flags),
                encoding="utf-8",
            )
        except OSError as exc:
            print(f"[batch] WARNING: could not write dossier file: {exc}", file=sys.stderr)

        all_results.append(result)

    if not all_results:
        print("[batch] No results to write.", file=sys.stderr)
        return 0

    # ---- Write candidate_public_scores.csv ----
    scores_path = output_dir / "candidate_public_scores.csv"
    fieldnames = [
        "entity_name",
        "uei",
        "cage",
        "naics",
        "composite_grade",
        "recommended_label",
        "recommended_next_step",
        "incomplete_sources",
        "evidence_count",
        "run_timestamp",
    ]
    try:
        with open(scores_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            for result in all_results:
                meta = result.get("run_metadata", {})
                comp = result.get("composite_score", {})
                grade = comp.get("composite_grade", 0)
                incomplete = comp.get("incomplete_sources", [])
                evidence_items = comp.get("evidence_items", [])
                from public_corroboration_engine.report import _derive_recommended_label, _derive_recommended_next_step
                writer.writerow({
                    "entity_name": meta.get("entity_name", ""),
                    "uei": meta.get("uei") or "",
                    "cage": meta.get("cage") or "",
                    "naics": meta.get("naics") or "",
                    "composite_grade": grade,
                    "recommended_label": _derive_recommended_label(grade),
                    "recommended_next_step": _derive_recommended_next_step(
                        grade, incomplete, evidence_items
                    ),
                    "incomplete_sources": "|".join(incomplete),
                    "evidence_count": comp.get("evidence_count", 0),
                    "run_timestamp": meta.get("run_timestamp", run_ts),
                })
        print(f"[batch] Scores written to {scores_path}", file=sys.stderr)
    except OSError as exc:
        print(f"[batch] WARNING: could not write scores CSV: {exc}", file=sys.stderr)

    # ---- Write public_corroboration_report.md ----
    report_path = output_dir / "public_corroboration_report.md"
    try:
        report_text = render_markdown_summary_report(
            all_results,
            run_label=f"Batch run — {run_ts} ({len(all_results)} entities)",
        )
        report_path.write_text(report_text, encoding="utf-8")
        print(f"[batch] Summary report written to {report_path}", file=sys.stderr)
    except OSError as exc:
        print(f"[batch] WARNING: could not write summary report: {exc}", file=sys.stderr)

    return len(all_results)


def _parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description=(
            "Public Corroboration Engine — procurement risk indicators from public sources.\n\n"
            "DISCLAIMER: This tool produces public-source risk indicators only and does NOT\n"
            "make determinations of fraud, ineligibility, or wrongdoing."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )

    entity = p.add_argument_group("Entity identifiers")
    entity.add_argument(
        "--name", required=False, help="Legal entity name (as registered in SAM.gov)"
    )
    entity.add_argument("--uei", help="SAM Unique Entity Identifier (12-char)")
    entity.add_argument("--cage", help="CAGE code (5-char)")

    award = p.add_argument_group("Award context (improves exclusion overlap detection)")
    award.add_argument("--award-start", metavar="YYYY-MM-DD", help="Award period start date")
    award.add_argument("--award-end", metavar="YYYY-MM-DD", help="Award period end date")

    pipeline = p.add_argument_group("Upstream pipeline context")
    pipeline.add_argument(
        "--pipeline-flags",
        dest="pipeline_flags",
        metavar="FLAG1,FLAG2,...",
        help=(
            "Comma-separated list of upstream anomaly flags that caused this entity to be "
            "selected (e.g. 'NAICS mismatch,sole-source concentration'). "
            "Stored in the dossier under 'Why This Candidate Surfaced'."
        ),
    )

    size = p.add_argument_group("SBA size check (optional)")
    size.add_argument("--naics", help="Primary NAICS code for SBA size standard check")
    size.add_argument("--employees", type=int, help="Self-reported employee count")
    size.add_argument(
        "--revenue-m", type=float, dest="revenue_m",
        help="Self-reported annual revenue in $M"
    )

    output = p.add_argument_group("Output")
    output.add_argument("--output", "-o", help="Write results to this file (default: stdout)")
    output.add_argument(
        "--format", "-f", choices=["json", "text", "md"], default="text",
        help=(
            "Output format (default: text). "
            "'md' produces a structured Markdown dossier with all required review sections."
        ),
    )

    batch = p.add_argument_group("Batch mode")
    batch.add_argument(
        "--candidates",
        metavar="PATH",
        help=(
            "CSV file of entities to review. Each row becomes one run_corroboration() call. "
            "Use instead of --name for batch processing."
        ),
    )
    batch.add_argument(
        "--awards",
        metavar="PATH",
        help="Optional CSV of scored awards (used to populate pipeline_flags context).",
    )
    batch.add_argument(
        "--entities",
        metavar="PATH",
        help="Optional CSV of scored entities (additional context only).",
    )
    batch.add_argument(
        "--limit",
        type=int,
        default=50,
        metavar="N",
        help="Max entities to process in batch mode (default: 50).",
    )
    batch.add_argument(
        "--skip-network",
        action="store_true",
        dest="skip_network",
        help=(
            "Set CORROBORATION_NETWORK_DISABLED=1 for this run. "
            "All network-backed sources return skipped_network_disabled. "
            "Useful for demos/testing."
        ),
    )
    batch.add_argument(
        "--output-dir",
        metavar="PATH",
        default="outputs",
        dest="output_dir",
        help="Base output directory for batch results (default: outputs).",
    )

    runtime = p.add_argument_group("Runtime")
    runtime.add_argument("--no-cache", action="store_true", help="Bypass disk cache")
    runtime.add_argument(
        "--log-level", default="WARNING",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Logging level (default: WARNING)"
    )
    runtime.add_argument(
        "--sources", default=",".join(_ALL_SOURCES),
        help=(
            f"Comma-separated sources to run (default: all). "
            f"Choices: {', '.join(_ALL_SOURCES)}"
        ),
    )

    return p.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    args = _parse_args(argv)

    logging.basicConfig(
        level=getattr(logging, args.log_level),
        format="%(asctime)s %(levelname)-8s %(name)s: %(message)s",
        stream=sys.stderr,
    )

    # ---- --skip-network: disable network before any calls ----
    if getattr(args, "skip_network", False):
        os.environ["CORROBORATION_NETWORK_DISABLED"] = "1"
        print(
            "[skip-network] Network access disabled — all HTTP sources will return "
            "skipped_network_disabled.",
            file=sys.stderr,
        )

    if args.no_cache:
        import src.clients.base as _base_mod
        _base_mod.cache_get = lambda url, params: None  # type: ignore[assignment]
        _base_mod.cache_set = lambda url, params, data: None  # type: ignore[assignment]

    sources = [s.strip() for s in args.sources.split(",") if s.strip()]
    unknown = set(sources) - set(_ALL_SOURCES)
    if unknown:
        print(
            f"ERROR: Unknown source(s): {', '.join(sorted(unknown))}", file=sys.stderr
        )
        print(f"Valid sources: {', '.join(_ALL_SOURCES)}", file=sys.stderr)
        return 4

    # ---- Determine mode: batch or single-entity ----
    candidates_path = Path(args.candidates) if getattr(args, "candidates", None) else None
    awards_path = Path(args.awards) if getattr(args, "awards", None) else None
    entities_path = Path(args.entities) if getattr(args, "entities", None) else None
    output_dir = Path(args.output_dir) if getattr(args, "output_dir", None) else Path("outputs")
    limit = getattr(args, "limit", 50)

    # ---- Batch mode ----
    if candidates_path is not None:
        if not candidates_path.exists():
            print(
                f"WARNING: Candidates file not found: {candidates_path}",
                file=sys.stderr,
            )
            return 4

        run_batch(
            candidates_path=candidates_path,
            awards_path=awards_path,
            entities_path=entities_path,
            limit=limit,
            output_dir=output_dir,
            sources=sources,
        )
        return 0

    # ---- No name and no candidates ----
    if not getattr(args, "name", None):
        print(
            "No candidates to process. Use --name for single-entity mode or "
            "--candidates for batch mode.",
            file=sys.stderr,
        )
        return 0

    # ---- Single-entity mode ----

    # Parse pipeline flags
    pipeline_flags: Optional[List[str]] = None
    if getattr(args, "pipeline_flags", None):
        pipeline_flags = [f.strip() for f in args.pipeline_flags.split(",") if f.strip()]

    try:
        result = run_corroboration(
            name=args.name,
            uei=args.uei,
            cage=args.cage,
            naics=args.naics,
            employees=args.employees,
            revenue_m=args.revenue_m,
            award_start=args.award_start,
            award_end=args.award_end,
            sources=sources,
            pipeline_flags=pipeline_flags,
        )
    except Exception as exc:
        log.exception("Workflow failed with unexpected error")
        print(f"ERROR: Workflow failed: {exc}", file=sys.stderr)
        return 4

    # ---- Format output ----
    if args.format == "json":
        output_text = render_json_report(result)
    elif args.format == "md":
        output_text = render_markdown_dossier(result, pipeline_flags=pipeline_flags)
    else:
        output_text = render_text_report(result)

    if args.output:
        try:
            with open(args.output, "w", encoding="utf-8") as f:
                f.write(output_text)
            print(f"Results written to {args.output}", file=sys.stderr)
        except OSError as exc:
            print(f"ERROR: Could not write output file: {exc}", file=sys.stderr)
            return 4
    else:
        print(output_text)

    # ---- Exit code ----
    grade = result["composite_score"]["composite_grade"]
    has_incomplete = bool(result["composite_score"]["incomplete_sources"])

    if grade <= 1:
        exit_code = 0
    elif grade == 2:
        exit_code = 1
    elif grade == 3:
        exit_code = 2
    else:
        exit_code = 3

    # Overlay exit code 5 if sources are incomplete and grade is low
    # (don't mask a high-grade finding with exit 5)
    if has_incomplete and exit_code == 0:
        exit_code = 5

    return exit_code


if __name__ == "__main__":
    sys.exit(main())
