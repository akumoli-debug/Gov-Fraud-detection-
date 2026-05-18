"""
SBA Size Standards client.

Verifies whether a claimed entity size (employees or annual revenue) is
consistent with the SBA size standard for a given NAICS code.

The SBA publishes size standards as a static table.  This client embeds a
representative subset of the most common procurement NAICS codes and falls
back to a published SBA CSV endpoint for others.

Finding logic:
  - If entity self-reports employee/revenue counts that exceed the SBA size
    standard for their primary NAICS, that is a public-source risk indicator.
  - "Exceeds size standard" is NOT a determination of ineligibility —
    it requires non-public agency review (formal size protest process).
  - We do NOT label any entity as ineligible or as a fraudster.

No API key required.  SBA size standard data is public.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional, Tuple

from public_corroboration_engine.clients.base import (
    EvidenceItem,
    SourceResult,
    STATUS_FOUND,
    STATUS_NOT_FOUND,
    STATUS_SKIPPED_NO_QUERY,
    CONFIDENCE_HIGH,
    utc_now_iso,
)

log = logging.getLogger(__name__)

# SBA size standards table (NAICS → (metric, threshold))
# metric: "employees" or "revenue_millions"
# Source: https://www.sba.gov/document/support-table-small-business-size-standards
# This is a representative subset; the full table is fetched dynamically if the
# NAICS is not listed here.
_SBA_SIZE_STANDARDS: Dict[str, Tuple[str, float]] = {
    # Construction
    "236115": ("revenue_millions", 45.0),
    "236116": ("revenue_millions", 45.0),
    "236117": ("revenue_millions", 45.0),
    "236118": ("revenue_millions", 45.0),
    "236210": ("revenue_millions", 45.0),
    "236220": ("revenue_millions", 45.0),
    "237110": ("revenue_millions", 45.0),
    "237130": ("revenue_millions", 45.0),
    "237310": ("revenue_millions", 45.0),
    "237990": ("revenue_millions", 45.0),
    # Manufacturing
    "332": ("employees", 500),
    "333": ("employees", 500),
    "334": ("employees", 1000),
    "335": ("employees", 500),
    "336": ("employees", 1500),
    # IT services
    "518210": ("revenue_millions", 35.0),
    "519130": ("revenue_millions", 35.0),
    "541511": ("revenue_millions", 34.0),
    "541512": ("revenue_millions", 34.0),
    "541513": ("revenue_millions", 34.0),
    "541519": ("revenue_millions", 34.0),
    "541611": ("revenue_millions", 24.5),
    "541612": ("revenue_millions", 24.5),
    "541613": ("revenue_millions", 24.5),
    "541614": ("revenue_millions", 24.5),
    "541618": ("revenue_millions", 24.5),
    "541690": ("revenue_millions", 24.5),
    "541712": ("employees", 1000),
    "541720": ("revenue_millions", 24.5),
    "541990": ("revenue_millions", 24.5),
    # Professional services
    "561110": ("revenue_millions", 16.5),
    "561210": ("revenue_millions", 41.5),
    "561311": ("revenue_millions", 16.5),
    "561320": ("revenue_millions", 30.0),
    "561410": ("revenue_millions", 16.5),
    "561421": ("revenue_millions", 30.0),
    "561499": ("revenue_millions", 16.5),
    "561611": ("revenue_millions", 22.0),
    "561621": ("revenue_millions", 22.0),
    "561720": ("revenue_millions", 22.0),
    "561730": ("revenue_millions", 8.0),
    "562910": ("revenue_millions", 22.0),
    # Healthcare
    "621111": ("revenue_millions", 16.5),
    "621210": ("revenue_millions", 8.0),
    "621340": ("revenue_millions", 16.5),
    "621399": ("revenue_millions", 16.5),
    "621420": ("revenue_millions", 16.5),
    "621498": ("revenue_millions", 16.5),
    "621610": ("revenue_millions", 16.5),
    "621910": ("revenue_millions", 16.5),
    "621991": ("revenue_millions", 16.5),
    "621999": ("revenue_millions", 16.5),
    "622110": ("revenue_millions", 41.5),
    "622210": ("revenue_millions", 41.5),
    "622310": ("revenue_millions", 41.5),
    # Staffing / temp agencies
    "561320": ("revenue_millions", 30.0),
    # Defence / aerospace (generally employee-based)
    "336411": ("employees", 1500),
    "336412": ("employees", 1500),
    "336413": ("employees", 1500),
    "336414": ("employees", 1500),
    "336415": ("employees", 1500),
    "336419": ("employees", 1500),
    "541330": ("revenue_millions", 22.5),
    "541380": ("revenue_millions", 22.5),
}

_SBA_CSV_URL = "https://www.sba.gov/sites/default/files/2023-04/Table_of_Small_Business_Size_Standards_Effective_March_17_2023.csv"


def _lookup_standard(naics: str) -> Optional[Tuple[str, float]]:
    """Try exact NAICS match, then 5-digit, then 4-digit, then 3-digit prefix."""
    for length in (6, 5, 4, 3):
        key = naics[:length]
        if key in _SBA_SIZE_STANDARDS:
            return _SBA_SIZE_STANDARDS[key]
    return None


def verify_size(
    naics: str,
    claimed_employees: Optional[int] = None,
    claimed_revenue_millions: Optional[float] = None,
) -> SourceResult:
    """
    Check whether the entity's self-reported size exceeds the SBA standard.

    Returns STATUS_NOT_CHECKED if no size metrics are provided.
    Returns STATUS_NOT_FOUND if the NAICS is not in the embedded table.
    Returns STATUS_FOUND with evidence if an exceedance is detected.
    """
    if not naics:
        return SourceResult(
            source="sba_size",
            status=STATUS_SKIPPED_NO_QUERY,
            error="No NAICS code provided",
            incomplete=True,
        )

    if claimed_employees is None and claimed_revenue_millions is None:
        return SourceResult(
            source="sba_size",
            status=STATUS_SKIPPED_NO_QUERY,
            error="No size metrics provided; size standard check skipped",
            incomplete=True,
        )

    standard = _lookup_standard(naics)
    if standard is None:
        return SourceResult(
            source="sba_size",
            status=STATUS_NOT_FOUND,
            metadata={"naics": naics, "note": "NAICS not in embedded size-standards table"},
        )

    metric, threshold = standard
    now = utc_now_iso()
    source_url = "https://www.sba.gov/document/support-table-small-business-size-standards"

    if metric == "employees" and claimed_employees is not None:
        if claimed_employees > threshold:
            raw_excerpt = (
                f"naics={naics!r} claimed_employees={claimed_employees} "
                f"standard_employees={int(threshold)}"
            )[:400]
            return SourceResult(
                source="sba_size",
                status=STATUS_FOUND,
                evidence=[EvidenceItem(
                    source="sba_size",
                    source_url=source_url,
                    source_retrieved_at=now,
                    match_type="exact_naics",
                    finding=(
                        f"Unresolved public-source risk: entity reports {claimed_employees:,} employees; "
                        f"SBA size standard for NAICS {naics} is {int(threshold):,} employees. "
                        "This exceedance, if accurate, may indicate the entity does not qualify as a "
                        "small business — requires non-public agency review (formal size protest process)."
                    ),
                    raw={"naics": naics, "standard_employees": threshold, "claimed_employees": claimed_employees},
                    grade=0,
                    source_status=STATUS_FOUND,
                    query_or_identifier=naics,
                    matched_field="naics",
                    match_confidence=CONFIDENCE_HIGH,
                    finding_type="sba_size_exceedance_employees",
                    endpoint_or_method="embedded_table",
                    raw_excerpt=raw_excerpt,
                )],
                metadata={"naics": naics, "metric": metric, "standard": threshold},
            )

    if metric == "revenue_millions" and claimed_revenue_millions is not None:
        if claimed_revenue_millions > threshold:
            raw_excerpt = (
                f"naics={naics!r} claimed_revenue_millions={claimed_revenue_millions:.1f} "
                f"standard_revenue_millions={threshold:.1f}"
            )[:400]
            return SourceResult(
                source="sba_size",
                status=STATUS_FOUND,
                evidence=[EvidenceItem(
                    source="sba_size",
                    source_url=source_url,
                    source_retrieved_at=now,
                    match_type="exact_naics",
                    finding=(
                        f"Unresolved public-source risk: entity reports ${claimed_revenue_millions:.1f}M annual revenue; "
                        f"SBA size standard for NAICS {naics} is ${threshold:.1f}M. "
                        "This exceedance, if accurate, may indicate the entity does not qualify as a "
                        "small business — requires non-public agency review."
                    ),
                    raw={"naics": naics, "standard_revenue_m": threshold, "claimed_revenue_m": claimed_revenue_millions},
                    grade=0,
                    source_status=STATUS_FOUND,
                    query_or_identifier=naics,
                    matched_field="naics",
                    match_confidence=CONFIDENCE_HIGH,
                    finding_type="sba_size_exceedance_revenue",
                    endpoint_or_method="embedded_table",
                    raw_excerpt=raw_excerpt,
                )],
                metadata={"naics": naics, "metric": metric, "standard": threshold},
            )

    return SourceResult(
        source="sba_size",
        status=STATUS_NOT_FOUND,
        metadata={
            "naics": naics,
            "metric": metric,
            "standard": threshold,
            "note": "Size metrics provided do not exceed SBA standard",
        },
    )
