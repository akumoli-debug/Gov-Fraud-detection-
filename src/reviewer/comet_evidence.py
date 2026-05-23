"""Comet-assisted public-evidence schema, validation, and scoring.

This module is the single source of truth for:
  - the Comet evidence-item JSON schema,
  - validation and normalization,
  - deduplication by (candidate_id, source_url, claim_type),
  - score deltas applied per evidence item,
  - tier enforcement (uncited evidence can never reach high concern,
    contradiction tier requires a cited official or high-quality source).

This module never mentions fraud, criminal conduct, or wrongdoing. Callers
must keep all output language in the public-source procurement-integrity
review register.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any, Dict, Iterable, List, Tuple


VALID_CLAIM_TYPES = {
    "award_linkage",
    "sam_registration",
    "capability_fit",
    "operating_footprint",
    "negative_search",
    "benign_explanation",
    "public_contradiction",
    "network_pattern",
}

VALID_SOURCE_QUALITIES = {
    "official",
    "high_quality_secondary",
    "company_source",
    "low_quality_secondary",
    "uncited",
}

VALID_CONFIDENCES = {"low", "medium", "high"}

VALID_NEG_RESULTS = {"no_relevant_hits", "relevant_hit_found", "not_checked"}

VALID_TIERS = [
    "low_public_concern",
    "moderate_public_gap",
    "elevated_public_concern",
    "high_public_record_concern",
    "public_record_contradiction_review_needed",
]

# Score deltas per evidence item. Positive numbers add concern; negative
# numbers subtract concern. These are upper bounds: an uncited item is
# capped at +/-5 regardless of which other rule would otherwise apply.
UNCITED_MAX_ABS_DELTA = 5


def _b(v: Any) -> bool:
    if isinstance(v, bool):
        return v
    if isinstance(v, str):
        return v.strip().lower() in {"true", "yes", "1"}
    return bool(v)


def _coerce_evidence_item(raw: Dict[str, Any]) -> Dict[str, Any]:
    claim_type = str(raw.get("claim_type", "")).strip()
    if claim_type not in VALID_CLAIM_TYPES:
        claim_type = "award_linkage"  # safe default
    source_quality = str(raw.get("source_quality", "")).strip()
    source_url = str(raw.get("source_url", "") or "").strip()
    if source_quality not in VALID_SOURCE_QUALITIES:
        source_quality = "uncited" if not source_url else "low_quality_secondary"
    # An item without a URL is treated as uncited regardless of declared quality.
    if not source_url:
        source_quality = "uncited"
    confidence = str(raw.get("confidence", "")).strip()
    if confidence not in VALID_CONFIDENCES:
        confidence = "low"
    return {
        "claim_type": claim_type,
        "source_title": str(raw.get("source_title", "") or "").strip(),
        "source_url": source_url,
        "source_quality": source_quality,
        "finding": str(raw.get("finding", "") or "").strip(),
        "supports_benign_explanation": _b(raw.get("supports_benign_explanation")),
        "raises_public_concern": _b(raw.get("raises_public_concern")),
        "is_public_contradiction": _b(raw.get("is_public_contradiction")),
        "confidence": confidence,
    }


def _coerce_negative_search(raw: Dict[str, Any]) -> Dict[str, Any]:
    result = str(raw.get("result", "") or "").strip()
    if result not in VALID_NEG_RESULTS:
        result = "not_checked"
    return {
        "query": str(raw.get("query", "") or "").strip(),
        "result": result,
        "notes": str(raw.get("notes", "") or "").strip(),
    }


def validate_record(raw: Dict[str, Any]) -> Tuple[Dict[str, Any], List[str]]:
    """Validate one Comet candidate record. Returns (normalized_record, warnings)."""
    warnings: List[str] = []
    cid = str(raw.get("candidate_id", "") or "").strip()
    if not cid:
        warnings.append("missing candidate_id")
    prime = str(raw.get("prime_name", "") or "").strip()
    piid = str(raw.get("piid", "") or "").strip()

    items = raw.get("evidence_items") or []
    if not isinstance(items, list):
        warnings.append("evidence_items is not a list")
        items = []
    norm_items = [_coerce_evidence_item(i if isinstance(i, dict) else {}) for i in items]

    neg = raw.get("negative_searches_completed") or []
    if not isinstance(neg, list):
        warnings.append("negative_searches_completed is not a list")
        neg = []
    norm_neg = [_coerce_negative_search(n if isinstance(n, dict) else {}) for n in neg]

    bottom_line = str(raw.get("bottom_line", "") or "").strip()

    recommended_tier = str(raw.get("recommended_tier", "") or "").strip()
    if recommended_tier and recommended_tier not in VALID_TIERS:
        warnings.append(f"unknown recommended_tier '{recommended_tier}'")
        recommended_tier = ""

    return (
        {
            "candidate_id": cid,
            "prime_name": prime,
            "piid": piid,
            "evidence_items": norm_items,
            "negative_searches_completed": norm_neg,
            "bottom_line": bottom_line,
            "recommended_tier": recommended_tier,
        },
        warnings,
    )


def load_evidence_file(path: Path) -> List[Dict[str, Any]]:
    """Load Comet-filled evidence from .jsonl or .csv. Skip blank/invalid lines."""
    records: List[Dict[str, Any]] = []
    if path.suffix.lower() == ".csv":
        with path.open() as f:
            reader = csv.DictReader(f)
            grouped: Dict[str, Dict[str, Any]] = {}
            for row in reader:
                cid = (row.get("candidate_id") or "").strip()
                if not cid:
                    continue
                rec = grouped.setdefault(cid, {
                    "candidate_id": cid,
                    "prime_name": row.get("prime_name", ""),
                    "piid": row.get("piid", ""),
                    "evidence_items": [],
                    "negative_searches_completed": [],
                    "bottom_line": "",
                    "recommended_tier": row.get("recommended_tier", "") or "",
                })
                if row.get("claim_type") or row.get("source_url") or row.get("finding"):
                    rec["evidence_items"].append({
                        "claim_type": row.get("claim_type", ""),
                        "source_title": row.get("source_title", ""),
                        "source_url": row.get("source_url", ""),
                        "source_quality": row.get("source_quality", ""),
                        "finding": row.get("finding", ""),
                        "supports_benign_explanation": row.get("supports_benign_explanation", ""),
                        "raises_public_concern": row.get("raises_public_concern", ""),
                        "is_public_contradiction": row.get("is_public_contradiction", ""),
                        "confidence": row.get("confidence", ""),
                    })
                if row.get("negative_search_query") or row.get("negative_search_result"):
                    rec["negative_searches_completed"].append({
                        "query": row.get("negative_search_query", ""),
                        "result": row.get("negative_search_result", "not_checked"),
                        "notes": row.get("negative_search_notes", ""),
                    })
                if row.get("bottom_line"):
                    rec["bottom_line"] = row["bottom_line"]
            records.extend(grouped.values())
    else:
        with path.open() as f:
            for line in f:
                s = line.strip()
                if not s:
                    continue
                try:
                    records.append(json.loads(s))
                except json.JSONDecodeError:
                    continue
    return records


def dedupe_evidence_items(items: List[Dict[str, Any]], candidate_id: str) -> List[Dict[str, Any]]:
    seen: set[Tuple[str, str, str]] = set()
    out: List[Dict[str, Any]] = []
    for it in items:
        key = (candidate_id, it.get("source_url", ""), it.get("claim_type", ""))
        # Empty source_url means uncited — dedupe by (cid, claim_type, finding[:80])
        if not it.get("source_url"):
            key = (candidate_id, it.get("claim_type", ""), it.get("finding", "")[:80])
        if key in seen:
            continue
        seen.add(key)
        out.append(it)
    return out


def _delta_for_item(it: Dict[str, Any]) -> Tuple[int, str]:
    """Return (signed_delta, reason) for an evidence item.

    Positive deltas raise concern; negative deltas lower it.
    """
    sq = it.get("source_quality", "")
    ct = it.get("claim_type", "")
    if it.get("is_public_contradiction") and sq in {"official", "high_quality_secondary"}:
        return (50, f"cited public contradiction ({sq})")
    if it.get("raises_public_concern"):
        if ct == "public_contradiction" and sq in {"official", "high_quality_secondary"}:
            return (50, f"cited contradiction claim ({sq})")
        if ct in {"sam_registration"} and sq == "official":
            return (35, "official SAM/protest/OIG/litigation/enforcement signal")
        if ct == "capability_fit" and sq in {"official", "high_quality_secondary", "company_source"}:
            return (25, f"capability mismatch from credible source ({sq})")
        if ct == "operating_footprint" and sq in {"official", "high_quality_secondary", "company_source"}:
            return (20, f"thin operating footprint signal ({sq})")
        if sq == "uncited":
            return (5, "uncited claim raising concern (capped)")
        return (15, f"other concern signal ({sq})")
    if it.get("supports_benign_explanation"):
        if ct == "sam_registration" and sq == "official":
            return (-20, "official SAM active + relevant NAICS")
        if ct == "capability_fit" and sq in {"official", "high_quality_secondary", "company_source"}:
            return (-20, "website / past performance supports scope")
        if ct == "negative_search" and sq in {"official", "high_quality_secondary"}:
            return (-15, "negative search completed with no relevant hits")
        if ct == "benign_explanation" and sq in {"official", "high_quality_secondary"}:
            return (-15, "obvious lawful procurement explanation cited")
        if ct == "award_linkage" and sq in {"official", "high_quality_secondary"}:
            return (-15, "award/subaward linkage clean (cited)")
        if sq == "uncited":
            return (-5, "uncited benign signal (capped)")
        return (-10, f"other benign signal ({sq})")
    return (0, "no scoring effect")


def score_record(record: Dict[str, Any]) -> Dict[str, Any]:
    items = record.get("evidence_items", [])
    neg = record.get("negative_searches_completed", [])
    deltas: List[Tuple[int, str, Dict[str, Any]]] = []
    cited_official_or_high_count = 0
    cited_contradiction = False
    for it in items:
        delta, reason = _delta_for_item(it)
        if it.get("source_quality") == "uncited":
            # Hard cap on uncited impact.
            if delta > UNCITED_MAX_ABS_DELTA:
                delta = UNCITED_MAX_ABS_DELTA
            if delta < -UNCITED_MAX_ABS_DELTA:
                delta = -UNCITED_MAX_ABS_DELTA
        else:
            if it.get("source_quality") in {"official", "high_quality_secondary"}:
                cited_official_or_high_count += 1
                if it.get("is_public_contradiction"):
                    cited_contradiction = True
        deltas.append((delta, reason, it))

    # Completed negative searches (no relevant hit) add bounded benign weight,
    # only if at least one is documented; missing or not_checked → 0.
    completed_neg = [n for n in neg if n.get("result") == "no_relevant_hits"]
    not_checked_neg = [n for n in neg if n.get("result") == "not_checked"]
    if completed_neg:
        deltas.append((-15, f"{len(completed_neg)} negative searches completed with no relevant hit", {}))

    raw_score = sum(d for d, _, _ in deltas)
    score = max(0, min(100, raw_score))

    has_meaningful_benign = sum(d for d, _, _ in deltas if d < 0) <= -25

    # Tier with enforcement.
    raw_tier = (
        "public_record_contradiction_review_needed" if score >= 81 else
        "high_public_record_concern" if score >= 61 else
        "elevated_public_concern" if score >= 41 else
        "moderate_public_gap" if score >= 21 else
        "low_public_concern"
    )
    if raw_tier == "public_record_contradiction_review_needed" and not cited_contradiction:
        raw_tier = "high_public_record_concern"
    if raw_tier == "high_public_record_concern" and cited_official_or_high_count == 0:
        # Uncited evidence cannot drive high concern.
        raw_tier = "elevated_public_concern"

    return {
        "candidate_id": record.get("candidate_id", ""),
        "prime_name": record.get("prime_name", ""),
        "piid": record.get("piid", ""),
        "evidence_items": items,
        "negative_searches_completed": neg,
        "bottom_line": record.get("bottom_line", ""),
        "recommended_tier_from_comet": record.get("recommended_tier", ""),
        "score_from_comet_evidence": score,
        "conviction_tier_from_comet_evidence": raw_tier,
        "deltas": [
            {"delta": d, "reason": r, "source_url": (it.get("source_url", "") if isinstance(it, dict) else "")}
            for d, r, it in deltas
        ],
        "cited_official_or_high_count": cited_official_or_high_count,
        "cited_contradiction": cited_contradiction,
        "completed_negative_search_count": len(completed_neg),
        "not_checked_negative_search_count": len(not_checked_neg),
    }


def ingest(records: Iterable[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Validate, dedupe per candidate, and score. Returns (scored, warnings)."""
    all_warnings: List[str] = []
    scored: List[Dict[str, Any]] = []
    by_cid: Dict[str, Dict[str, Any]] = {}
    for raw in records:
        norm, warns = validate_record(raw if isinstance(raw, dict) else {})
        if warns:
            for w in warns:
                all_warnings.append(f"{norm.get('candidate_id','?')}: {w}")
        if not norm["candidate_id"]:
            continue
        existing = by_cid.get(norm["candidate_id"])
        if existing is None:
            by_cid[norm["candidate_id"]] = norm
        else:
            existing["evidence_items"].extend(norm["evidence_items"])
            existing["negative_searches_completed"].extend(norm["negative_searches_completed"])
            if not existing["bottom_line"]:
                existing["bottom_line"] = norm["bottom_line"]
            if not existing["recommended_tier"]:
                existing["recommended_tier"] = norm["recommended_tier"]
    for cid, rec in by_cid.items():
        rec["evidence_items"] = dedupe_evidence_items(rec["evidence_items"], cid)
        scored.append(score_record(rec))
    return scored, all_warnings


def coverage_grade_from_comet(record: Dict[str, Any]) -> str:
    cited_count = record.get("cited_official_or_high_count", 0)
    has_negative = record.get("completed_negative_search_count", 0) > 0
    has_official_sam = any(
        it.get("claim_type") == "sam_registration" and it.get("source_quality") == "official"
        for it in record.get("evidence_items", [])
    )
    has_official_usaspending = any(
        it.get("claim_type") == "award_linkage" and it.get("source_quality") == "official"
        for it in record.get("evidence_items", [])
    )
    if has_official_sam and has_official_usaspending and has_negative and cited_count >= 3:
        return "A"
    if cited_count >= 2 and has_negative:
        return "B"
    if cited_count >= 1:
        return "C"
    return "D"
