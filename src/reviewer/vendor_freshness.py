"""Vendor freshness features and overlay scoring."""

from __future__ import annotations

import csv
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from src.reviewer.award_history_features import parse_date
from src.reviewer.latent_case_packets import money
from src.reviewer.latent_signal_extractors import clean_text, first, parse_amount


VENDOR_FRESHNESS_FIELDS = [
    "candidate_id",
    "entity",
    "PIID",
    "state_formation_date",
    "SAM_registration_date",
    "first_seen_award_date",
    "first_prime_contract_date",
    "first_subaward_date",
    "first_DHS_award_date",
    "first_award_in_NAICS_date",
    "first_award_in_PSC_date",
    "days_from_formation_to_award",
    "days_from_SAM_registration_to_award",
    "days_from_first_federal_award_to_current_award",
    "entity_age_bucket",
]

SCORED_FRESHNESS_FIELDS = [
    "candidate_id",
    "entity",
    "PIID",
    "freshness_overlay_score",
    "freshness_route",
    "review_level",
    "independent_factor_count",
    "official_or_quasi_source_count",
    "hard_official_contradiction_count",
    "score_reasons",
    "caps_applied",
    "benign_reductions",
]


def _days(start: datetime | None, end: datetime | None) -> str:
    if not start or not end:
        return ""
    return str((end - start).days)


def _bucket(days: int | None) -> str:
    if days is None:
        return "unknown"
    if days < 90:
        return "under_90_days"
    if days < 180:
        return "under_180_days"
    if days < 365:
        return "under_1_year"
    if days < 1095:
        return "1_to_3_years"
    return "3_plus_years"


def _formation_date(candidate: dict[str, Any]) -> str:
    return first(candidate, "state_formation_date", "formation_date", "incorporation_date", "state_incorporation_date")


def _sam_registration_date(candidate: dict[str, Any]) -> str:
    return first(candidate, "SAM_registration_date", "sam_registration_date", "sam_entity_registration_date", "registration_date")


def build_vendor_freshness_features(candidates: list[dict[str, Any]], award_history_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    history_by_id = {row["candidate_id"]: row for row in award_history_rows}
    out: list[dict[str, Any]] = []
    for candidate in candidates:
        hist = history_by_id.get(clean_text(candidate.get("candidate_id")), {})
        award_date = parse_date(candidate.get("award_date"))
        formation_text = _formation_date(candidate)
        sam_text = _sam_registration_date(candidate)
        formation = parse_date(formation_text)
        sam_date = parse_date(sam_text)
        first_seen = parse_date(hist.get("first_seen_award_date"))
        formation_days = (award_date - formation).days if award_date and formation else None
        out.append(
            {
                "candidate_id": candidate.get("candidate_id", ""),
                "entity": candidate.get("entity", ""),
                "PIID": candidate.get("piid", ""),
                "state_formation_date": formation_text,
                "SAM_registration_date": sam_text,
                "first_seen_award_date": hist.get("first_seen_award_date", ""),
                "first_prime_contract_date": hist.get("first_prime_contract_date", ""),
                "first_subaward_date": hist.get("first_subaward_date", ""),
                "first_DHS_award_date": hist.get("first_DHS_award_date", ""),
                "first_award_in_NAICS_date": hist.get("first_award_in_NAICS_date", ""),
                "first_award_in_PSC_date": hist.get("first_award_in_PSC_date", ""),
                "days_from_formation_to_award": _days(formation, award_date),
                "days_from_SAM_registration_to_award": _days(sam_date, award_date),
                "days_from_first_federal_award_to_current_award": _days(first_seen, award_date),
                "entity_age_bucket": _bucket(formation_days),
            }
        )
    return out


def _yes(row: dict[str, Any], key: str) -> bool:
    return clean_text(row.get(key)).lower() == "yes"


def _int(value: Any) -> int:
    try:
        return int(float(clean_text(value) or 0))
    except ValueError:
        return 0


def _flag_text(row: dict[str, Any]) -> str:
    return " ".join(clean_text(value).lower() for value in row.values())


def service_complexity(candidate: dict[str, Any]) -> tuple[str, bool, bool]:
    text = " ".join(clean_text(candidate.get(key)).lower() for key in ("award_description", "naics", "psc", "score_reasons", "concern_factors_json"))
    categories = {
        "regulated_health_or_medical": ("medical", "health", "pharmacy", "clinical", "claims processing", "ambulance"),
        "aviation": ("aviation", "aircraft", "flight", "faa"),
        "maritime": ("boat", "vessel", "maritime", "interceptor"),
        "protective_services": ("security guard", "protective", "armed guard"),
        "construction": ("construction", "renovation", "roof", "electrical"),
        "IT/cyber/software": ("software", "cyber", "cloud", "fedramp", "information technology"),
    }
    for category, terms in categories.items():
        if any(term in text for term in terms):
            return category, category != "IT/cyber/software", True
    return "", False, False


def score_freshness_overlay(
    candidates: list[dict[str, Any]],
    freshness_rows: list[dict[str, Any]],
    award_rows: list[dict[str, Any]],
    asymmetry_rows: list[dict[str, Any]],
    claims_by_id: dict[str, list[dict[str, Any]]],
    contradictions_by_id: dict[str, list[dict[str, Any]]],
) -> list[dict[str, Any]]:
    freshness = {row["candidate_id"]: row for row in freshness_rows}
    history = {row["candidate_id"]: row for row in award_rows}
    asymmetry = {row["candidate_id"]: row for row in asymmetry_rows}
    scored: list[dict[str, Any]] = []
    for candidate in candidates:
        cid = clean_text(candidate.get("candidate_id"))
        fresh = freshness.get(cid, {})
        hist = history.get(cid, {})
        asym = asymmetry.get(cid, {})
        amount = parse_amount(candidate.get("amount_at_issue"))
        service_category, regulated, high_complexity = service_complexity(candidate)
        score = 0
        reasons: list[str] = []
        caps: list[str] = []
        reductions: list[str] = []
        official_sources = len(contradictions_by_id.get(cid, []))
        hard = sum(1 for row in contradictions_by_id.get(cid, []) if "high" in clean_text(row.get("materiality")).lower())
        formation_days = _int(fresh.get("days_from_formation_to_award")) if fresh.get("days_from_formation_to_award") else None
        sam_days = _int(fresh.get("days_from_SAM_registration_to_award")) if fresh.get("days_from_SAM_registration_to_award") else None
        first_federal = _yes(hist, "is_first_federal_award")
        first_prime = _yes(hist, "is_first_prime_award")
        first_dhs = _yes(hist, "is_first_DHS_award")
        no_prior_sub = _yes(hist, "no_prior_subaward_records")
        no_bid = _yes(asym, "no_bid_or_limited_competition_flag")
        sole = _yes(asym, "sole_source_flag")
        one_offer = _yes(asym, "one_offer_flag")
        weak_capability = "no source-backed benign explanation" in clean_text(candidate.get("benign_explanation_summary")).lower()
        strong_benign = clean_text(candidate.get("benign_explanation_strength")).lower() == "strong"
        prior_same_naics = _int(hist.get("prior_same_naics_count"))
        prior_same_psc = _int(hist.get("prior_same_psc_count"))

        if formation_days is not None and formation_days < 180:
            score += 10
            reasons.append("entity formed under 180 days before award")
        if formation_days is not None and formation_days < 90:
            score += 15
            reasons.append("entity formed under 90 days before award")
        if sam_days is not None and sam_days < 180:
            score += 10
            reasons.append("SAM registration under 180 days before award")
        if first_prime and amount > 25_000_000:
            score += 30
            reasons.append("first-ever federal prime contract over $25M")
        elif first_prime and amount > 10_000_000:
            score += 25
            reasons.append("first-ever federal prime contract over $10M")
        elif first_prime and amount > 1_000_000:
            score += 20
            reasons.append("first-ever federal prime contract over $1M")
        if first_dhs and amount > 5_000_000:
            score += 15
            reasons.append("first-ever DHS contract over $5M")
        if (_yes(hist, "is_first_award_in_naics") or _yes(hist, "is_first_award_in_psc")) and amount > 10_000_000:
            score += 15
            reasons.append("first award in NAICS/PSC over $10M")
        if no_prior_sub and amount > 10_000_000 and high_complexity:
            score += 15
            reasons.append("no prior FFATA subaward record despite large complex service")
        if _yes(hist, "current_award_is_10x_prior_max"):
            score += 15
            reasons.append("current award is 10x prior max award")
        if _yes(hist, "current_award_is_100x_prior_max"):
            score += 20
            reasons.append("current award is 100x prior max award")
        if no_bid or sole or one_offer:
            score += 20
            reasons.append("one-off / one-offer / no-bid / sole-source flag")
        if no_bid and amount > 10_000_000 and high_complexity:
            score += 20
            reasons.append("limited competition plus high-value complex service")
        if _yes(asym, "large_modification_growth_after_sole_source_or_letter_contract"):
            score += 20
            reasons.append("large modification growth after sole-source or letter contract")

        claim_text = " ".join(clean_text(row.get("claim_type")) for row in claims_by_id.get(cid, []))
        if "prior_same_service" in claim_text or "incumbent" in claim_text:
            if first_federal or (first_prime and no_prior_sub):
                score += 25
                official_sources += 1
                reasons.append("J&A claims prior experience but no USAspending/FFATA corroboration")
            if first_federal and "incumbent" in claim_text:
                score += 30
                official_sources += 1
                hard += 1 if contradictions_by_id.get(cid) else 0
                reasons.append("J&A claims incumbent/same-service performance but this is first federal contract")
        if "redacted_alternate_source" in claim_text or "only_one_source" in claim_text:
            if no_bid or sole or one_offer:
                score += 25
                official_sources += 1
                reasons.append("RFI/alternate source or only-source claim intersects with one-source solicitation")

        if first_federal and amount > 10_000_000 and (no_bid or sole):
            score += 20
            reasons.append("first federal contract over $10M plus no-bid/sole-source")
        if first_dhs and weak_capability and high_complexity:
            score += 20
            reasons.append("first DHS contract plus weak capability match plus high-complexity service")
        if first_federal and ("J&A claims prior experience" in "; ".join(reasons)):
            score += 25
            reasons.append("first federal contract plus J&A prior-experience claim contradiction")
        if formation_days is not None and formation_days < 180 and amount > 10_000_000 and no_bid:
            score += 20
            reasons.append("under-180-day company plus over-$10M no-bid award")
        if first_federal and regulated and weak_capability:
            score += 20
            reasons.append("no prior federal history plus regulated service plus unresolved registry/capability marker")
        if first_federal and amount > 10_000_000 and any(term in _flag_text(candidate) for term in ("cmra", "ups store", "residential")):
            score += 15
            reasons.append("residential/CMRA address plus first federal contract over $10M")
        if _yes(asym, "large_modification_growth_after_sole_source_or_letter_contract") and first_federal and no_bid:
            score += 15
            reasons.append("large modification growth plus first federal contract plus limited competition")

        if strong_benign:
            score -= 30
            reductions.append("strong public capability/past-performance match")
        if any(term in clean_text(candidate.get("benign_explanation_summary")).lower() for term in ("incumbent", "specialty", "oem")):
            score -= 25
            reductions.append("incumbent/specialty vendor/OEM explanation")
        if any(term in clean_text(candidate.get("benign_explanation_summary")).lower() for term in ("disaster", "emergency", "public authority", "utility")):
            score -= 25
            reductions.append("disaster/emergency/public authority/utility explanation")
        if prior_same_naics >= 5 or prior_same_psc >= 5:
            score -= 20
            reductions.append("many prior similar NAICS/PSC awards")
        if _int(hist.get("prior_DHS_award_count")) >= 2 and (prior_same_naics or prior_same_psc):
            score -= 15
            reductions.append("prior DHS same-service awards")
        if _int(candidate.get("negative_search_count")) > 0:
            score -= 10
            reductions.append("negative adverse search completed with no adverse result")
        score = max(score, 0)

        independent = len({reason.split(" plus ")[0].split(" but ")[0].split(" despite ")[0] for reason in reasons})
        if reasons and all("formed" in reason or "SAM registration" in reason for reason in reasons):
            score = min(score, 39)
            caps.append("company newness alone max score 39")
        if first_federal and not (no_bid or sole or one_offer or claim_text or weak_capability) and score:
            score = min(score, 49)
            caps.append("first federal contract alone max score 49")
        if (no_bid or sole or one_offer) and not (first_federal or weak_capability or claim_text) and score:
            score = min(score, 49)
            caps.append("no-bid/limited competition alone max score 49")
        if first_federal and (no_bid or sole) and strong_benign:
            score = min(score, 59)
            caps.append("first contract plus no-bid with strong capability max score 59")
        if official_sources == 0:
            score = min(score, 59)
            caps.append("no official/quasi-official contradiction max score 59")

        route = "public_gap_only"
        review_level = "none"
        if strong_benign and score < 60:
            route = "benign_explanation_confirmed"
        elif score >= 80 and independent >= 4 and official_sources >= 2 and not strong_benign:
            route = "procurement_integrity_review_candidate"
            review_level = "high"
        elif score >= 60 and official_sources >= 1 and not strong_benign:
            route = "agency_file_needed"
            review_level = "elevated"
        elif score > 0:
            route = "agency_file_needed" if official_sources else "public_gap_only"

        scored.append(
            {
                "candidate_id": cid,
                "entity": candidate.get("entity", ""),
                "PIID": candidate.get("piid", ""),
                "freshness_overlay_score": score,
                "freshness_route": route,
                "review_level": review_level,
                "independent_factor_count": independent,
                "official_or_quasi_source_count": official_sources,
                "hard_official_contradiction_count": hard,
                "score_reasons": "; ".join(reasons),
                "caps_applied": "; ".join(dict.fromkeys(caps)),
                "benign_reductions": "; ".join(reductions),
            }
        )
    scored.sort(key=lambda row: (-int(row["freshness_overlay_score"]), row["entity"], row["PIID"]))
    return scored


def write_vendor_freshness_features(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=VENDOR_FRESHNESS_FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def write_scored(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=SCORED_FRESHNESS_FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def packet_markdown(candidate: dict[str, Any], fresh: dict[str, Any], history: dict[str, Any], asym: dict[str, Any], scored: dict[str, Any], claims: list[dict[str, Any]]) -> str:
    return "\n".join(
        [
            f"# Vendor Freshness Packet: {clean_text(candidate.get('entity'))}",
            "",
            "Public-source procurement-integrity triage only. This is not an allegation, adjudication, or finding.",
            "",
            "## Award Identity",
            f"- PIID: {candidate.get('piid')}",
            f"- amount: {money(parse_amount(candidate.get('amount_at_issue')))}",
            f"- route: {scored.get('freshness_route')}",
            f"- score: {scored.get('freshness_overlay_score')}",
            "",
            "## Entity Age / Registration",
            f"- state formation date: {fresh.get('state_formation_date') or 'unknown'}",
            f"- SAM registration date: {fresh.get('SAM_registration_date') or 'unknown'}",
            f"- age bucket: {fresh.get('entity_age_bucket')}",
            "",
            "## Award History",
            f"- first federal award: {history.get('is_first_federal_award')}",
            f"- first DHS award: {history.get('is_first_DHS_award')}",
            f"- prior award count: {history.get('prior_award_count_total')}",
            f"- prior same NAICS count: {history.get('prior_same_naics_count')}",
            f"- prior same PSC count: {history.get('prior_same_psc_count')}",
            f"- award leap ratio: {history.get('award_leap_ratio')}",
            "",
            "## Procurement Asymmetry",
            f"- extent competed: {asym.get('extent_competed')}",
            f"- solicitation procedures: {asym.get('solicitation_procedures')}",
            f"- offers received: {asym.get('number_of_offers_received')}",
            f"- no-bid / limited competition: {asym.get('no_bid_or_limited_competition_flag')}",
            "",
            "## J&A Claims",
            *([f"- {claim.get('claim_type')}: {claim.get('claim_text')}" for claim in claims] or ["- No parsed J&A claims available."]),
            "",
            "## Capability / Benign Explanations",
            f"- capability summary: {candidate.get('benign_explanation_summary') or 'No source-backed benign explanation in loaded overlay inputs.'}",
            f"- benign reductions: {scored.get('benign_reductions') or 'none'}",
            "",
            "## Final Route",
            f"- reasons: {scored.get('score_reasons') or 'No scored freshness/asymmetry intersection.'}",
            f"- caps: {scored.get('caps_applied') or 'none'}",
        ]
    ) + "\n"


def safe_filename(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", clean_text(value))[:90].strip("_") or "case"
