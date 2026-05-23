"""Index evidence records by candidate_id and extract reviewer-relevant subsets."""

from __future__ import annotations

from collections import defaultdict
import re
from typing import Any


def _clean(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "").strip().lower())


def _norm_key_text(value: Any) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(value or "").lower()).strip()


def evidence_dedup_key(row: dict[str, Any]) -> tuple[str, ...]:
    """Return a stable key for repeated source records."""
    source = row.get("source_name") or row.get("source")
    reference = row.get("url") or row.get("raw_reference") or row.get("official_source_id")
    award_id = row.get("award_id") or row.get("raw_reference") or row.get("query") or row.get("title")
    note = row.get("note") or row.get("notes")
    return (
        _clean(row.get("candidate_id")),
        _clean(source),
        _clean(reference),
        _clean(award_id),
        _clean(row.get("subject_uei")),
        _clean(row.get("relationship_label")),
        _clean(row.get("corroboration_scope")),
        _norm_key_text(note),
    )


def deduplicate_records(evidence_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Deduplicate evidence while preserving first-seen order."""
    seen: set[tuple[str, ...]] = set()
    deduped: list[dict[str, Any]] = []
    for row in evidence_rows:
        key = evidence_dedup_key(row)
        if key in seen:
            continue
        seen.add(key)
        deduped.append(row)
    return deduped


def build_index(evidence_rows: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Group evidence rows by candidate_id."""
    index: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in deduplicate_records(evidence_rows):
        cid = str(row.get("candidate_id", "")).strip()
        if cid:
            index[cid].append(row)
    return dict(index)


def external_checked(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return records that came from an actual external API call (not search-URL-only)."""
    return [
        r for r in records
        if str(r.get("evidence_origin", "")).strip() == "external_checked_source"
    ]


def matched_external(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return external records where matched is truthy."""
    return [
        r for r in external_checked(records)
        if str(r.get("matched", "")).strip().lower() in ("true", "1", "yes")
    ]


def top_evidence_snippets(records: list[dict[str, Any]], limit: int = 5) -> list[str]:
    """
    Build human-readable snippet strings for the top matched external evidence.
    Falls back to any external checked evidence if nothing is matched.
    """
    candidates = matched_external(records) or external_checked(records)
    snippets: list[str] = []
    for r in candidates[:limit]:
        source = r.get("source_name") or r.get("source") or ""
        title = r.get("title") or ""
        snippet = r.get("snippet") or r.get("notes") or ""
        url = r.get("url") or ""
        parts = [f"[{source}]" if source else ""]
        if title:
            parts.append(title)
        if snippet:
            parts.append(snippet)
        if url:
            parts.append(f"<{url}>")
        text = " — ".join(p for p in parts if p).strip(" —")
        if text:
            snippets.append(text)
    return snippets


def summarize_for_candidate(
    candidate_id: str,
    index: dict[str, list[dict[str, Any]]],
) -> dict[str, Any]:
    """Return checked/matched counts and top snippets for one candidate."""
    records = index.get(candidate_id, [])
    ext = external_checked(records)
    matched = matched_external(records)
    return {
        "checked_source_count": len(ext),
        "matched_source_count": len(matched),
        "top_evidence_snippets": top_evidence_snippets(records),
        "all_records": records,
    }
