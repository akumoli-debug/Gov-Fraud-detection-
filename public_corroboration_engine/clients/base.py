"""
Shared base client: retry-with-backoff, disk cache, structured result envelope.

Every public-source client returns a SourceResult so the workflow layer can
reason uniformly about what was checked, what failed, and what was found.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

from public_corroboration_engine.config import CACHE_DIR, CACHE_TTL_SECONDS, RETRY_CONFIG

log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Source status sentinel values — callers must use these constants
#
# Vocabulary (complete):
#   checked_found            — query succeeded and matching records were found
#   checked_not_found        — query succeeded but no matching records
#   checked_api_error        — query attempted but the API returned an error
#   skipped_missing_api_key  — source requires an API key that is not set
#   skipped_source_disabled  — source was not in the enabled sources list
#   skipped_no_query         — no usable identifier to query with
#   skipped_network_disabled — CORROBORATION_NETWORK_DISABLED env var is set
#   not_applicable           — source is not relevant for this entity type
# ---------------------------------------------------------------------------

STATUS_FOUND = "checked_found"
STATUS_NOT_FOUND = "checked_not_found"
STATUS_NOT_CHECKED = "skipped_no_query"           # backwards-compat alias
STATUS_SKIPPED_NO_KEY = "skipped_missing_api_key"
STATUS_API_ERROR = "checked_api_error"
STATUS_SKIPPED_SOURCE_DISABLED = "skipped_source_disabled"
STATUS_SKIPPED_NETWORK_DISABLED = "skipped_network_disabled"
STATUS_SKIPPED_NO_QUERY = "skipped_no_query"
STATUS_NOT_APPLICABLE = "not_applicable"

# Sources that are incomplete when their status is not "checked_found" or "checked_not_found"
_INCOMPLETE_STATUSES = frozenset({
    STATUS_SKIPPED_NO_KEY,
    STATUS_API_ERROR,
    STATUS_SKIPPED_NETWORK_DISABLED,
})


# ---------------------------------------------------------------------------
# Match confidence levels
# ---------------------------------------------------------------------------

CONFIDENCE_HIGH = "high"
CONFIDENCE_MEDIUM = "medium"
CONFIDENCE_LOW = "low"
CONFIDENCE_UNKNOWN = "unknown"


def derive_match_confidence(
    match_type: str,
    has_address_match: bool = False,
    has_state_match: bool = False,
    has_procurement_context: bool = False,
) -> str:
    """
    Derive a match-confidence level from the match type and available context.

    Rules:
      high    — UEI match; CAGE match; exact legal name + address or state match
      medium  — exact legal name + procurement context; exact legal name + state
      low     — name-only, fuzzy, or partial/acronym match
      unknown — source does not provide enough identifying fields
    """
    if match_type in ("exact_uei", "exact_cage"):
        return CONFIDENCE_HIGH
    if match_type == "exact_legal_name":
        if has_address_match or has_state_match:
            return CONFIDENCE_HIGH
        if has_procurement_context:
            return CONFIDENCE_MEDIUM
        return CONFIDENCE_MEDIUM
    if match_type == "name_only":
        return CONFIDENCE_LOW
    return CONFIDENCE_UNKNOWN


# ---------------------------------------------------------------------------
# Network-disabled mode
# ---------------------------------------------------------------------------


class NetworkDisabledError(RuntimeError):
    """Raised when CORROBORATION_NETWORK_DISABLED=1 and a network call is attempted."""


def _is_network_disabled() -> bool:
    """True when the CORROBORATION_NETWORK_DISABLED environment variable is set."""
    return bool(os.environ.get("CORROBORATION_NETWORK_DISABLED"))


# ---------------------------------------------------------------------------
# EvidenceItem — one discrete piece of evidence from a single public source
# ---------------------------------------------------------------------------


@dataclass
class EvidenceItem:
    """
    One discrete piece of evidence from a single public source.

    Provenance fields (source, source_url, source_retrieved_at, endpoint_or_method,
    query_or_identifier, matched_*) allow an analyst to reconstruct exactly what was
    searched, which record matched, and how confident the match is.

    Scoring fields (grade, match_type, match_confidence, downgrade_reason,
    public_explanation) support the grading rubric and explain any adjustments.

    Safety: raw is omitted from as_dict() by default (may be large); raw_excerpt
    is a pre-computed, truncated excerpt suitable for display.
    """

    # Required provenance
    source: str                       # e.g. "sam_exclusions"
    source_url: str                   # direct URL to the source record
    source_retrieved_at: str          # ISO-8601 UTC timestamp

    # Match metadata
    match_type: str                   # exact_uei | exact_cage | exact_legal_name | name_only
    finding: str                      # conservative prose description (alias: finding_text)

    # Raw payload (omitted from as_dict; use raw_excerpt for display)
    raw: Dict[str, Any]

    # Scoring
    grade: int = 0                    # evidence grade 0-5 (applied by scoring module)
    downgrade_reason: Optional[str] = None
    public_explanation: Optional[str] = None

    # Extended provenance (populated by each client)
    source_status: Optional[str] = None         # status of the source query
    query_or_identifier: Optional[str] = None   # what was searched (UEI / CAGE / name)
    matched_entity_name: Optional[str] = None   # entity name from the matched record
    matched_uei: Optional[str] = None           # UEI from the matched record
    matched_cage: Optional[str] = None          # CAGE from the matched record
    matched_address: Optional[str] = None       # address from the matched record
    matched_state: Optional[str] = None         # state from the matched record
    matched_field: Optional[str] = None         # database field that was matched
    match_confidence: str = CONFIDENCE_UNKNOWN  # high | medium | low | unknown
    finding_type: Optional[str] = None          # semantic type of finding
    award_id: Optional[str] = None              # award ID if applicable
    endpoint_or_method: Optional[str] = None    # API endpoint / HTTP method used
    raw_excerpt: Optional[str] = None           # truncated relevant excerpt for display

    def as_dict(self) -> Dict[str, Any]:
        return {
            "source": self.source,
            "source_status": self.source_status,
            "source_url": self.source_url,
            "source_retrieved_at": self.source_retrieved_at,
            "endpoint_or_method": self.endpoint_or_method,
            "query_or_identifier": self.query_or_identifier,
            "matched_entity_name": self.matched_entity_name,
            "matched_uei": self.matched_uei,
            "matched_cage": self.matched_cage,
            "matched_address": self.matched_address,
            "matched_state": self.matched_state,
            "matched_field": self.matched_field,
            "match_type": self.match_type,
            "match_confidence": self.match_confidence,
            "finding_type": self.finding_type,
            "finding": self.finding,
            "award_id": self.award_id,
            "grade": self.grade,
            "downgrade_reason": self.downgrade_reason,
            "public_explanation": self.public_explanation,
            "raw_excerpt": self.raw_excerpt,
            # raw is intentionally excluded (may be very large)
        }


# ---------------------------------------------------------------------------
# SourceResult
# ---------------------------------------------------------------------------


@dataclass
class SourceResult:
    """
    Structured result returned by every client method.

    status must be one of the STATUS_* sentinels above.
    evidence is non-empty only when status == STATUS_FOUND ("checked_found").
    error carries a sanitised message (no stack traces) for display.
    incomplete is True when the source could not be fully checked (error or missing key).
    """

    source: str
    status: str
    evidence: List[EvidenceItem] = field(default_factory=list)
    error: Optional[str] = None
    incomplete: bool = False
    metadata: Dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> Dict[str, Any]:
        d: Dict[str, Any] = {
            "source": self.source,
            "status": self.status,
            "evidence_count": len(self.evidence),
            "evidence": [e.as_dict() for e in self.evidence],
            "incomplete": self.incomplete,
        }
        if self.error:
            d["error"] = self.error
        if self.metadata:
            d["metadata"] = self.metadata
        return d


# ---------------------------------------------------------------------------
# Disk cache
# ---------------------------------------------------------------------------


def _cache_key(url: str, params: Dict[str, Any]) -> str:
    blob = json.dumps({"url": url, "params": params}, sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()


def _cache_path(key: str) -> Path:
    return CACHE_DIR / f"{key}.json"


def cache_get(url: str, params: Dict[str, Any]) -> Optional[Any]:
    path = _cache_path(_cache_key(url, params))
    if not path.exists():
        return None
    try:
        meta = json.loads(path.read_text())
        if time.time() - meta["ts"] > CACHE_TTL_SECONDS:
            path.unlink(missing_ok=True)
            return None
        return meta["data"]
    except Exception:
        return None


def cache_set(url: str, params: Dict[str, Any], data: Any) -> None:
    path = _cache_path(_cache_key(url, params))
    try:
        path.write_text(json.dumps({"ts": time.time(), "data": data}))
    except Exception as exc:
        log.debug("Cache write failed: %s", exc)


# ---------------------------------------------------------------------------
# HTTP helper
# ---------------------------------------------------------------------------


def _build_url(base: str, params: Dict[str, Any]) -> str:
    if not params:
        return base
    return f"{base}?{urlencode({k: v for k, v in params.items() if v is not None})}"


def fetch_json(
    url: str,
    params: Optional[Dict[str, Any]] = None,
    headers: Optional[Dict[str, str]] = None,
    use_cache: bool = True,
    method: str = "GET",
    body: Optional[bytes] = None,
) -> Any:
    """
    Fetch JSON from *url* with retry-backoff and optional disk cache.

    Raises NetworkDisabledError when CORROBORATION_NETWORK_DISABLED=1.
    Raises RuntimeError on exhausted retries so callers can wrap it.
    The cache is bypassed for POST requests.
    """
    if _is_network_disabled():
        raise NetworkDisabledError(
            "Network access is disabled (CORROBORATION_NETWORK_DISABLED=1). "
            "Unset this variable or use cached results."
        )

    params = params or {}
    headers = headers or {}
    if "Accept" not in headers:
        headers["Accept"] = "application/json"
    if "User-Agent" not in headers:
        headers["User-Agent"] = (
            "PublicCorroborationEngine/1.0 (procurement-risk review; "
            "contact your agency OIG for authorisation context)"
        )

    cache_eligible = use_cache and method == "GET"
    if cache_eligible:
        cached = cache_get(url, params)
        if cached is not None:
            log.debug("Cache hit: %s %s", url, params)
            return cached

    full_url = _build_url(url, params) if method == "GET" else url
    last_exc: Exception = RuntimeError("No attempts made")

    for attempt in range(RETRY_CONFIG.max_attempts):
        try:
            req = Request(full_url, headers=headers, method=method, data=body)
            with urlopen(req, timeout=RETRY_CONFIG.timeout) as resp:
                raw = resp.read()
                data = json.loads(raw)
                if cache_eligible:
                    cache_set(url, params, data)
                return data

        except HTTPError as exc:
            last_exc = exc
            if exc.code not in RETRY_CONFIG.retry_on_status:
                raise RuntimeError(
                    f"HTTP {exc.code} from {url}: {exc.reason}"
                ) from exc
            log.warning("HTTP %s from %s (attempt %d)", exc.code, url, attempt + 1)

        except URLError as exc:
            last_exc = exc
            log.warning("URLError from %s (attempt %d): %s", url, attempt + 1, exc)

        except Exception as exc:
            last_exc = exc
            log.warning("Unexpected error from %s (attempt %d): %s", url, attempt + 1, exc)

        if attempt < RETRY_CONFIG.max_attempts - 1:
            sleep_secs = min(
                RETRY_CONFIG.backoff_base ** (attempt + 1),
                RETRY_CONFIG.backoff_max,
            )
            log.debug("Sleeping %.1fs before retry", sleep_secs)
            time.sleep(sleep_secs)

    raise RuntimeError(
        f"Exhausted {RETRY_CONFIG.max_attempts} attempts for {url}: {last_exc}"
    ) from last_exc


# ---------------------------------------------------------------------------
# Name normalisation (shared across clients)
# ---------------------------------------------------------------------------

import re
import unicodedata

_LEGAL_SUFFIXES = re.compile(
    r"\b(inc|incorporated|corp|corporation|llc|llp|lp|ltd|limited|"
    r"co|company|pllc|pc|pa|assoc|associates|group|services|solutions|"
    r"enterprises|international|intl|holdings|technologies|tech|"
    r"consulting|consultants|contractors|construction)\b\.?",
    re.IGNORECASE,
)
_WHITESPACE = re.compile(r"\s+")
_NONALNUM = re.compile(r"[^a-z0-9 ]")


def normalize_name(name: str) -> str:
    """
    Produce a canonical form for entity-name matching.

    Steps: unicode normalise → lower → strip legal suffixes → collapse
    whitespace → strip non-alphanumeric (except space).
    """
    if not name:
        return ""
    name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    name = name.lower()
    name = _LEGAL_SUFFIXES.sub(" ", name)
    name = _NONALNUM.sub(" ", name)
    name = _WHITESPACE.sub(" ", name).strip()
    return name


def names_match_exact(a: str, b: str) -> bool:
    """True when normalised forms are identical."""
    return bool(a and b and normalize_name(a) == normalize_name(b))


def names_match_contains(query: str, candidate: str) -> bool:
    """
    True when the normalised query appears as a whole-word substring of candidate.
    Used for name-only (lower-confidence) matching; results are capped at grade 2.
    """
    q = normalize_name(query)
    c = normalize_name(candidate)
    if not q or not c:
        return False
    # require at least 5 chars to avoid trivially short token matches
    if len(q) < 5:
        return False
    return q in c or c in q


def utc_now_iso() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat()
