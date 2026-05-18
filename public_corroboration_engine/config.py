"""
Central configuration for the public-corroboration engine.

All API keys are read from environment variables so that missing keys fail
gracefully (skipped_missing_api_key) rather than crashing the workflow.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

ROOT_DIR = Path(__file__).resolve().parent.parent
CACHE_DIR = ROOT_DIR / "data" / "cache"
CACHE_DIR.mkdir(parents=True, exist_ok=True)

# ---------------------------------------------------------------------------
# API key env-var names  (absent key → skipped_missing_api_key, not a crash)
# ---------------------------------------------------------------------------

ENV_SAM_API_KEY = "SAM_API_KEY"           # api.sam.gov  (entity + exclusions)
ENV_COURTLISTENER_TOKEN = "COURTLISTENER_TOKEN"  # optional but raises rate limit
ENV_GAO_API_KEY = "GAO_API_KEY"           # future; GAO currently open

# USASpending is fully open — no key required.
# DOJ/OIG search endpoints are public; no key required.
# SBA size standards are static data; no key required.


def get_sam_api_key() -> Optional[str]:
    return os.environ.get(ENV_SAM_API_KEY) or None


def get_courtlistener_token() -> Optional[str]:
    return os.environ.get(ENV_COURTLISTENER_TOKEN) or None


def get_gao_api_key() -> Optional[str]:
    return os.environ.get(ENV_GAO_API_KEY) or None


# ---------------------------------------------------------------------------
# HTTP client defaults
# ---------------------------------------------------------------------------

@dataclass
class RetryConfig:
    max_attempts: int = 3
    backoff_base: float = 1.5      # seconds; sleep = backoff_base ** attempt
    backoff_max: float = 30.0
    timeout: float = 20.0          # per-request timeout in seconds
    retry_on_status: tuple = (429, 500, 502, 503, 504)


RETRY_CONFIG = RetryConfig()

# Disk-cache TTL in seconds (default 24 h — public datasets are mostly stable)
CACHE_TTL_SECONDS: int = int(os.environ.get("CORROBORATION_CACHE_TTL", 86400))


# ---------------------------------------------------------------------------
# Evidence grade thresholds — documented here for transparency
# ---------------------------------------------------------------------------

@dataclass
class GradeConfig:
    """
    Grade scale:
      0  No relevant evidence found across checked sources.
      1  Weak signal — name-only match, sole-source with obvious OEM PSC,
         or anomaly with a public explanation.
      2  Moderate signal — corroborated name-only match across two+ sources,
         or unexplained anomaly without corroboration.
      3  Strong signal — exact legal-name match in a strong litigation /
         enforcement source, or 3+ unexplained unresolved tensions.
      4  Very strong signal — active SAM exclusion during an award period,
         or exact DOJ/OIG enforcement hit with procurement/federal-funds terms.
      5  Multiple independent grade-4 signals.

    Note: Name-only litigation/enforcement matches must not exceed grade 2.
    Missing API keys must NOT reduce the composite grade; they surface as
    incomplete_sources in the report.
    """
    sam_exclusion_active_during_award: int = 4
    doj_oig_exact_name_procurement: int = 4
    courtlistener_fca_exact_party: int = 3
    courtlistener_fca_qui_tam_exact_party: int = 4
    multi_source_unresolved_tensions: int = 3
    name_only_max: int = 2          # hard cap for name-only matches
    sole_source_oem_max: int = 2    # max before other sources corroborate
    explained_anomaly: int = 1      # public explanation reduces to this


GRADE_CONFIG = GradeConfig()


# ---------------------------------------------------------------------------
# Sole-source / OEM signal keywords
# ---------------------------------------------------------------------------

SOLE_SOURCE_EXTENT_COMPETED_CODES = frozenset({
    "A",   # Full and Open Competition
    # The following indicate non-competitive awards:
    "B",   # Not Available for Competition
    "C",   # Not Competed
    "D",   # Full and Open Competition after exclusion of sources
    "E",   # Follow On to Competed Action
    "F",   # Competed under SAP
    "G",   # Not Competed under SAP
})

NOT_COMPETED_CODES = frozenset({"B", "C", "G"})

# PSC prefixes strongly associated with OEM / sole-source incumbent situations
OEM_PSC_PREFIXES = frozenset({
    "19",   # Ships, Small Craft, Pontoons
    "20",   # Ship and Marine Equipment
    "58",   # Communication Equipment
    "59",   # Electrical & Electronic Equipment
    "61",   # Electrical Wire and Power Distribution
    "62",   # Lighting Fixtures
    "66",   # Instruments and Laboratory Equipment
    "68",   # Chemicals and Chemical Products
    "69",   # Training Aids
    "71",   # Furniture
    "72",   # Household & Comm Furnishings
    "73",   # Food Preparation
    "74",   # Office Machines
    "76",   # Books, Maps, Other Publications
    "78",   # Recreational Equipment
    "79",   # Cleaning Equipment
    "80",   # Brushes, Paints, Sealers
    "84",   # Clothing, Individual Equipment
    "85",   # Toiletries
    "87",   # Agricultural Supplies
    "88",   # Live Animals
    "89",   # Subsistence
    "91",   # Fuels, Lubricants, Oils
    "93",   # Nonmetallic Fabricated Materials
    "95",   # Metal Bars, Sheets, Shapes
    "99",   # Miscellaneous
})

OEM_DESCRIPTION_KEYWORDS = frozenset({
    "original equipment manufacturer",
    "oem",
    "proprietary",
    "sole source",
    "sole-source",
    "only known source",
    "only responsible source",
    "brand name",
    "brand-name",
    "patent",
    "exclusive",
    "incumbent",
})


# ---------------------------------------------------------------------------
# Procurement / federal-funds terms for enforcement-record relevance scoring
# ---------------------------------------------------------------------------

PROCUREMENT_TERMS = frozenset({
    "contract",
    "procurement",
    "federal contract",
    "government contract",
    "false claims act",
    "fca",
    "false claims",
    "debarment",
    "suspension",
    "exclusion",
    "grant",
    "subcontract",
    "set-aside",
    "small business",
    "8(a)",
    "hubzone",
    "sdvosb",
    "wosb",
    "edwosb",
    "disadvantaged",
})

QUI_TAM_TERMS = frozenset({
    "qui tam",
    "relator",
    "united states ex rel",
    "u.s. ex rel",
})
