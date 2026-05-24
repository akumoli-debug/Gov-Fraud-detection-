"""Source-note files for public-document autocollection."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from src.reviewer.latent_signal_extractors import clean_text


def write_source_note(path: Path, candidate: dict[str, Any], details: dict[str, Any]) -> None:
    lines = [
        f"Candidate: {clean_text(candidate.get('entity') or candidate.get('recipient_or_prime'))}",
        f"PIID: {clean_text(candidate.get('PIID') or candidate.get('piid'))}",
        f"Rank: {clean_text(candidate.get('acquisition_priority_rank') or candidate.get('rank'))}",
        "",
        "Public-source procurement-integrity triage only. This file records collection activity; it does not make findings or promote the candidate.",
        "",
        "Queries attempted:",
    ]
    queries = details.get("queries_attempted") or []
    lines.extend(f"- {query}" for query in queries)
    if not queries:
        lines.append("- none")
    for title, key in (
        ("API endpoints used", "api_endpoints"),
        ("Results found", "results_found"),
        ("Notices saved", "notices_saved"),
        ("Attachments saved", "attachments_saved"),
        ("Award records saved", "award_records_saved"),
        ("Entity records saved", "entity_records_saved"),
        ("Exclusion searches", "exclusion_searches"),
        ("Failures/manual fallback needed", "failures"),
    ):
        lines.extend(["", f"{title}:"])
        values = details.get(key) or []
        lines.extend(f"- {clean_text(value)}" for value in values)
        if not values:
            lines.append("- none")
    lines.extend(
        [
            "",
            f"Exact PIID match found: {clean_text(details.get('exact_piid_match_found')) or 'no'}",
            f"Only related IDV/award-family context found: {clean_text(details.get('only_related_context_found')) or 'no'}",
            "",
            "Evidence scope note:",
            "- Direct evidence is tied to the candidate PIID or exact solicitation/notice identifier.",
            "- Related context is award-family, IDV, entity, or keyword context and should not be treated as direct contradiction evidence without corroboration.",
        ]
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
