"""Typology intersection scoring for contradiction-focused review."""

from __future__ import annotations

import json
from collections import defaultdict
from typing import Any

from src.reviewer.latent_signal_extractors import parse_amount
from src.reviewer.source_quality_audit import parse_factors


INTERSECTION_FIELDS = [
    "candidate_id",
    "entity",
    "piid",
    "amount",
    "typologies_triggered",
    "typology_count",
    "has_state_registration_contradiction",
    "has_pass_through_mismatch",
    "has_competition_modification_pattern",
    "has_price_or_quantity_outlier",
    "has_official_non_procurement_source",
    "has_hard_public_contradiction",
    "source_quality_score",
    "contradiction_priority_score",
]


def _bool(value: bool) -> str:
    return "yes" if value else "no"


def _audit_index(audit_rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    grouped: dict[str, dict[str, Any]] = defaultdict(lambda: {"official_non_proc": 0, "hard": False, "concern": 0, "metadata": 0})
    for row in audit_rows:
        cid = str(row.get("candidate_id", ""))
        if row.get("is_procurement_metadata_only") == "True":
            grouped[cid]["metadata"] += 1
        if row.get("is_official_or_quasi_concern_source") == "True":
            grouped[cid]["official_non_proc"] += 1
            grouped[cid]["concern"] += 1
        if row.get("hard_public_contradiction_supported") == "True":
            grouped[cid]["hard"] = True
    return grouped


def build_intersections(rows: list[dict[str, Any]], audit_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    audit = _audit_index(audit_rows)
    out: list[dict[str, Any]] = []
    for row in rows:
        typologies = {typology for typology in str(row.get("typologies", "")).split(";") if typology}
        if not typologies:
            continue
        cid = str(row.get("candidate_id", ""))
        a = audit.get(cid, {})
        has_state = "state_registration_contradiction" in typologies
        has_pass = "pass_through_or_subcontracting_mismatch" in typologies
        has_comp = "competition_modification_pattern" in typologies
        has_price = "price_or_quantity_outlier" in typologies
        official_non_proc = int(a.get("official_non_proc", 0) or 0)
        hard = bool(a.get("hard", False))
        source_quality_score = official_non_proc * 25 + (30 if hard else 0)
        combo_score = 0
        if has_state and has_comp:
            combo_score += 35
        if has_state and has_pass:
            combo_score += 35
        if has_pass and has_comp and has_price:
            combo_score += 30
        if has_pass and has_price:
            combo_score += 15
        if has_price and len(typologies) == 1:
            combo_score -= 20
        if all(f.get("gap_only") for f in parse_factors(row)):
            combo_score -= 10
        priority = max(0, source_quality_score + combo_score + min(20, len(typologies) * 5))
        out.append(
            {
                "candidate_id": cid,
                "entity": row.get("entity", ""),
                "piid": row.get("piid", ""),
                "amount": row.get("amount_at_issue", ""),
                "typologies_triggered": ";".join(sorted(typologies)),
                "typology_count": len(typologies),
                "has_state_registration_contradiction": _bool(has_state),
                "has_pass_through_mismatch": _bool(has_pass),
                "has_competition_modification_pattern": _bool(has_comp),
                "has_price_or_quantity_outlier": _bool(has_price),
                "has_official_non_procurement_source": _bool(official_non_proc > 0),
                "has_hard_public_contradiction": _bool(hard),
                "source_quality_score": source_quality_score,
                "contradiction_priority_score": priority,
            }
        )
    out.sort(key=lambda r: (-int(r["contradiction_priority_score"]), -int(r["typology_count"]), r["entity"], r["piid"]))
    return out


def price_only(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [row for row in rows if set(str(row.get("typologies", "")).split(";")) == {"price_or_quantity_outlier"}]
