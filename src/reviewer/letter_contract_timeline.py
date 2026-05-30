"""Letter-contract, ratification, and modification timeline checks."""

from __future__ import annotations

import csv
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from src.reviewer.latent_signal_extractors import clean_text, parse_amount


LETTER_TIMELINE_FIELDS = [
    "candidate_id",
    "PIID",
    "entity",
    "award_date",
    "letter_contract_flag",
    "definitization_deadline",
    "modification_after_deadline_flag",
    "ceiling_growth_ratio",
    "ratification_flag",
    "overlapping_performance_period_flag",
    "within_scope_modification_plus_ratification_overlap_flag",
    "timeline_issue_flag",
    "notes",
]


def _date(value: Any) -> datetime | None:
    text = clean_text(value)
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def build_letter_contract_timeline(candidates: list[dict[str, Any]], docs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for row in candidates:
        text = " ".join(clean_text(row.get(key)) for key in row)
        matching_doc_text = " ".join(clean_text(doc.get("_text")) for doc in docs if clean_text(row.get("piid")) and clean_text(row.get("piid")) in clean_text(doc.get("_text")))
        haystack = f"{text} {matching_doc_text}".lower()
        letter = any(term in haystack for term in ("letter contract", "undefinitized", "undefinitized contract action"))
        ratification = "ratification" in haystack
        within_scope = "within scope" in haystack or "within-scope" in haystack
        overlap = "overlap" in haystack or "overlapping performance" in haystack
        award_dt = _date(row.get("award_date"))
        deadline = award_dt + timedelta(days=180) if letter and award_dt else None
        mod_after = False
        for doc in docs:
            if clean_text(row.get("piid")) and clean_text(row.get("piid")) not in clean_text(doc.get("_text")):
                continue
            if "modification" not in clean_text(doc.get("_text")).lower() and doc.get("document_type") != "amendment":
                continue
            posted = _date(doc.get("posted_date") or doc.get("signed_date"))
            if deadline and posted and posted > deadline:
                mod_after = True
        current = parse_amount(row.get("amount_at_issue"))
        base = parse_amount(row.get("base_and_all_options_value") or row.get("base_exercised_options_val") or row.get("same_award_prime_total"))
        growth = f"{current / base:.2f}" if current and base else ""
        issue = letter and (mod_after or ratification or (within_scope and overlap))
        if issue or letter or ratification:
            out.append(
                {
                    "candidate_id": row.get("candidate_id", ""),
                    "PIID": row.get("piid", ""),
                    "entity": row.get("entity", ""),
                    "award_date": row.get("award_date", ""),
                    "letter_contract_flag": "yes" if letter else "no",
                    "definitization_deadline": deadline.strftime("%Y-%m-%d") if deadline else "",
                    "modification_after_deadline_flag": "yes" if mod_after else "no",
                    "ceiling_growth_ratio": growth,
                    "ratification_flag": "yes" if ratification else "no",
                    "overlapping_performance_period_flag": "yes" if overlap else "no",
                    "within_scope_modification_plus_ratification_overlap_flag": "yes" if within_scope and ratification and overlap else "no",
                    "timeline_issue_flag": "yes" if issue else "no",
                    "notes": "Public timeline flag requires agency-file confirmation of definitization, scope, ratification, and performance dates." if issue else "Timeline terms found; no public contradiction established.",
                }
            )
    out.sort(key=lambda row: (row["timeline_issue_flag"] != "yes", row["entity"], row["PIID"]))
    return out


def write_timeline(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=LETTER_TIMELINE_FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
