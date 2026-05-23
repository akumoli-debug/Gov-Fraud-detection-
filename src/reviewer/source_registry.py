"""Registry of public sources used by the fluid procurement-integrity review."""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlparse


@dataclass(frozen=True)
class SourceRegistryEntry:
    source_name: str
    source_family: str
    url_pattern: str
    domain: str
    required: bool = False
    provider: str = ""
    required_for_strict_mode: bool = False


SOURCE_REGISTRY: list[SourceRegistryEntry] = [
    # Core federal spending / procurement
    SourceRegistryEntry("USASpending", "core_federal_spending_procurement", "https://www.usaspending.gov/*", "usaspending.gov", True),
    SourceRegistryEntry("SAM.gov", "core_federal_spending_procurement", "https://sam.gov/*", "sam.gov", True),
    SourceRegistryEntry("FPDS", "core_federal_spending_procurement", "https://www.fpds.gov/*", "fpds.gov"),
    SourceRegistryEntry("Acquisition.gov", "core_federal_spending_procurement", "https://www.acquisition.gov/*", "acquisition.gov"),
    SourceRegistryEntry("GAO", "core_federal_spending_procurement", "https://www.gao.gov/*", "gao.gov"),
    SourceRegistryEntry("Oversight.gov", "core_federal_spending_procurement", "https://www.oversight.gov/*", "oversight.gov"),
    SourceRegistryEntry("DHS OIG", "core_federal_spending_procurement", "https://www.oig.dhs.gov/*", "oig.dhs.gov"),
    # DHS / component sources
    SourceRegistryEntry("DHS", "dhs_component", "https://www.dhs.gov/*", "dhs.gov"),
    SourceRegistryEntry("CBP", "dhs_component", "https://www.cbp.gov/*", "cbp.gov"),
    SourceRegistryEntry("FEMA", "dhs_component", "https://www.fema.gov/*", "fema.gov"),
    SourceRegistryEntry("ICE", "dhs_component", "https://www.ice.gov/*", "ice.gov"),
    SourceRegistryEntry("TSA", "dhs_component", "https://www.tsa.gov/*", "tsa.gov"),
    SourceRegistryEntry("USCIS", "dhs_component", "https://www.uscis.gov/*", "uscis.gov"),
    # Legal / enforcement / public proceedings
    SourceRegistryEntry("CourtListener", "legal_public_proceedings", "https://www.courtlistener.com/*", "courtlistener.com"),
    SourceRegistryEntry("Justia", "legal_public_proceedings", "https://law.justia.com/*", "law.justia.com"),
    SourceRegistryEntry("Justice.gov", "legal_public_proceedings", "https://www.justice.gov/*", "justice.gov"),
    # Entity / operational footprint
    SourceRegistryEntry("OpenCorporates", "entity_operational_footprint", "https://opencorporates.com/*", "opencorporates.com"),
    SourceRegistryEntry("LinkedIn", "entity_operational_footprint", "https://www.linkedin.com/*", "linkedin.com"),
    SourceRegistryEntry("Indeed", "entity_operational_footprint", "https://www.indeed.com/*", "indeed.com"),
    SourceRegistryEntry("Glassdoor", "entity_operational_footprint", "https://www.glassdoor.com/*", "glassdoor.com"),
    SourceRegistryEntry("BuildZoom", "entity_operational_footprint", "https://www.buildzoom.com/*", "buildzoom.com"),
    # Govcon / market intelligence
    SourceRegistryEntry("HigherGov", "govcon_market_intelligence", "https://www.highergov.com/*", "highergov.com"),
    SourceRegistryEntry("GovTribe", "govcon_market_intelligence", "https://govtribe.com/*", "govtribe.com"),
    SourceRegistryEntry("Washington Technology", "govcon_market_intelligence", "https://washingtontechnology.com/*", "washingtontechnology.com"),
    SourceRegistryEntry("Federal News Network", "govcon_market_intelligence", "https://federalnewsnetwork.com/*", "federalnewsnetwork.com"),
]

APPROVED_LIVE_WEB_SEARCH_PROVIDERS: dict[str, dict[str, object]] = {
    "serpapi": {
        "display_name": "SerpAPI",
        "required_for_strict_mode": True,
        "primary": True,
    },
    "google_cse": {
        "display_name": "Google CSE",
        "required_for_strict_mode": False,
        "primary": False,
        "supplemental": True,
    },
}

GOOGLE_CSE_VENDOR_RESTRICTION_STATUS = "unavailable_vendor_restriction"
GOOGLE_CSE_VENDOR_RESTRICTION_ERROR_CATEGORY = "api_not_available_to_project"
GOOGLE_CSE_VENDOR_RESTRICTION_SUMMARY = (
    "Google CSE unavailable due to Custom Search JSON API project access restriction; "
    "SerpAPI used as primary live web-search provider."
)


def approved_live_web_provider_names() -> list[str]:
    return list(APPROVED_LIVE_WEB_SEARCH_PROVIDERS)


def provider_required_for_strict_mode(provider: str) -> bool:
    return bool(APPROVED_LIVE_WEB_SEARCH_PROVIDERS.get(provider, {}).get("required_for_strict_mode", False))


DOMAIN_TO_ENTRY: dict[str, SourceRegistryEntry] = {
    entry.domain.lower(): entry for entry in SOURCE_REGISTRY
}


def normalize_domain(value: str) -> str:
    text = (value or "").strip().lower()
    if not text:
        return ""
    if "://" in text:
        host = urlparse(text).netloc.lower()
    else:
        host = text.split("/")[0].lower()
    if host.startswith("www."):
        host = host[4:]
    return host


def source_for_url(url: str) -> SourceRegistryEntry | None:
    host = normalize_domain(url)
    if not host:
        return None
    for domain, entry in DOMAIN_TO_ENTRY.items():
        if host == domain or host.endswith("." + domain):
            return entry
    return None


def source_name_for_url(url: str, default: str = "Web source") -> str:
    entry = source_for_url(url)
    return entry.source_name if entry else default


def source_family_for_url(url: str, default: str = "general_web") -> str:
    entry = source_for_url(url)
    return entry.source_family if entry else default


def domains_by_family() -> dict[str, list[str]]:
    families: dict[str, list[str]] = {}
    for entry in SOURCE_REGISTRY:
        families.setdefault(entry.source_family, []).append(entry.domain)
    return families


def registry_domains() -> list[str]:
    return [entry.domain for entry in SOURCE_REGISTRY]
