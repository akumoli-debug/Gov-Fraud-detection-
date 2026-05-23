"""Fluid DHS procurement-integrity review pipeline orchestration."""

from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

import pandas as pd

from src.reviewer.auto_public_review import review_candidates
from src.reviewer.case_packet_writer import write_csv, write_final_outputs
from src.reviewer.confirmation_classifier import ClassificationResult, classify_candidate
from src.reviewer.live_source_search import collect_evidence_for_candidates, resolve_ardent_live_signals, write_jsonl
from workflows.run_integrated_review_pipeline import (
    amount_reconciliation_summary,
    export_corrected_review_candidates,
    load_candidate_input,
    normalize_candidate_columns,
)
from workflows import build_public_corroboration_worklist
from workflows import check_amount_reconciliation
from workflows import run_prime_award_triage
from workflows import run_subaward_network_triage


CANDIDATE_SOURCE_FILENAMES = {
    "public_corroboration_worklist": "public_corroboration_worklist.csv",
    "master_candidates": "master_candidates.csv",
    "integrated_final_top_candidates": "integrated_review/final_top_candidates.csv",
    "relationship_scoped_candidates": "relationship_scoped_candidates.csv",
    # Ardent-profile (prime-only) candidates land here. The loader treats them
    # as candidate_type="prime_award_profile" and tags source_pipeline="ardent_profile".
    "ardent_profile": "ardent_profile/ardent_candidates_top.csv",
}

# Provenance label written to every candidate, evidence, classification, and packet
# so downstream consumers can tell where each candidate originated.
SOURCE_PIPELINE_DEFAULT = "fluid_relationship"
SOURCE_PIPELINE_ARDENT = "ardent_profile"


def _resolve_candidate_source(
    output_dir: Path,
    candidate_source: str | None,
    input_candidates: Path | None,
) -> Path | None:
    """Return an absolute candidate CSV path or None if the default (worklist) should apply."""
    if input_candidates is not None:
        return input_candidates
    if not candidate_source or candidate_source == "public_corroboration_worklist":
        # Preserve prior behavior: load_candidate_input defaults to public_corroboration_worklist.csv.
        return None
    filename = CANDIDATE_SOURCE_FILENAMES.get(candidate_source)
    if filename is None:
        return None
    return output_dir / filename


def _apply_min_suspicion_score(df: pd.DataFrame, min_score: float | None) -> pd.DataFrame:
    """Filter candidates by priority_score (preferred) or anomaly_score floor; None preserves behavior."""
    if min_score is None or df.empty:
        return df
    score_col = None
    for candidate_col in ("priority_score", "anomaly_score"):
        if candidate_col in df.columns:
            score_col = candidate_col
            break
    if score_col is None:
        return df
    scores = pd.to_numeric(df[score_col], errors="coerce").fillna(float("-inf"))
    return df[scores >= float(min_score)].copy()


def utc_run_id() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


# ---------------------------------------------------------------------------
# Ardent-profile (prime-only) candidate loader
# ---------------------------------------------------------------------------

# DHS component names used as a fallback DHS filter when `dhs_contract` is absent.
DHS_SUB_AGENCY_HINTS = (
    "homeland security",
    "u.s. customs and border protection",
    "customs and border protection",
    "u.s. immigration and customs enforcement",
    "immigration and customs enforcement",
    "federal emergency management agency",
    "transportation security administration",
    "u.s. citizenship and immigration services",
    "citizenship and immigration services",
    "u.s. coast guard",
    "u.s. secret service",
    "secret service",
    "countering weapons of mass destruction",
    "cybersecurity and infrastructure security agency",
    "federal law enforcement training center",
)


def _coerce_str(value: Any) -> str:
    if value is None:
        return ""
    try:
        if pd_isna(value):
            return ""
    except Exception:
        pass
    text = str(value).strip()
    if text.lower() in {"nan", "none", "null", "<na>"}:
        return ""
    return text


def pd_isna(value: Any) -> bool:
    return pd.isna(value)  # type: ignore[return-value]


def _row_get(row: dict[str, Any], *keys: str) -> str:
    lower = {str(k).lower(): k for k in row.keys()}
    for key in keys:
        actual = lower.get(key.lower())
        if actual is not None:
            text = _coerce_str(row.get(actual))
            if text:
                return text
    return ""


def _is_truthy(value: Any) -> bool:
    text = _coerce_str(value).lower()
    return text in {"true", "1", "yes", "y", "t"}


def _row_is_dhs(row: dict[str, Any]) -> bool:
    if _is_truthy(row.get("dhs_contract")):
        return True
    agency = _row_get(row, "awarding_agency_name_first_non_empty", "awarding_agency_name", "awarding_agency").lower()
    sub = _row_get(row, "awarding_sub_agency_name_first_non_empty", "awarding_sub_agency_name", "awarding_sub_agency").lower()
    if "homeland security" in agency:
        return True
    return any(hint in sub for hint in DHS_SUB_AGENCY_HINTS)


def _derive_ardent_candidate_id(row: dict[str, Any]) -> str:
    raw = (
        _row_get(row, "contract_award_unique_key")
        or _row_get(row, "amount_at_issue_award_key")
        or _row_get(row, "award_id_piid", "amount_at_issue_piid")
    )
    if not raw:
        return "ardent-unknown"
    cleaned = raw.replace("CONT_AWD_", "").replace("-", "_")
    # Use the first 12 alphanumerics of the cleaned key for stability.
    alnum = "".join(ch for ch in cleaned if ch.isalnum())
    return f"ardent-{alnum[:12] or 'unknown'}"


# Signal columns from the Ardent scorer that may be present on each candidate.
ARDENT_SIGNAL_COLUMN_PREFIXES = ("A", "B", "C", "D", "E")
ARDENT_PASSTHROUGH_COLUMNS = (
    "ardent_profile_score",
    "ardent_profile_lit_signals",
    "ardent_profile_lit_categories",
    "ardent_profile_high_suspicion",
    "ardent_profile_notes",
    "ardent_profile_disclaimer",
)


def _ardent_signal_columns(columns: list[str]) -> list[str]:
    """Return the signal_* style columns from the Ardent scorer present on the row."""
    selected: list[str] = []
    for col in columns:
        # The signal columns from ardent_profile_scorer follow A1_*, A2_..._needs_live_check, etc.
        if len(col) >= 2 and col[0] in ARDENT_SIGNAL_COLUMN_PREFIXES and col[1].isdigit() and "_" in col:
            selected.append(col)
    return selected


def load_ardent_candidates(path: Path) -> pd.DataFrame:
    """Read an Ardent-profile top-candidates CSV and map it to the schema the
    rest of the fluid pipeline expects. Returns a DataFrame ready for direct
    consumption by the suspicion-queue stage (no further reconciliation needed).

    Each row is tagged candidate_type="prime_award_profile" and
    source_pipeline="ardent_profile". DHS filter is re-applied for safety.
    """
    if not path.exists():
        raise FileNotFoundError(f"Ardent candidate input not found: {path}")
    if path.stat().st_size == 0:
        return pd.DataFrame()
    df = pd.read_csv(path, dtype="string", keep_default_na=False, low_memory=False)
    if df.empty:
        return df

    signal_cols = _ardent_signal_columns(list(df.columns))
    passthrough_cols = [c for c in ARDENT_PASSTHROUGH_COLUMNS if c in df.columns]

    mapped_rows: list[dict[str, Any]] = []
    for raw in df.to_dict(orient="records"):
        if not _row_is_dhs(raw):
            continue

        prime_name = _row_get(raw, "recipient_name_first_non_empty", "recipient_name")
        prime_uei = _row_get(raw, "recipient_uei_first_non_empty", "recipient_uei")
        amount_str = _row_get(raw, "best_available_value") or _row_get(raw, "current_total_value_of_award") or _row_get(raw, "amount_at_issue")
        try:
            amount_value = float(amount_str.replace(",", "").replace("$", "")) if amount_str else 0.0
        except ValueError:
            amount_value = 0.0
        piid = _row_get(raw, "award_id_piid", "amount_at_issue_piid")
        award_key = _row_get(raw, "contract_award_unique_key", "amount_at_issue_award_key")
        parent_piid = _row_get(raw, "parent_award_id_piid", "parent_award_id")
        awarding_agency = _row_get(raw, "awarding_agency_name_first_non_empty", "awarding_agency_name")
        awarding_sub = _row_get(raw, "awarding_sub_agency_name_first_non_empty", "awarding_sub_agency_name")
        naics = _row_get(raw, "naics_code_first_non_empty", "naics_code")
        psc = _row_get(raw, "product_or_service_code_first_non_empty", "product_or_service_code")
        action_date = _row_get(raw, "first_action_date", "latest_action_date", "action_date")
        extent = _row_get(raw, "extent_competed_first_non_empty", "extent_competed")
        offers = _row_get(raw, "number_of_offers_received_first_non_empty", "number_of_offers_received")
        award_type = _row_get(raw, "award_type_first_non_empty", "award_type")
        transaction_count = _row_get(raw, "transaction_count")
        address_line_1 = _row_get(raw, "recipient_address_line_1_first_non_empty", "recipient_address_line_1")
        address_line_2 = _row_get(raw, "recipient_address_line_2_first_non_empty", "recipient_address_line_2")
        city = _row_get(raw, "recipient_city_name_first_non_empty", "recipient_city_name")
        state = _row_get(raw, "recipient_state_code_first_non_empty", "recipient_state_code")
        zip_code = _row_get(raw, "recipient_zip_4_code_first_non_empty", "recipient_zip_4_code")

        mapped: dict[str, Any] = {
            "candidate_id": _derive_ardent_candidate_id(raw),
            "candidate_type": "prime_award_profile",
            "source_pipeline": SOURCE_PIPELINE_ARDENT,
            "prime_name": prime_name,
            "prime_uei": prime_uei,
            "subawardee_name": "",
            "subawardee_uei": "",
            "amount_at_issue": amount_value,
            "amount_at_issue_source": "prime_award_value",
            "amount_at_issue_basis": "Best-available prime award value from USASpending aggregated record.",
            "amount_at_issue_award_key": award_key,
            "amount_at_issue_piid": piid,
            "matched_prime_piid": piid,
            "matched_prime_award_unique_key": award_key,
            "piid": piid,
            "parent_piid": parent_piid,
            "awarding_agency": awarding_agency,
            "awarding_sub_agency": awarding_sub,
            "dhs_component": awarding_sub,
            "naics_code": naics,
            "psc_code": psc,
            "action_date": action_date,
            "extent_competed": extent,
            "number_of_offers_received": offers,
            "award_type": award_type,
            "transaction_count": transaction_count,
            "recipient_address_line_1": address_line_1,
            "recipient_address_line_2": address_line_2,
            "recipient_city_name": city,
            "recipient_state_code": state,
            "recipient_zip_4_code": zip_code,
            "amount_reconciliation_status": "ok",
            "amount_reconciliation_warning": "",
            "is_dhs_linked": True,
        }
        for col in signal_cols:
            mapped[col] = raw.get(col, "")
        for col in passthrough_cols:
            mapped[col] = raw.get(col, "")
        mapped_rows.append(mapped)

    return pd.DataFrame(mapped_rows)


def run_fluid_pipeline(
    args: argparse.Namespace,
    *,
    review_func: Callable[[list[dict[str, Any]], bool, bool], tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]] = review_candidates,
) -> dict[str, Any]:
    output_dir = Path(args.output_dir)
    raw_dir = Path(args.raw_dir)
    fluid_dir = output_dir / "fluid_review"
    evidence_dir = fluid_dir / "evidence"
    fluid_dir.mkdir(parents=True, exist_ok=True)
    evidence_dir.mkdir(parents=True, exist_ok=True)
    run_id = utc_run_id()
    print("Stage 1: raw anomaly detection / reuse", flush=True)

    candidate_source = getattr(args, "candidate_source", None) or "public_corroboration_worklist"
    ardent_mode = candidate_source == "ardent_profile"

    if not args.skip_raw_rebuild and not ardent_mode:
        sub_rc = run_subaward_network_triage.run(
            raw_dir,
            output_dir,
            dhs_only=True,
            min_award_amount=getattr(args, "min_amount", None) or 1_000_000,
            limit=getattr(args, "limit", None),
            top_n=None,
        )
        prime_rc = run_prime_award_triage.run(
            raw_dir,
            output_dir,
            dhs_only=True,
            min_award_amount=getattr(args, "min_amount", None) or 1_000_000,
            limit=getattr(args, "limit", None),
            top_n=None,
        )
        if sub_rc not in {0} or prime_rc not in {0}:
            raise RuntimeError(f"Raw rebuild failed: subaward rc={sub_rc}, prime rc={prime_rc}")

    existing_worklist = output_dir / "public_corroboration_worklist.csv"
    print("Stage 2: amount reconciliation / worklist reuse", flush=True)
    if not ardent_mode:
        if not (args.skip_raw_rebuild and existing_worklist.exists()):
            build_public_corroboration_worklist.run(
                output_dir,
                max_candidates=None,
                dhs_only=True,
                min_award_amount=getattr(args, "min_amount", None) or 1_000_000,
                top_n=args.top_n or 25,
            )
        if not (args.skip_raw_rebuild and (output_dir / "amount_reconciliation_warnings.csv").exists()):
            check_amount_reconciliation.run(argparse.Namespace(output_dir=output_dir))

    suspicion_path = fluid_dir / "01_suspicion_queue.csv"
    print("Stage 3: suspicion queue", flush=True)

    input_candidates_override = getattr(args, "input_candidates", None)
    resolved_candidate_path = _resolve_candidate_source(output_dir, candidate_source, input_candidates_override)
    min_suspicion_score = getattr(args, "min_suspicion_score", None)
    # --suspicion-limit defaults to --top-n to preserve previous behavior. When the user wants more
    # candidates generated than reviewed, they raise --suspicion-limit above --top-n.
    suspicion_limit = getattr(args, "suspicion_limit", None)
    if suspicion_limit is None:
        suspicion_limit = args.top_n or 25
    suspicion_limit = max(int(suspicion_limit), 0)

    # Rebuild the suspicion queue from the chosen candidate source whenever:
    #   * raw rebuild is enabled, OR
    #   * the cached queue is missing, OR
    #   * a non-default candidate source / explicit input override / non-default suspicion-limit
    #     / min_suspicion_score was passed (so the new larger queue is actually materialized).
    cached_default_run = (
        args.skip_raw_rebuild
        and suspicion_path.exists()
        and input_candidates_override is None
        and candidate_source == "public_corroboration_worklist"
        and getattr(args, "suspicion_limit", None) is None
        and min_suspicion_score is None
    )
    if cached_default_run:
        selected = pd.read_csv(suspicion_path, dtype="string", keep_default_na=False, low_memory=False)
        if args.top_n:
            selected = selected.head(max(int(args.top_n), 0)).copy()
        amount_warnings = pd.DataFrame()
    elif ardent_mode:
        # Ardent candidates are prime-only; they bypass relationship-only
        # filtering and the relationship amount reconciler.
        ardent_path = resolved_candidate_path or (output_dir / CANDIDATE_SOURCE_FILENAMES["ardent_profile"])
        selected = load_ardent_candidates(Path(ardent_path))
        # Sort by Ardent composite score descending so the highest-suspicion
        # candidates are reviewed first.
        if not selected.empty and "ardent_profile_score" in selected.columns:
            score_series = pd.to_numeric(selected["ardent_profile_score"], errors="coerce").fillna(0)
            selected = selected.assign(_score=score_series).sort_values("_score", ascending=False).drop(columns=["_score"]).reset_index(drop=True)
        if min_suspicion_score is not None and not selected.empty and "ardent_profile_score" in selected.columns:
            scores = pd.to_numeric(selected["ardent_profile_score"], errors="coerce").fillna(float("-inf"))
            selected = selected[scores >= float(min_suspicion_score)].copy()
        if getattr(args, "min_amount", None) is not None and not selected.empty and "amount_at_issue" in selected.columns:
            amounts = pd.to_numeric(selected["amount_at_issue"], errors="coerce").fillna(0)
            selected = selected[amounts >= float(args.min_amount)].copy()
        if suspicion_limit:
            selected = selected.head(suspicion_limit).copy()
        selected.to_csv(suspicion_path, index=False, quoting=csv.QUOTE_MINIMAL)
        if args.top_n:
            selected = selected.head(max(int(args.top_n), 0)).copy()
        amount_warnings = pd.DataFrame()
    else:
        input_df = load_candidate_input(output_dir, resolved_candidate_path)
        normalized = normalize_candidate_columns(input_df)
        normalized = _apply_min_suspicion_score(normalized, min_suspicion_score)
        selected, amount_warnings = export_corrected_review_candidates(
            normalized,
            relationship_only=True,
            min_amount=getattr(args, "min_amount", None),
            top_n=suspicion_limit or None,
        )
        if suspicion_limit:
            selected = selected.head(suspicion_limit).copy()
        selected.to_csv(suspicion_path, index=False, quoting=csv.QUOTE_MINIMAL)
        if args.top_n:
            selected = selected.head(max(int(args.top_n), 0)).copy()

    candidate_rows = selected.to_dict(orient="records")
    # Stamp source_pipeline provenance on every candidate so downstream artifacts
    # uniformly carry the column. Ardent rows already carry it; others get the default.
    candidate_provenance: dict[str, str] = {}
    for row in candidate_rows:
        if not _coerce_str(row.get("source_pipeline")):
            row["source_pipeline"] = SOURCE_PIPELINE_ARDENT if ardent_mode else SOURCE_PIPELINE_DEFAULT
        candidate_provenance[_first(row, "candidate_id")] = str(row.get("source_pipeline"))
    print(f"Stage 4: public-source evidence collection for {len(candidate_rows)} candidates", flush=True)
    evidence_rows, negative_rows, coverage_rows = collect_evidence_for_candidates(
        candidate_rows,
        live=bool(args.live),
        refresh=bool(args.refresh),
        run_id=run_id,
    )

    # Resolve Ardent live-deferred signals via the existing live-source providers,
    # emitting evidence rows in the canonical schema. This only runs for the
    # ardent_profile candidate source; it never fires for relationship candidates.
    if ardent_mode and args.live:
        ardent_evidence = resolve_ardent_live_signals(candidate_rows, run_id=run_id)
        evidence_rows.extend(ardent_evidence)

    # Stamp source_pipeline on every evidence and coverage row so downstream
    # outputs carry the provenance uniformly.
    for ev in evidence_rows:
        if not _coerce_str(ev.get("source_pipeline")):
            cid = _first(ev, "candidate_id")
            ev["source_pipeline"] = candidate_provenance.get(cid, SOURCE_PIPELINE_ARDENT if ardent_mode else SOURCE_PIPELINE_DEFAULT)
    for ev in negative_rows:
        if not _coerce_str(ev.get("source_pipeline")):
            cid = _first(ev, "candidate_id")
            ev["source_pipeline"] = candidate_provenance.get(cid, SOURCE_PIPELINE_ARDENT if ardent_mode else SOURCE_PIPELINE_DEFAULT)
    for cov in coverage_rows:
        if not _coerce_str(cov.get("source_pipeline")):
            cid = _first(cov, "candidate_id")
            cov["source_pipeline"] = candidate_provenance.get(cid, SOURCE_PIPELINE_ARDENT if ardent_mode else SOURCE_PIPELINE_DEFAULT)
    write_jsonl(evidence_dir / "live_public_evidence.jsonl", evidence_rows)
    write_csv(evidence_dir / "negative_searches.csv", negative_rows)
    write_csv(evidence_dir / "source_coverage.csv", coverage_rows)

    auto_rows, _auto_evidence, _auto_negative = review_func(
        candidate_rows,
        offline=True,
        refresh=bool(args.refresh),
    )
    print("Stage 5: automated reviewer scoring", flush=True)
    auto_path = fluid_dir / "02_auto_reviewer_results.csv"
    write_csv(auto_path, auto_rows)

    evidence_by_id = _group_by_candidate(evidence_rows)
    negative_by_id = _group_by_candidate(negative_rows)
    coverage_by_id = {_first(row, "candidate_id"): row for row in coverage_rows}
    auto_by_id = {_first(row, "candidate_id"): row for row in auto_rows}

    classifications: list[ClassificationResult] = []
    print("Stage 6: confirmation classification", flush=True)
    for candidate in candidate_rows:
        candidate_id = _first(candidate, "candidate_id")
        classifications.append(
            classify_candidate(
                candidate,
                auto_by_id.get(candidate_id, {}),
                evidence_by_id.get(candidate_id, []),
                coverage_by_id.get(candidate_id, {}),
                negative_by_id.get(candidate_id, []),
                allow_partial_source_coverage=bool(args.allow_partial_source_coverage),
            )
        )

    paths = write_final_outputs(
        output_dir=output_dir,
        candidates=candidate_rows,
        auto_rows=auto_rows,
        evidence_rows=evidence_rows,
        negative_rows=negative_rows,
        coverage_rows=coverage_rows,
        classifications=classifications,
        run_id=run_id,
    )
    paths["suspicion_queue"] = suspicion_path
    paths["auto_reviewer_results"] = auto_path
    paths["live_public_evidence"] = evidence_dir / "live_public_evidence.jsonl"
    paths["negative_searches"] = evidence_dir / "negative_searches.csv"
    paths["source_coverage"] = evidence_dir / "source_coverage.csv"
    print("Stage 7: finalization complete", flush=True)

    return {
        "run_id": run_id,
        "paths": paths,
        "classifications": classifications,
        "amount_summary": amount_reconciliation_summary(selected, amount_warnings),
        "candidates_considered": len(candidate_rows),
        "coverage_rows": coverage_rows,
    }


def _group_by_candidate(rows: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        grouped.setdefault(_first(row, "candidate_id"), []).append(row)
    return grouped


def _first(row: dict[str, Any], *keys: str) -> str:
    lower = {str(k).lower(): k for k in row.keys()}
    for key in keys:
        actual = lower.get(key.lower())
        if actual is not None:
            value = str(row.get(actual, "") or "").strip()
            if value and value.lower() not in {"nan", "none", "null", "<na>"}:
                return value
    return ""
