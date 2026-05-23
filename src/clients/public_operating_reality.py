"""Public operating-reality review helpers.

The checks in this module produce soft public-footprint indicators only. They do
not scrape LinkedIn, do not automate login-only sources, and do not create
findings about fraud, misconduct, or legality.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote_plus


def utc_today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def _clean(value: Any) -> str:
    if value is None:
        return ""
    text = str(value).strip()
    return "" if text.lower() in {"nan", "none", "<na>"} else text


def _number(value: Any) -> float | None:
    text = _clean(value).replace("$", "").replace(",", "")
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _standard(source_type: str, source_url: str, note: str, confidence: str = "low") -> dict[str, str]:
    return {
        "source_type": source_type or "unknown",
        "source_url": source_url or "manual_observation",
        "observed_at": utc_today(),
        "confidence": confidence if source_url or source_type == "manual_observation" else "low",
        "note": note,
    }


def _signal(status: str, source_type: str = "", source_url: str = "", notes: str = "", confidence: str = "low", **extra: Any) -> dict[str, Any]:
    evidence = [_standard(source_type, source_url, notes, confidence)] if (source_type or source_url or notes) else []
    return {
        "status": status,
        "source_url": source_url,
        "notes": notes,
        "evidence": evidence,
        **extra,
    }


def linkedin_search_url(legal_name: str, uei: str = "") -> str:
    query = " ".join(part for part in [legal_name, uei, "LinkedIn company"] if part)
    return f"https://www.google.com/search?q={quote_plus(query)}" if query else ""


def _manual_headcount(row: dict[str, Any]) -> tuple[str, str]:
    observed = _clean(row.get("linkedin_manual_headcount_observed") or row.get("manual_headcount_observed"))
    if not observed:
        return "not_checked", "unknown"
    lowered = observed.lower()
    if re.search(r"\b[1-5]\b", lowered) or "1-5" in lowered or "under 5" in lowered or "<5" in lowered:
        return "manual_observed", "1-5"
    if "6-25" in lowered:
        return "manual_observed", "6-25"
    if "26-100" in lowered:
        return "manual_observed", "26-100"
    if "100+" in lowered or "over 100" in lowered:
        return "manual_observed", "100+"
    return "manual_observed", "unknown"


def evaluate(row: dict[str, Any], evidence: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Return a structured soft public-footprint review object.

    Callers may pass analyst-supplied/manual fields in ``row``. This function
    does not perform network access and treats missing source URLs as low
    confidence, non-scoring context.
    """

    evidence = evidence or []
    legal_name = _clean(row.get("legal_name") or row.get("entity_name") or row.get("subawardee_name") or row.get("recipient_name"))
    uei = _clean(row.get("uei") or row.get("entity_uei") or row.get("subawardee_uei") or row.get("recipient_uei"))
    award_amount = _number(row.get("best_award_amount") or row.get("award_amount") or row.get("subaward_amount"))
    flags: list[str] = []
    score = 0
    public_footprint_score = 50
    capability_alignment_score = 50

    website_status = _clean(row.get("website_signal_status") or row.get("website_status_override"))
    website_url = _clean(row.get("website_signal_url") or row.get("website_url"))
    if not website_status:
        matched_web = [item for item in evidence if item.get("evidence_type") in {"web_presence", "archived_web_presence"} and item.get("matched")]
        if matched_web:
            website_status = "credible_capability_match"
            website_url = _clean(matched_web[0].get("url"))
        else:
            website_status = "not_checked"
    if website_status in {"thin_website", "no_website_found", "generic_website"}:
        flags.append("company_website_missing_or_thin")
        public_footprint_score -= 10
        if website_status == "thin_website" and award_amount and award_amount >= 1_000_000:
            flags.append("public_footprint_thin_for_award_size")
            score += 5
    elif website_status == "credible_capability_match":
        flags.append("public_capability_match_found")
        capability_alignment_score += 25
        score -= 10
    website_signal = _signal(website_status, "public_web", website_url, "Website status is a soft capability-context signal.", "medium" if website_url else "low")

    capability_status = _clean(row.get("capability_alignment_status"))
    if capability_status == "no_relevant_public_capability_found":
        flags.append("no_relevant_public_capability_found")
        capability_alignment_score -= 20
        score += 10
    elif capability_status in {"strong_match", "credible_capability_match", "public_capability_match_found"}:
        flags.append("public_capability_match_found")
        capability_alignment_score += 25
        score -= 10

    headcount_status, observed_range = _manual_headcount(row)
    headcount_note = _clean(row.get("linkedin_manual_source_note"))
    headcount_signal = _signal(
        headcount_status,
        "manual_observation" if headcount_status == "manual_observed" else "",
        "manual_observation" if headcount_status == "manual_observed" else "",
        headcount_note or "LinkedIn was not scraped or automated; only manual observations are stored.",
        "medium" if headcount_status == "manual_observed" else "low",
        observed_range=observed_range,
    )
    if observed_range == "1-5":
        flags.append("headcount_publicly_observed_under_5")
        public_footprint_score -= 15
        if award_amount and award_amount >= 10_000_000:
            score += 20
        elif award_amount and award_amount >= 1_000_000:
            score += 10

    office_status = _clean(row.get("office_signal_status") or row.get("address_signal_status")) or "not_checked"
    office_url = _clean(row.get("office_signal_url") or row.get("address_source_url"))
    if office_status == "shared_office_or_registered_agent":
        flags.append("address_appears_shared_or_registered_agent")
        public_footprint_score -= 5
    elif office_status == "no_public_match":
        score += 0
    office_signal = _signal(office_status, "public_address_record", office_url, "Address signal requires validation against source records.", "medium" if office_url else "low")

    careers_status = _clean(row.get("careers_signal_status") or row.get("job_listing_status")) or "not_checked"
    careers_url = _clean(row.get("careers_signal_url") or row.get("careers_url"))
    job_count = _number(row.get("job_count_observed"))
    relevant_jobs = [part.strip() for part in _clean(row.get("relevant_job_titles")).split(";") if part.strip()]
    if careers_status == "active_relevant_jobs":
        flags.append("job_postings_match_award_scope")
        capability_alignment_score += 10
        score -= 5
    elif careers_status == "no_active_jobs_found":
        if award_amount and award_amount >= 5_000_000:
            flags.append("no_active_hiring_for_large_service_award")
        score += 0
    careers_signal = _signal(
        careers_status,
        "public_job_board",
        careers_url,
        "Job listings can corroborate capability when relevant; no jobs found is weak and inconclusive.",
        "medium" if careers_url else "low",
        job_count_observed=None if job_count is None else int(job_count),
        relevant_job_titles=relevant_jobs,
    )

    past_status = _clean(row.get("past_performance_signal_status")) or "not_checked"
    matched_awards = [part.strip() for part in _clean(row.get("past_performance_matched_awards")).split(";") if part.strip()]
    if past_status == "strong_match":
        flags.append("strong_past_performance_match")
        capability_alignment_score += 25
        score -= 10
    elif past_status in {"weak_match", "no_match"}:
        capability_alignment_score -= 5
    past_performance_signal = _signal(
        past_status,
        "public_award_history",
        _clean(row.get("past_performance_source_url")),
        "Past performance matching is a public-source capability context signal.",
        "medium" if matched_awards else "low",
        matched_awards=matched_awards,
    )

    negative_status = _clean(row.get("negative_public_record_status")) or "none_found"
    negative_evidence = [item for item in evidence if item.get("matched") and item.get("evidence_type") in {"litigation_or_court_record", "bid_protest", "oversight_report", "official_enforcement"}]
    if negative_evidence:
        negative_status = "court_hit" if any(item.get("source_name") == "CourtListener" for item in negative_evidence) else "watchdog_hit"
    negative_public_record_signal = {
        "status": negative_status,
        "evidence": [
            _standard(_clean(item.get("source_name") or item.get("source")), _clean(item.get("url") or item.get("raw_reference")), _clean(item.get("notes") or item.get("note")), _clean(item.get("confidence") or "low"))
            for item in negative_evidence
        ],
    }

    if not flags:
        flags.append("public_footprint_signal_inconclusive")
    score = max(-25, min(25, score))
    summary = "Public footprint appears thin relative to award scope; requires validation." if any(flag in flags for flag in ["public_footprint_thin_for_award_size", "no_relevant_public_capability_found", "headcount_publicly_observed_under_5"]) else "Public operating-reality signals are inconclusive or capability-supportive; requires validation."

    return {
        "operating_reality_checked": True,
        "public_footprint_score": max(0, min(100, public_footprint_score)),
        "capability_alignment_score": max(0, min(100, capability_alignment_score)),
        "operating_reality_score": score,
        "headcount_signal": headcount_signal,
        "office_signal": office_signal,
        "careers_signal": careers_signal,
        "website_signal": website_signal,
        "past_performance_signal": past_performance_signal,
        "negative_public_record_signal": negative_public_record_signal,
        "operating_reality_flags": sorted(set(flags)),
        "operating_reality_summary": summary,
        "linkedin_manual_headcount_observed": _clean(row.get("linkedin_manual_headcount_observed")),
        "linkedin_manual_observation_date": _clean(row.get("linkedin_manual_observation_date")),
        "linkedin_manual_source_note": _clean(row.get("linkedin_manual_source_note")),
        "linkedin_search_url_generated": linkedin_search_url(legal_name, uei),
    }
