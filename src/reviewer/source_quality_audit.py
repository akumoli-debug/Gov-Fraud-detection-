"""Source-quality audit rules for contradiction-focused review."""

from __future__ import annotations

import json
from typing import Any

from src.reviewer.latent_signal_extractors import clean_text


SOURCE_QUALITY_FIELDS = [
    "candidate_id",
    "entity",
    "piid",
    "typology",
    "factor",
    "source_reference",
    "source_quality_category",
    "counts_as_concern_source",
    "is_official_or_quasi_concern_source",
    "is_procurement_metadata_only",
    "hard_public_contradiction_supported",
    "audit_reason",
]

OFFICIAL_CONCERN_TERMS = (
    "inactive",
    "revoked",
    "dissolved",
    "not in good standing",
    "forfeited",
    "suspended",
    "debarred",
    "exclusion",
    "responsibility",
    "size protest",
    "other than small",
    "not small",
    "affiliation",
    "oha",
    "license mismatch",
    "certification mismatch",
    "terminated for default",
)

NON_CONCERN_CONTEXT_TERMS = (
    "no active or inactive public entity record",
    "no public entity match",
    "did not reveal",
    "no relevant",
    "negative_search",
    "search view",
    "missing",
    "not found",
    "public gap",
    "requires review",
)

PROCUREMENT_METADATA_FACTORS = {
    "limited_competition_vague_high_value_scope",
    "large_modification_growth_plus_limited_competition",
    "amount_outlier_plus_vague_scope",
    "large_subaward_or_workshare_mismatch",
    "thin_or_new_prime_limited_competition",
    "prime_sub_shared_control_indicator",
}

COMPANY_SOURCE_TERMS = (
    "company",
    "website",
    "about",
    "capabilities",
    "capability statement",
    ".com",
    ".net",
    ".org",
)


def parse_factors(row: dict[str, Any]) -> list[dict[str, Any]]:
    raw = row.get("concern_factors_json") or "[]"
    try:
        factors = json.loads(raw)
    except json.JSONDecodeError:
        return []
    return [factor for factor in factors if isinstance(factor, dict)]


def _source_reference_text(factor: dict[str, Any]) -> str:
    return clean_text(factor.get("source_reference")).lower()


def _factor_text(factor: dict[str, Any]) -> str:
    return " ".join(
        clean_text(factor.get(key))
        for key in ("typology", "factor", "evidence", "source_reference")
    ).lower()


def is_procurement_metadata_only(factor: dict[str, Any]) -> bool:
    factor_name = clean_text(factor.get("factor"))
    source = _source_reference_text(factor)
    if factor_name in PROCUREMENT_METADATA_FACTORS:
        return True
    return any(token in source for token in ("usaspending", "fpds", "local comparable award universe", "latent_candidates_scored", "amount_reconciliation"))


def _official_or_quasi_source(factor: dict[str, Any]) -> bool:
    source = _source_reference_text(factor)
    if factor.get("official_or_quasi"):
        return True
    return any(token in source for token in ("sam.gov", ".gov", "gao.gov", "oversight.gov", "justice.gov", "courtlistener", "opencorporates"))


def classify_factor(factor: dict[str, Any]) -> dict[str, Any]:
    text = _factor_text(factor)
    source = _source_reference_text(factor)
    procurement_metadata = is_procurement_metadata_only(factor)
    official_or_quasi = _official_or_quasi_source(factor)
    negative_or_gap = any(term in text for term in NON_CONCERN_CONTEXT_TERMS)
    concern_term = any(term in text for term in OFFICIAL_CONCERN_TERMS)

    if procurement_metadata:
        return {
            "source_quality_category": "official_procurement_metadata",
            "counts_as_concern_source": False,
            "is_official_or_quasi_concern_source": False,
            "is_procurement_metadata_only": True,
            "hard_public_contradiction_supported": False,
            "audit_reason": "Procurement metadata supports award linkage, amount, competition, PSC/NAICS, or price context but does not by itself establish a public-record contradiction.",
        }
    if negative_or_gap:
        category = "missing_or_unverified_source" if "sam.gov" in source or "not found" in text or "missing" in text else "generic_background_source"
        return {
            "source_quality_category": category,
            "counts_as_concern_source": False,
            "is_official_or_quasi_concern_source": False,
            "is_procurement_metadata_only": False,
            "hard_public_contradiction_supported": False,
            "audit_reason": "Negative or no-match search result is not concern evidence; it only documents that no public adverse case was found in that checked view.",
        }
    if concern_term and official_or_quasi:
        hard = bool(factor.get("hard_public_contradiction")) and any(
            term in text
            for term in (
                "inactive",
                "revoked",
                "dissolved",
                "not in good standing",
                "suspended",
                "debarred",
                "exclusion",
                "other than small",
                "license mismatch",
            )
        )
        category = "official_concern_source" if ".gov" in source or "sam.gov" in source else "quasi_official_concern_source"
        return {
            "source_quality_category": category,
            "counts_as_concern_source": True,
            "is_official_or_quasi_concern_source": True,
            "is_procurement_metadata_only": False,
            "hard_public_contradiction_supported": hard,
            "audit_reason": "Source text contains an official/quasi-official concern term that can support contradiction review.",
        }
    if "capability" in text and any(term in source for term in COMPANY_SOURCE_TERMS):
        return {
            "source_quality_category": "company_capability_source",
            "counts_as_concern_source": False,
            "is_official_or_quasi_concern_source": False,
            "is_procurement_metadata_only": False,
            "hard_public_contradiction_supported": False,
            "audit_reason": "Company capability material can support or resolve capability context, but it is not concern-source evidence by itself.",
        }
    if any(term in text for term in ("capability", "incumbent", "oem", "past performance", "sam active", "relevant naics")):
        return {
            "source_quality_category": "benign_explanation_source",
            "counts_as_concern_source": False,
            "is_official_or_quasi_concern_source": False,
            "is_procurement_metadata_only": False,
            "hard_public_contradiction_supported": False,
            "audit_reason": "Source supports a benign explanation or capability context rather than a concern source.",
        }
    return {
        "source_quality_category": "generic_background_source",
        "counts_as_concern_source": False,
        "is_official_or_quasi_concern_source": False,
        "is_procurement_metadata_only": False,
        "hard_public_contradiction_supported": False,
        "audit_reason": "Source does not meet concern-source rules.",
    }


def audit_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for row in rows:
        for factor in parse_factors(row):
            classified = classify_factor(factor)
            out.append(
                {
                    "candidate_id": row.get("candidate_id", ""),
                    "entity": row.get("entity", ""),
                    "piid": row.get("piid", ""),
                    "typology": factor.get("typology", ""),
                    "factor": factor.get("factor", ""),
                    "source_reference": factor.get("source_reference", ""),
                    **{key: str(value) for key, value in classified.items()},
                }
            )
    return out
