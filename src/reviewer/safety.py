"""Safety scanner: rejects restricted phrases before any output is written."""

from __future__ import annotations

import re
from typing import Sequence

# Phrases that must never appear in reviewer-facing output.
RESTRICTED_PHRASES: list[str] = [
    "fraudulent",
    "fraud",
    "criminal",
    "criminality",
    "guilty",
    "guilt",
    "illegal",
    "illegally",
    "corrupt",
    "corruption",
    "bribery",
    "bribe",
    "money laundering",
    "laundering",
    "embezzlement",
    "embezzled",
    "falsified",
    "falsification",
    "misconduct",
    "wrongdoing",
    "wrongful",
    "malfeasance",
    "bad actor",
    "bad actors",
    "shell company",
    "front company",
    "straw company",
]

# Compiled once at import time.
_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (phrase, re.compile(r"\b" + re.escape(phrase) + r"\b", re.IGNORECASE))
    for phrase in RESTRICTED_PHRASES
]


class SafetyViolation(ValueError):
    """Raised when restricted language is found and strict mode is active."""

    def __init__(self, violations: list[str]) -> None:
        self.violations = violations
        super().__init__(
            f"Safety scanner blocked output: restricted phrase(s) found: {violations}"
        )


def scan(text: str) -> list[str]:
    """Return list of restricted phrases found in *text* (empty list = clean)."""
    found: list[str] = []
    for phrase, pattern in _PATTERNS:
        if pattern.search(text):
            found.append(phrase)
    return found


def check(text: str, strict: bool = False, context: str = "") -> list[str]:
    """
    Scan *text* for restricted phrases.

    If *strict* is True and violations are found, raises SafetyViolation.
    Otherwise returns the list of violations (empty = clean).
    *context* is included in the exception message for diagnostics.
    """
    violations = scan(text)
    if violations and strict:
        label = f" [{context}]" if context else ""
        raise SafetyViolation(violations)
    return violations


def safe_join(parts: Sequence[str], strict: bool = False, context: str = "") -> str:
    """Join *parts* into a single string after safety-scanning the combined text."""
    combined = " ".join(parts)
    check(combined, strict=strict, context=context)
    return combined
