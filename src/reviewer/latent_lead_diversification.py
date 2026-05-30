"""Cluster and diversify second-pass latent DHS leads."""

from __future__ import annotations

import csv
import hashlib
import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Any

from src.reviewer.benign_incumbent_resolver import award_scope_family, piid_family
from src.reviewer.latent_signal_extractors import clean_text, norm_id, norm_name, parse_amount


def load_csv(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8-sig") as fh:
        return list(csv.DictReader(fh))


def write_csv(path: Path, rows: list[dict[str, Any]], fieldnames: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def stable_id(*parts: Any, prefix: str = "cluster") -> str:
    base = "|".join(clean_text(part) for part in parts)
    return f"{prefix}-{hashlib.sha1(base.encode('utf-8')).hexdigest()[:12]}"


def entity_cluster_key(row: dict[str, Any]) -> str:
    for key in ("parent_uei", "parent_recipient_uei", "ultimate_parent_uei", "recipient_uei", "prime_uei", "subawardee_uei"):
        value = norm_id(row.get(key))
        if value:
            return f"uei:{value}"
    parent_name = norm_name(row.get("parent_recipient_name") or row.get("ultimate_parent_name"))
    if parent_name:
        return f"name:{parent_name}"
    return f"name:{norm_name(row.get('entity') or row.get('recipient_or_prime'))}"


def description_signature(text: Any) -> str:
    words = [
        word
        for word in re.findall(r"[a-z0-9]+", clean_text(text).lower())
        if word not in {"the", "and", "for", "with", "services", "service", "support", "contract", "award", "provide"}
    ]
    return " ".join(words[:8]) or "blank_description"


def factor_signature(row: dict[str, Any]) -> str:
    raw = clean_text(row.get("concern_factors_json"))
    if not raw:
        return ""
    try:
        factors = json.loads(raw)
    except json.JSONDecodeError:
        return ""
    names = sorted(clean_text(item.get("factor")) for item in factors if isinstance(item, dict))
    return "|".join(name for name in names if name)


def material_profile(row: dict[str, Any]) -> str:
    naics = clean_text(row.get("naics"))[:3]
    psc = clean_text(row.get("psc"))[:2]
    return "|".join(
        [
            clean_text(row.get("dhs_component")),
            award_scope_family(row),
            naics,
            psc,
            description_signature(row.get("award_description")),
            factor_signature(row),
        ]
    )


def has_clean_award_linkage(row: dict[str, Any]) -> bool:
    """Return true when a second-pass top lead is tied to a specific award row."""
    candidate_type = clean_text(row.get("candidate_type")).lower()
    amount_source = clean_text(row.get("amount_at_issue_source")).lower()
    piid_or_key = bool(clean_text(row.get("piid")) or clean_text(row.get("contract_award_unique_key")))
    if candidate_type == "entity_profile":
        return False
    if "entity_aggregate" in amount_source or "aggregate" in amount_source:
        return False
    return piid_or_key


def materially_different(existing: dict[str, Any], candidate: dict[str, Any]) -> bool:
    differences = 0
    if clean_text(existing.get("dhs_component")) != clean_text(candidate.get("dhs_component")):
        differences += 1
    if award_scope_family(existing) != award_scope_family(candidate):
        differences += 1
    if clean_text(existing.get("naics"))[:3] != clean_text(candidate.get("naics"))[:3]:
        differences += 1
    if clean_text(existing.get("psc"))[:2] != clean_text(candidate.get("psc"))[:2]:
        differences += 1
    if description_signature(existing.get("award_description")) != description_signature(candidate.get("award_description")):
        differences += 1
    if factor_signature(existing) != factor_signature(candidate):
        differences += 1
    return differences >= 4


def cluster_leads(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    clusters: dict[str, list[dict[str, Any]]] = defaultdict(list)
    family_counts: dict[tuple[str, str], int] = defaultdict(int)
    for row in rows:
        key = entity_cluster_key(row)
        clusters[key].append(row)
        family_counts[(key, piid_family(row))] += 1

    out: list[dict[str, Any]] = []
    for key, members in clusters.items():
        cluster_id = stable_id(key)
        total_amount = sum(parse_amount(row.get("amount_at_issue")) for row in members)
        material_groups = {material_profile(row) for row in members}
        for row in members:
            enriched = dict(row)
            family = piid_family(row)
            enriched.update(
                {
                    "cluster_id": cluster_id,
                    "cluster_key": key,
                    "normalized_entity_cluster": key.split(":", 1)[-1],
                    "material_profile": material_profile(row),
                    "cluster_size": len(members),
                    "cluster_total_amount": f"{total_amount:.2f}",
                    "cluster_material_profile_count": len(material_groups),
                    "piid_family": family,
                    "repeated_award_family_flag": "yes" if family and family_counts[(key, family)] > 1 else "no",
                }
            )
            out.append(enriched)
    out.sort(
        key=lambda row: (
            row.get("cluster_id", ""),
            -int(float(row.get("latent_public_record_concern_score") or 0)),
            -parse_amount(row.get("amount_at_issue")),
        )
    )
    return out


def diversify_leads(rows: list[dict[str, Any]], top_n: int) -> list[dict[str, Any]]:
    """Select a diversified elevated lead list.

    Default behavior is one selected row per normalized entity cluster. A later
    row from the same entity can enter only when its component, coding,
    description, and factor stack are materially different from selected rows.
    """
    eligible = [
        row
        for row in rows
        if clean_text(row.get("second_pass_route")) != "agency_file_linkage_needed"
        and has_clean_award_linkage(row)
    ]
    eligible.sort(
        key=lambda row: (
            -int(float(row.get("second_pass_public_record_concern_score") or row.get("latent_public_record_concern_score") or 0)),
            -int(float(row.get("positive_concern_factor_count") or 0)),
            -parse_amount(row.get("amount_at_issue")),
            norm_name(row.get("entity")),
        )
    )

    selected: list[dict[str, Any]] = []
    by_cluster: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in eligible:
        cluster_id = clean_text(row.get("cluster_id"))
        current = by_cluster[cluster_id]
        if not current or all(materially_different(existing, row) for existing in current):
            selected_row = dict(row)
            selected_row["diversified_rank"] = len(selected) + 1
            selected.append(selected_row)
            current.append(selected_row)
        if len(selected) >= top_n:
            break
    return selected


def parse_concern_factors(row: dict[str, Any]) -> list[dict[str, Any]]:
    raw = clean_text(row.get("concern_factors_json"))
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return []
    return [item for item in parsed if isinstance(item, dict)]
