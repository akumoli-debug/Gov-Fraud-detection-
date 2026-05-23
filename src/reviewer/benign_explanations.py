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
    r"\bsame uei\b",
    r"\bjoint venture\b",
    r"\bjv\b",
    r"\bmentor[- ]protege\b",
    r"\bidv\b",
    r"\bdelivery order\b",
    r"\breporting lag\b",
    r"\bmodification timing\b",
    r"\baffiliate\b",
    r"\bsystems integrator\b",
    r"\bdisaster response\b",
    r"\blimited public web presence\b",
]
_COMPILED = [re.compile(p, re.IGNORECASE) for p in _SUBSTANTIVE_PATTERNS]

_BENIGN_REASON_PATTERNS: list[tuple[str, str, str]] = [
    ("same UEI", r"\bsame uei\b", "strong"),
    ("same normalized legal name", r"\bsame (normalized )?(legal )?name\b|near-identical.*name", "strong"),
    ("shared registered-agent or business address", r"\b(shared|common) (registered[- ]agent |business )?address\b", "moderate"),
    ("normal JV or mentor-protege structure", r"\b(joint venture|mentor[- ]protege|jv)\b", "moderate"),
    ("known IDV / delivery-order value mismatch", r"\b(idv|delivery order).*(mismatch|value)\b", "moderate"),
    ("reporting lag", r"\breporting lag\b", "weak"),
    ("incomplete loaded prime transactions", r"\bincomplete loaded prime transactions?\b", "weak"),
    ("award modification timing", r"\baward modification timing\b|\bmodification timing\b", "weak"),
    ("parent/subsidiary or affiliate relationship", r"\b(parent|subsidiary|affiliate)\b", "moderate"),
    ("normal systems-integrator subcontracting", r"\bsystems integrator\b", "weak"),
    ("disaster-response urgent procurement context", r"\bdisaster[- ]response\b|\burgent procurement\b", "weak"),
    ("small private vendor with limited public web presence", r"\blimited public web presence\b|\bsmall private vendor\b", "weak"),
]
_STRENGTH_ORDER = {"none": 0, "weak": 1, "moderate": 2, "strong": 3}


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


def evaluate_benign_explanations(
    row: dict[str, Any],
    extra_text: str = "",
    forced_reasons: list[tuple[str, str]] | None = None,
) -> dict[str, Any]:
    """
    Evaluate possible innocent explanations as an explicit scoring step.

    Returns:
      - benign_explanation_supported: bool
      - benign_explanation_strength: none / weak / moderate / strong
      - benign_explanation_reasons: list[str]
    """
    parsed = parse_explanations(row)
    combined = " ".join(
        str(v or "")
        for v in (
            parsed.get("explanation_text"),
            parsed.get("unresolved_text"),
            row.get("flag_groups_hit"),
            row.get("flags_fired"),
            row.get("why_flagged_plain_english"),
            extra_text,
        )
    )
    reasons: list[str] = []
    strength = "none"

    for label, pattern, pattern_strength in _BENIGN_REASON_PATTERNS:
        if re.search(pattern, combined, re.IGNORECASE):
            reasons.append(label)
            if _STRENGTH_ORDER[pattern_strength] > _STRENGTH_ORDER[strength]:
                strength = pattern_strength

    for label, forced_strength in forced_reasons or []:
        if label not in reasons:
            reasons.append(label)
        if _STRENGTH_ORDER.get(forced_strength, 0) > _STRENGTH_ORDER[strength]:
            strength = forced_strength

    if parsed["is_substantive"] and strength == "none":
        strength = "weak"
        if parsed["explanation_text"]:
            reasons.append(parsed["explanation_text"])

    supported = strength in {"moderate", "strong"} or str(row.get("benign_explanation_supported", "")).strip().lower() in ("true", "1", "yes")
    return {
        "benign_explanation_supported": supported,
        "benign_explanation_strength": strength,
        "benign_explanation_reasons": reasons,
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
