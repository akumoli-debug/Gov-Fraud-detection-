"""IPv4-only + connect/read timeouts for live HTTP calls.

The network we run on has stuck IPv6 handshakes to AWS PrivateLink endpoints
used by SAM.gov / USAspending / SerpAPI; without these guards the pipeline
hangs in SYN_SENT instead of erroring cleanly.

This shim is opt-in via the FLUID_FORCE_IPV4 environment variable so it does
not interfere with test fixtures or unrelated callers. Live-run entrypoints
set that variable themselves before importing the shim.
"""

from __future__ import annotations

import os
import socket

# Best-effort patch for urllib3 (used by `requests` if it is ever pulled in).
try:
    import urllib3.util.connection as _urllib3_conn  # type: ignore
except Exception:  # pragma: no cover - urllib3 not installed
    _urllib3_conn = None


def _ipv4_only_gai_family() -> int:
    return socket.AF_INET


def install(default_timeout: float = 20.0) -> None:
    """Install IPv4-only DNS resolution and a default socket timeout.

    Idempotent. Safe to call multiple times; subsequent calls are no-ops once
    the patches are in place.
    """
    if getattr(install, "_installed", False):
        return

    # Force stdlib socket.getaddrinfo to return only IPv4 results. urllib.request
    # (used throughout src/clients/common.py) goes through this resolver.
    _original_getaddrinfo = socket.getaddrinfo

    def _ipv4_only_getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
        return _original_getaddrinfo(host, port, socket.AF_INET, type, proto, flags)

    socket.getaddrinfo = _ipv4_only_getaddrinfo  # type: ignore[assignment]

    if _urllib3_conn is not None:
        _urllib3_conn.allowed_gai_family = _ipv4_only_gai_family  # type: ignore[assignment]

    # Default socket timeout — affects raw socket/connect calls that omit one.
    socket.setdefaulttimeout(default_timeout)

    install._installed = True  # type: ignore[attr-defined]


# Auto-install if the env var is set. Entrypoints set it before importing.
if os.getenv("FLUID_FORCE_IPV4", "").strip() in {"1", "true", "TRUE", "yes"}:
    install()
