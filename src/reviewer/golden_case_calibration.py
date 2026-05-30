"""Golden-case replay for conservative procurement-integrity calibration."""

from __future__ import annotations

import csv
import json
from collections import Counter
from pathlib import Path
from typing import Any

from src.reviewer.ardent_style_packets import score_candidates as score_ardent_candidates
from src.reviewer.award_history_features import award_history_features
from src.reviewer.latent_signal_extractors import clean_text
from src.reviewer.procurement_asymmetry import build_procurement_asymmetry_features
from src.reviewer.route_normalization import normalize_route
from src.reviewer.score_normalization import bounded_score_for_gate, normalize_score
from src.reviewer.signal_quality_audit import SIGNAL_QUALITY_FIELDS, audit_row, build_signal_quality_audit
from src.reviewer.vendor_freshness import build_vendor_freshness_features, score_freshness_overlay


SCORECARD_FIELDS = ["check", "status", "observed", "expected", "raw_signal_score", "final_score_0_100", "notes"]

REVIEW_ROUTES = {
    "agency_file_needed_not_publicly_confirmable",
    "elevated_public_record_concern",
    "high_public_record_concern",
}

ROUTE_RANK = {
    "benign_explanation_confirmed": 0,
    "public_gap_only": 1,
    "agency_file_needed_not_publicly_confirmable": 2,
    "elevated_public_record_concern": 3,
    "high_public_record_concern": 4,
}

EXPECTED_SIGNAL_CLASSES = {
    "direct_public_contradiction",
    "official_process_irregularity",
    "regulated_capability_gap",
    "vendor_freshness_asymmetry",
    "generic_absence",
}


def load_fixture(path: Path) -> dict[str, Any]:
    with path.open(encoding="utf-8") as fh:
        return json.load(fh)


def run_calibration(fixture_path: Path, output_dir: Path) -> dict[str, Any]:
    fixture = load_fixture(fixture_path)
    result = evaluate_fixture(fixture)
    output_dir.mkdir(parents=True, exist_ok=True)
    write_scorecard(output_dir / "ardent_style_calibration_scorecard.csv", result["scorecard"])
    write_report(output_dir / "ardent_style_calibration_report.md", result)
    return result


def evaluate_fixture(fixture: dict[str, Any]) -> dict[str, Any]:
    candidate = dict(fixture["candidate"])
    candidate.setdefault("candidate_id", "golden-ardent-style")
    candidates = [candidate]
    claims = list(fixture.get("claims", []))
    contradictions = list(fixture.get("contradictions", []))
    capability = list(fixture.get("capability_rows", []))
    timeline = list(fixture.get("timeline_rows", []))
    signature = list(fixture.get("signature_rows", []))
    entity_diff = list(fixture.get("entity_diff_rows", []))
    negative = list(fixture.get("negative_rows", []))
    raw_rows = list(fixture.get("raw_rows", []))

    history = list(fixture.get("award_history_rows") or award_history_features(candidates, raw_rows))
    freshness = build_vendor_freshness_features(candidates, history)
    asymmetry = build_procurement_asymmetry_features(candidates)
    claims_by_id = _group(claims)
    contradictions_by_id = _group(contradictions)
    ardent_scored = score_ardent_candidates(candidates, claims, contradictions, capability, timeline, signature, entity_diff, negative)
    freshness_scored = score_freshness_overlay(candidates, freshness, history, asymmetry, claims_by_id, contradictions_by_id)
    final_rows = combine_calibration_scores(candidates, ardent_scored, freshness_scored)
    signal_audit = build_signal_quality_audit(candidates, ardent_scored + freshness_scored, contradictions, capability, entity_diff, asymmetry, history)

    for signal in fixture.get("generic_absence_signals", []):
        signal_audit.append(
            audit_row(
                candidate,
                signal.get("signal", ""),
                signal.get("source", ""),
                signal.get("notes", "Generic absence is context only and cannot independently support elevation."),
            )
        )

    final = final_rows[0]
    classes = Counter(row["signal_class"] for row in signal_audit)
    generic_support = sorted(
        {
            row["can_independently_support_elevation"]
            for row in signal_audit
            if row["signal_class"] == "generic_absence"
        }
    )
    missing_classes = sorted(EXPECTED_SIGNAL_CLASSES - set(classes))
    missing_fields = missing_elevation_fields(final, claims, contradictions, capability, entity_diff, timeline)
    scorecard = build_scorecard(final, classes, generic_support, missing_classes)
    for row in scorecard:
        row["raw_signal_score"] = str(final.get("raw_signal_score", ""))
        row["final_score_0_100"] = str(final.get("final_score_0_100", ""))

    return {
        "fixture_name": fixture.get("case_name", "Ardent-style golden calibration fixture"),
        "purpose": fixture.get("purpose", "Public-source procurement-integrity triage calibration."),
        "candidate": candidate,
        "final_row": final,
        "caught": final["final_route"] in REVIEW_ROUTES,
        "signal_audit": signal_audit,
        "signal_class_counts": dict(classes),
        "missing_signal_classes": missing_classes,
        "missing_elevation_fields": missing_fields,
        "underpowered_modules": underpowered_modules(final, missing_classes, missing_fields),
        "scorecard": scorecard,
        "ardent_scored": ardent_scored,
        "freshness_scored": freshness_scored,
        "history": history,
        "freshness": freshness,
        "asymmetry": asymmetry,
    }


def combine_calibration_scores(
    candidates: list[dict[str, Any]],
    ardent_rows: list[dict[str, Any]],
    freshness_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    ardent = {row["candidate_id"]: row for row in ardent_rows}
    fresh = {row["candidate_id"]: row for row in freshness_rows}
    rows: list[dict[str, Any]] = []
    for candidate in candidates:
        cid = clean_text(candidate.get("candidate_id"))
        arow = ardent.get(cid, {})
        frow = fresh.get(cid, {})
        raw_score = max(_int(arow.get("ardent_overlay_score")), _int(frow.get("freshness_overlay_score")))
        official = max(
            _int(arow.get("official_or_quasi_contradiction_source_count")),
            _int(frow.get("official_or_quasi_source_count")),
        )
        hard = max(_int(arow.get("hard_official_contradiction_count")), _int(frow.get("hard_official_contradiction_count")))
        factors = max(_int(arow.get("independent_concern_factor_count")), _int(frow.get("independent_factor_count")))
        strong_benign = clean_text(arow.get("strong_benign_explanation")).lower() == "yes" or clean_text(candidate.get("benign_explanation_strength")).lower() == "strong"
        route = normalize_route(
            arow.get("ardent_style_route") or frow.get("freshness_route") or candidate.get("final_route"),
            score=bounded_score_for_gate(raw_score),
            official_sources=official,
            hard_contradictions=hard,
            independent_factors=factors,
            strong_benign=strong_benign,
            known_public_case=clean_text(candidate.get("known_public_adverse_case_found")).lower() in {"yes", "true", "1"},
        )
        normalized = normalize_score(
            raw_score,
            route=route,
            official_sources=official,
            hard_contradictions=hard,
            independent_factors=factors,
            strong_benign=strong_benign,
            known_public_case=clean_text(candidate.get("known_public_adverse_case_found")).lower() in {"yes", "true", "1"},
        )
        rows.append(
            {
                "candidate_id": cid,
                "entity": candidate.get("entity", ""),
                "PIID": candidate.get("piid", ""),
                "amount_at_issue": candidate.get("amount_at_issue", ""),
                "raw_signal_score": normalized.raw_signal_score,
                "final_score_0_100": normalized.final_score_0_100,
                "final_score": normalized.final_score_0_100,
                "final_route": route,
                "gate_status": normalized.gate_status,
                "route_explanation": normalized.route_explanation,
                "official_or_quasi_source_count": official,
                "hard_public_contradiction_count": hard,
                "independent_factor_count": factors,
                "primary_signals": "; ".join(piece for piece in (arow.get("score_reasons"), frow.get("score_reasons")) if clean_text(piece)),
                "benign_explanation_summary": candidate.get("benign_explanation_summary", ""),
            }
        )
    return rows


def build_scorecard(
    final: dict[str, Any],
    classes: Counter[str],
    generic_support: list[str],
    missing_classes: list[str],
) -> list[dict[str, str]]:
    rows = [
        _check(
            "direct_public_contradiction recognized",
            classes["direct_public_contradiction"] > 0,
            str(classes["direct_public_contradiction"]),
            ">= 1",
            "Official/public-record contradiction signals should be visible.",
        ),
        _check(
            "official_process_irregularity recognized",
            classes["official_process_irregularity"] > 0,
            str(classes["official_process_irregularity"]),
            ">= 1",
            "Sole-source, urgency, letter-contract, or ratification signals should be context factors.",
        ),
        _check(
            "regulated_capability_gap recognized",
            classes["regulated_capability_gap"] > 0,
            str(classes["regulated_capability_gap"]),
            ">= 1",
            "Registry/capability gaps should be recognized when tied to a regulated service.",
        ),
        _check(
            "vendor_freshness_asymmetry recognized",
            classes["vendor_freshness_asymmetry"] > 0,
            str(classes["vendor_freshness_asymmetry"]),
            ">= 1",
            "First-federal/DHS or new-entity asymmetry should be visible but not standalone elevation.",
        ),
        _check(
            "generic_absence not over-weighted",
            set(generic_support).issubset({"no"}) and bool(generic_support),
            ", ".join(generic_support) or "none",
            "no",
            "Weak footprint/missing website style context cannot independently support elevation.",
        ),
        _check("route is not public_gap_only", final["final_route"] != "public_gap_only", final["final_route"], "not public_gap_only", ""),
        _check(
            "route is not benign_explanation_confirmed",
            final["final_route"] != "benign_explanation_confirmed",
            final["final_route"],
            "not benign_explanation_confirmed",
            "",
        ),
        _check(
            "final route is review-eligible",
            final["final_route"] in REVIEW_ROUTES,
            final["final_route"],
            "agency_file_needed_not_publicly_confirmable or higher",
            "",
        ),
        _check(
            "multiple official contradictions can elevate",
            ROUTE_RANK.get(final["final_route"], 0) >= ROUTE_RANK["elevated_public_record_concern"] if _int(final.get("official_or_quasi_source_count")) >= 2 else True,
            final["final_route"],
            "elevated_public_record_concern or higher when 2+ official sources are present",
            "",
        ),
    ]
    if missing_classes:
        rows.append(_check("all expected signal classes present", False, ", ".join(missing_classes), "none missing", ""))
    else:
        rows.append(_check("all expected signal classes present", True, "none missing", "none missing", ""))
    return rows


def missing_elevation_fields(
    final: dict[str, Any],
    claims: list[dict[str, Any]],
    contradictions: list[dict[str, Any]],
    capability: list[dict[str, Any]],
    entity_diff: list[dict[str, Any]],
    timeline: list[dict[str, Any]],
) -> list[str]:
    missing: list[str] = []
    if not claims:
        missing.append("parsed J&A or justification load-bearing claims")
    if not contradictions:
        missing.append("official/public-record contradiction rows")
    if not any(row.get("contradiction_flag") == "yes" for row in capability):
        missing.append("regulated registry or capability gap evidence")
    if not entity_diff:
        missing.append("SAM/state/entity representation evidence")
    if not any(row.get("timeline_issue_flag") == "yes" for row in timeline):
        missing.append("letter-contract definitization or ratification timeline evidence")
    if _int(final.get("official_or_quasi_source_count")) < 2:
        missing.append("second official or quasi-official source")
    if _int(final.get("independent_factor_count")) < 4:
        missing.append("four independent source-backed factors for the high gate")
    if _int(final.get("final_score")) < 80:
        missing.append("80+ score required for high_public_record_concern")
    return missing


def underpowered_modules(final: dict[str, Any], missing_classes: list[str], missing_fields: list[str]) -> list[str]:
    modules: list[str] = []
    if final["final_route"] in {"public_gap_only", "benign_explanation_confirmed"}:
        modules.append("route normalization or scoring did not preserve review eligibility for the golden fixture")
    if missing_classes:
        modules.append("signal-quality audit did not classify: " + ", ".join(missing_classes))
    if "official/public-record contradiction rows" in missing_fields:
        modules.append("official-document contradiction extraction")
    if "regulated registry or capability gap evidence" in missing_fields:
        modules.append("regulated capability checks")
    if "letter-contract definitization or ratification timeline evidence" in missing_fields:
        modules.append("letter-contract timeline checks")
    return modules or ["No underpowered module detected by the golden fixture."]


def write_scorecard(path: Path, rows: list[dict[str, str]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=SCORECARD_FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def write_report(path: Path, result: dict[str, Any]) -> None:
    final = result["final_row"]
    fired = [row for row in result["signal_audit"] if row["signal_class"] != "generic_absence"]
    failed = result["missing_signal_classes"]
    lines = [
        "# Golden-Case Calibration Report",
        "",
        "Public-source procurement-integrity triage only. This synthetic fixture is a calibration replay, not an allegation, adjudication, or finding.",
        "",
        "## 1. Would the v1 core pipeline catch an Ardent-style case?",
        "",
        f"- Answer: {'yes' if result['caught'] else 'no'}",
        f"- Route: {final['final_route']}",
        f"- Bounded score: {final['final_score_0_100']}",
        f"- Raw signal score: {final['raw_signal_score']}",
        f"- Gate status: {final['gate_status']}",
        f"- Official/quasi-official source count: {final['official_or_quasi_source_count']}",
        f"- Independent factor count: {final['independent_factor_count']}",
        "",
        "## 2. Which signals fired?",
        "",
    ]
    for row in fired:
        lines.append(f"- {row['signal_class']}: {row['signal']} ({row['source'] or 'loaded fixture'})")
    lines.extend(["", "## 3. Which signals failed to fire?", ""])
    if failed:
        lines.extend(f"- {item}" for item in failed)
    else:
        lines.append("- None of the expected calibration signal classes failed to fire.")
    lines.extend(["", "## 4. Which modules are underpowered?", ""])
    lines.extend(f"- {item}" for item in result["underpowered_modules"])
    lines.extend(["", "## 5. Which missing fields prevent elevation?", ""])
    if result["missing_elevation_fields"]:
        lines.extend(f"- {item}" for item in result["missing_elevation_fields"])
    else:
        lines.append("- No fixture field is blocking elevation under the current gate.")
    lines.extend(
        [
            "",
            "## 6. What needs to be ingested for real-world use?",
            "",
            "- SAM.gov opportunity records, J&A/justification attachments, sole-source notices, limited-source notices, amendments, and award notices.",
            "- Procurement forecasts that label requirements as new, recompete, bridge, incumbent, or no-current-contract.",
            "- RFI, sources-sought, and alternate-source interest records when public.",
            "- SAM entity snapshots, state business records, address classifications, and applicable regulated-service registry lookups.",
            "- USAspending/FPDS prime history and FFATA subaward history sufficient to test affirmative prior-performance claims.",
            "",
            "## Generic Absence Treatment",
            "",
        ]
    )
    generic = [row for row in result["signal_audit"] if row["signal_class"] == "generic_absence"]
    for row in generic or []:
        lines.append(f"- {row['signal']}: independently supports elevation = {row['can_independently_support_elevation']}")
    if not generic:
        lines.append("- No generic-absence signal was present in the fixture.")
    path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")


def _group(rows: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        grouped.setdefault(clean_text(row.get("candidate_id")), []).append(row)
    return grouped


def _check(check: str, passed: bool, observed: str, expected: str, notes: str) -> dict[str, str]:
    return {
        "check": check,
        "status": "pass" if passed else "fail",
        "observed": observed,
        "expected": expected,
        "raw_signal_score": "",
        "final_score_0_100": "",
        "notes": notes,
    }


def _int(value: Any) -> int:
    try:
        return int(float(clean_text(value) or 0))
    except ValueError:
        return 0
