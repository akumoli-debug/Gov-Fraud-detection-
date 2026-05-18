"""Parse and evaluate benign/innocent explanations from enriched CSV fields."""

from __future__ import annotations

import re
from typing import Any


_EMPTY_VALUES = {"", "nan", "none", "n/a", "no", "false", "0"}

# Phrases that suggest a benign explanation is substantive (not just "none noted").
_SUBSTANTIVE_PATTERNS = [
    r"\bname change\b",
    r"\brebranding\b",
    r"\bacquisition\b",
    r"\bmerger\b",
    r"\bparent company\b",
    r"\bsubsidiary\b",
    r"\bdba\b",
    r"\bregional office\b",
    r"\bstate agency\b",
    r"\bfederal agency\b",
    r"\buniversity\b",
    r"\bcollege\b",
    r"\bcommon address\b",
    r"\bshared address\b",
    r"\bcoincidental\b",
    r"\bcommon business practice\b",
    r"\bstandard practice\b",
    r"\badministrative error\b",
    r"\bdata entry\b",
]
_COMPILED = [re.compile(p, re.IGNORECASE) for p in _SUBSTANTIVE_PATTERNS]


def is_empty(text: str) -> bool:
    return text.strip().lower() in _EMPTY_VALUES


def is_substantive(text: str) -> bool:
    """Return True if the explanation text suggests a real benign reason."""
    if is_empty(text):
        return False
    return any(pat.search(text) for pat in _COMPILED)


def parse_explanations(row: dict[str, Any]) -> dict[str, Any]:
    """
    Extract and evaluate benign-explanation fields from an enriched CSV row.

    Returns a dict with:
      - has_benign_explanation: bool
      - is_substantive: bool
      - explanation_text: str
      - unresolved_text: str
    """
    raw_benign = str(row.get("possible_innocent_explanations", "")).strip()
    raw_unresolved = str(row.get("unresolved_questions", "")).strip()
    supported = str(row.get("benign_explanation_supported", "")).strip().lower()
    has_flag = supported in ("true", "1", "yes")

    if is_empty(raw_benign):
        raw_benign = ""
    if is_empty(raw_unresolved):
        raw_unresolved = ""

    substantive = is_substantive(raw_benign) or has_flag

    return {
        "has_benign_explanation": bool(raw_benign) or has_flag,
        "is_substantive": substantive,
        "explanation_text": raw_benign,
        "unresolved_text": raw_unresolved,
    }


def review_status_from_explanations(
    benign_info: dict[str, Any],
    external_corroboration_found: bool,
) -> str:
    """
    Return a conservative review status string.

    - "possible_benign": benign explanation is substantive and no strong external corroboration
    - "unresolved": everything else with some anomaly signal
    - "needs_review": catch-all
    """
    if benign_info["is_substantive"] and not external_corroboration_found:
        return "possible_benign"
    if benign_info["unresolved_text"]:
        return "unresolved"
    return "needs_review"
