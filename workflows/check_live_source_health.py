#!/usr/bin/env python3
"""Check live provider health for the fluid procurement-integrity pipeline."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Callable

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# Install IPv4-only DNS + default socket timeout before any HTTP-capable
# modules are imported. The shim is gated on FLUID_FORCE_IPV4 so tests are
# unaffected.
os.environ.setdefault("FLUID_FORCE_IPV4", "1")
from src.clients import net_safety  # noqa: E402, F401 - IPv4-only + timeouts
net_safety.install()

from src.reviewer.live_source_search import (  # noqa: E402
    GOOGLE_CSE_VENDOR_RESTRICTION_TEXT,
    _google_cse_search,
    _serpapi_search,
    _short_sam_lookup,
    load_dotenv,
    provider_configuration,
)
from src.reviewer.source_registry import (  # noqa: E402
    GOOGLE_CSE_VENDOR_RESTRICTION_ERROR_CATEGORY,
    GOOGLE_CSE_VENDOR_RESTRICTION_STATUS,
    GOOGLE_CSE_VENDOR_RESTRICTION_SUMMARY,
)


def provider_status_from_records(provider: str, records: list[dict[str, Any]]) -> dict[str, Any]:
    statuses = {str(record.get("status", "")) for record in records}
    blob = " ".join(
        f"{record.get('status', '')} {record.get('notes', '')} {record.get('snippet', '')}"
        for record in records
    ).lower()
    if "checked" in statuses or "no_data" in statuses:
        return {"provider": provider, "success": True, "provider_status": "available", "error_category": "", "http_status": 200}
    if provider == "google_cse" and "http_error_403" in blob and GOOGLE_CSE_VENDOR_RESTRICTION_TEXT.lower() in blob:
        return {
            "provider": provider,
            "success": False,
            "provider_status": GOOGLE_CSE_VENDOR_RESTRICTION_STATUS,
            "error_category": GOOGLE_CSE_VENDOR_RESTRICTION_ERROR_CATEGORY,
            "http_status": 403,
            "required_for_strict_mode": False,
        }
    return {
        "provider": provider,
        "success": False,
        "provider_status": "unavailable",
        "error_category": "request_failed",
        "http_status": "",
    }


def run_healthcheck(
    *,
    google_search: Callable[[str], list[dict[str, Any]]] | None = None,
    serpapi_search: Callable[[str], list[dict[str, Any]]] | None = None,
    sam_lookup: Callable[[str, str], list[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    config = provider_configuration()
    query = '"fluid procurement integrity health check"'
    results: dict[str, Any] = {"configured": config, "providers": {}, "warnings": []}

    if config["GOOGLE_CSE_API_KEY"] and config["GOOGLE_CSE_ID"]:
        google_records = (google_search or _google_cse_search)(query)
        results["providers"]["google_cse"] = provider_status_from_records("google_cse", google_records)
    else:
        results["providers"]["google_cse"] = {
            "provider": "google_cse",
            "success": False,
            "provider_status": "not_configured",
            "error_category": "missing_credentials",
            "required_for_strict_mode": False,
        }

    if config["SERPAPI_API_KEY"]:
        serpapi_records = (serpapi_search or _serpapi_search)(query)
        results["providers"]["serpapi"] = provider_status_from_records("serpapi", serpapi_records)
    else:
        results["providers"]["serpapi"] = {
            "provider": "serpapi",
            "success": False,
            "provider_status": "not_configured",
            "error_category": "missing_credentials",
            "required_for_strict_mode": True,
        }

    if config["SAM_API_KEY"]:
        lookup = sam_lookup or (lambda entity_name, uei: _short_sam_lookup(entity_name, uei, live=True))
        sam_records = lookup("HEALTH CHECK ENTITY", "")
        results["providers"]["sam_api"] = provider_status_from_records("sam_api", sam_records)
    else:
        results["providers"]["sam_api"] = {
            "provider": "sam_api",
            "success": False,
            "provider_status": "not_configured",
            "error_category": "missing_credentials",
            "required_for_strict_mode": True,
        }

    google = results["providers"]["google_cse"]
    serpapi = results["providers"]["serpapi"]
    sam = results["providers"]["sam_api"]
    if (
        google.get("provider_status") == GOOGLE_CSE_VENDOR_RESTRICTION_STATUS
        and serpapi.get("success")
    ):
        results["warnings"].append(GOOGLE_CSE_VENDOR_RESTRICTION_SUMMARY)
    results["strict_source_health_complete"] = bool(serpapi.get("success") and sam.get("success"))
    return results


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Check live source provider health.")
    parser.add_argument("--json", action="store_true", help="Emit JSON health result.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    load_dotenv(PROJECT_ROOT / ".env")
    args = parse_args(argv)
    result = run_healthcheck()
    if args.json:
        print(json.dumps(result, indent=2, default=str))
    else:
        for provider, status in result["providers"].items():
            print(
                f"{provider}: success={status.get('success')} "
                f"provider_status={status.get('provider_status')} "
                f"error_category={status.get('error_category')}"
            )
        for warning in result["warnings"]:
            print(f"WARNING: {warning}")
        print(f"strict_source_health_complete={result['strict_source_health_complete']}")
    return 0 if result["strict_source_health_complete"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

