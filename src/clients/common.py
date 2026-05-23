"""Shared helpers for public-source client modules.

These clients are intentionally lightweight. They return structured records for
triage artifacts and avoid raising for missing credentials or transient network
failures.
"""

from __future__ import annotations

import json
import os
import ssl
import time
import http.client
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from typing import Any


DEFAULT_TIMEOUT = 20
DEFAULT_MAX_ATTEMPTS = 3
DEFAULT_BACKOFF_SECONDS = 0.5

TRANSIENT_REQUEST_ERRORS = (
    http.client.RemoteDisconnected,
    urllib.error.URLError,
    TimeoutError,
    ConnectionResetError,
    ssl.SSLError,
    OSError,
)


def verified_ssl_context() -> ssl.SSLContext | None:
    try:
        import certifi

        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return None


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def has_key(name: str) -> bool:
    return bool(os.getenv(name, "").strip())


def build_url(base_url: str, params: dict[str, Any] | None = None) -> str:
    clean_params = {key: value for key, value in (params or {}).items() if value not in (None, "")}
    if not clean_params:
        return base_url
    return f"{base_url}?{urllib.parse.urlencode(clean_params, doseq=True)}"


def retry_delay(attempt: int) -> float:
    return DEFAULT_BACKOFF_SECONDS * (2 ** max(attempt - 1, 0))


def transient_status(exc: BaseException) -> str:
    if isinstance(exc, urllib.error.HTTPError):
        return f"http_error_{exc.code}"
    if isinstance(exc, TimeoutError):
        return "timeout"
    if isinstance(exc, ssl.SSLError):
        return "ssl_error"
    return "network_error"


def error_text(exc: BaseException) -> str:
    if isinstance(exc, urllib.error.HTTPError):
        try:
            body = exc.read().decode("utf-8", errors="replace") if exc.fp else ""
        except Exception:
            body = ""
        return body or str(exc)
    return str(exc)


def get_json(url: str, headers: dict[str, str] | None = None, timeout: int = DEFAULT_TIMEOUT) -> tuple[str, Any | None, str]:
    request = urllib.request.Request(url, headers=headers or {"User-Agent": "subaward-network-triage/1.0"})
    for attempt in range(1, DEFAULT_MAX_ATTEMPTS + 1):
        try:
            with urllib.request.urlopen(request, timeout=timeout, context=verified_ssl_context()) as response:
                body = response.read().decode("utf-8", errors="replace")
                return "checked", json.loads(body), ""
        except json.JSONDecodeError as exc:
            return "parse_error", None, str(exc)
        except urllib.error.HTTPError as exc:
            if attempt >= DEFAULT_MAX_ATTEMPTS:
                return transient_status(exc), None, error_text(exc)
        except TRANSIENT_REQUEST_ERRORS as exc:
            if attempt >= DEFAULT_MAX_ATTEMPTS:
                return transient_status(exc), None, error_text(exc)
        if attempt < DEFAULT_MAX_ATTEMPTS:
            time.sleep(retry_delay(attempt))
    return "network_error", None, "Request failed after retries."


def post_json(url: str, payload: dict[str, Any], headers: dict[str, str] | None = None, timeout: int = DEFAULT_TIMEOUT) -> tuple[str, Any | None, str]:
    request_headers = {"User-Agent": "subaward-network-triage/1.0", "Content-Type": "application/json"}
    request_headers.update(headers or {})
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers=request_headers,
        method="POST",
    )
    for attempt in range(1, DEFAULT_MAX_ATTEMPTS + 1):
        try:
            with urllib.request.urlopen(request, timeout=timeout, context=verified_ssl_context()) as response:
                body = response.read().decode("utf-8", errors="replace")
                return "checked", json.loads(body), ""
        except json.JSONDecodeError as exc:
            return "parse_error", None, str(exc)
        except urllib.error.HTTPError as exc:
            if attempt >= DEFAULT_MAX_ATTEMPTS:
                return transient_status(exc), None, error_text(exc)
        except TRANSIENT_REQUEST_ERRORS as exc:
            if attempt >= DEFAULT_MAX_ATTEMPTS:
                return transient_status(exc), None, error_text(exc)
        if attempt < DEFAULT_MAX_ATTEMPTS:
            time.sleep(retry_delay(attempt))
    return "network_error", None, "Request failed after retries."


def get_text(url: str, headers: dict[str, str] | None = None, timeout: int = DEFAULT_TIMEOUT) -> tuple[str, str | None, str]:
    request = urllib.request.Request(url, headers=headers or {"User-Agent": "subaward-network-triage/1.0"})
    for attempt in range(1, DEFAULT_MAX_ATTEMPTS + 1):
        try:
            with urllib.request.urlopen(request, timeout=timeout, context=verified_ssl_context()) as response:
                return "checked", response.read().decode("utf-8", errors="replace"), ""
        except urllib.error.HTTPError as exc:
            if attempt >= DEFAULT_MAX_ATTEMPTS:
                return transient_status(exc), None, error_text(exc)
        except TRANSIENT_REQUEST_ERRORS as exc:
            if attempt >= DEFAULT_MAX_ATTEMPTS:
                return transient_status(exc), None, error_text(exc)
        if attempt < DEFAULT_MAX_ATTEMPTS:
            time.sleep(retry_delay(attempt))
    return "network_error", None, "Request failed after retries."


def missing_key_record(source_name: str, query: str, key_name: str, url: str = "") -> dict[str, Any]:
    return {
        "source_name": source_name,
        "query": query,
        "url": url,
        "status": "not_checked_missing_api_key",
        "matched": False,
        "confidence": "none",
        "evidence_type": "missing_api_key",
        "title": "",
        "snippet": "",
        "retrieved_at": utc_now(),
        "raw_reference": key_name,
        "notes": f"{key_name} is not configured.",
    }


def offline_record(source_name: str, query: str, url: str, evidence_type: str) -> dict[str, Any]:
    return {
        "source_name": source_name,
        "query": query,
        "url": url,
        "status": "offline_search_url_generated",
        "matched": False,
        "confidence": "none",
        "evidence_type": evidence_type,
        "title": "",
        "snippet": "",
        "retrieved_at": utc_now(),
        "raw_reference": "",
        "notes": "Offline mode generated a search URL only; requires source validation.",
    }


def comet_mode_record(
    source_name: str,
    query: str,
    *,
    evidence_type: str = "skipped_manual_comet_mode",
    note: str = "",
) -> dict[str, Any]:
    """Record returned when an optional web-search provider is not configured.

    These records are NOT negative evidence. They mean the source was not
    checked because no API key is present and the workflow is operating in
    Comet-assisted manual-evidence mode. Downstream scorers should treat them
    as `not_checked`.
    """
    return {
        "source_name": source_name,
        "query": query,
        "url": "",
        "status": "skipped_no_key",
        "source_status": "skipped_no_key",
        "provider_status": "disabled_manual_comet_mode",
        "matched": False,
        "confidence": "none",
        "evidence_type": evidence_type,
        "title": "",
        "snippet": "",
        "retrieved_at": utc_now(),
        "raw_reference": "",
        "notes": note or (
            "Optional web-search API not configured; Comet-assisted manual "
            "evidence supersedes this source. Not treated as negative evidence."
        ),
    }
