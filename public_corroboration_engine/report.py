"""
Report renderer for public-corroboration results.

Produces:
  1. render_text_report()          — plain-text report for terminal / PDF embedding
  2. render_json_report()          — pretty-printed JSON for machine consumption
  3. render_markdown_dossier()     — structured Markdown dossier for a single entity
  4. render_markdown_summary_report() — multi-entity summary Markdown report

Language constraints enforced throughout:
  - No use of "fraud", "fraudster", "criminal", "guilty", "convicted"
    unless directly quoting an official source record.
  - All findings are framed as "public-source risk indicators" that
    "require non-public agency review."
  - Grade labels are neutral descriptors, not legal conclusions.
  - Incomplete source coverage is prominently surfaced.
"""

from __future__ import annotations

import json
import textwrap
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

# ---------------------------------------------------------------------------
# Grade labels — neutral, non-prejudicial
# ---------------------------------------------------------------------------

_GRADE_LABELS = {
    0: "No public-source indicator found",
    1: "Weak public-source signal (publicly explained or low-confidence match)",
    2: "Moderate public-source risk indicator (corroboration warranted)",
    3: "Strong public-source risk indicator (requires agency review)",
    4: "Very strong public-source risk indicator (requires immediate agency review)",
    5: "Multiple independent very strong public-source risk indicators",
}

_GRADE_BORDER = {
    0: "─",
    1: "─",
    2: "═",
    3: "═",
    4: "█",
    5: "█",
}

# ---------------------------------------------------------------------------
# Recommended labels — non-prejudicial, action-oriented
# ---------------------------------------------------------------------------

_RECOMMENDED_LABELS = {
    0: "no_public_indicator",
    1: "publicly_explained_low_risk",
    2: "unresolved_moderate_risk_indicator",
    3: "strong_unresolved_risk_indicator",
    4: "very_strong_unresolved_risk_indicator",
    5: "multiple_very_strong_unresolved_risk_indicators",
}

# ---------------------------------------------------------------------------
# Source display names
# ---------------------------------------------------------------------------

_SOURCE_DISPLAY_NAMES = {
    "usaspending": "USASpending",
    "sam_entity": "SAM Entity",
    "sam_exclusions": "SAM Exclusions",
    "sba_size": "SBA Size Standards",
    "gao": "GAO Bid Protests",
    "courtlistener": "CourtListener/RECAP",
    "doj": "DOJ/Public Enforcement",
    "oig": "OIG/Public Enforcement",
}

_SOURCE_ORDER = [
    "usaspending",
    "sam_entity",
    "sam_exclusions",
    "sba_size",
    "gao",
    "courtlistener",
    "doj",
    "oig",
]

# ---------------------------------------------------------------------------
# Legal text
# ---------------------------------------------------------------------------

_DISCLAIMER = (
    "DISCLAIMER: This report contains public-source risk indicators assembled from "
    "publicly available government databases and court records.  It does NOT constitute "
    "a determination of fraud, ineligibility, debarment, or any legal conclusion. "
    "All findings require review by a qualified contracting officer, legal counsel, "
    "or OIG investigator with access to non-public records before any adverse action "
    "is taken against the entity identified herein."
)

_LEGAL_NOTE = (
    "This dossier does not allege fraud or wrongdoing. It identifies public-source "
    "procurement-risk indicators for review by a qualified contracting officer, legal "
    "counsel, or OIG investigator. Absence of public-source evidence is not proof of "
    "innocence — non-public agency records may contain additional relevant information "
    "not captured by any public database."
)

_NEXT_STEP_DESCRIPTIONS = {
    "no_action_publicly_explained": (
        "Public records adequately explain the surfaced indicators. No further review is "
        "required based on public data alone. File this dossier for reference. "
        "Non-public agency records may still be consulted at the contracting officer's discretion."
    ),
    "monitor": (
        "Source coverage is incomplete and a definitive determination cannot be made. "
        "Re-run this review once missing API keys are configured or source gaps are resolved. "
        "Flag this entity for monitoring in the next review cycle."
    ),
    "manual_public_review": (
        "Moderate public-source indicators require a manual analyst review of the underlying "
        "source records. Verify the match quality and check for additional public context "
        "before escalating to agency file review."
    ),
    "agency_file_review": (
        "Strong public-source indicators require review of non-public agency records. "
        "Forward this dossier to the relevant contracting officer or program office for "
        "comparison against invoices, proposals, J&A documents, and past-performance records."
    ),
    "referral_review_if_nonpublic_evidence_confirms": (
        "Very strong public-source indicators are present. If non-public agency records "
        "corroborate the public findings, this case may warrant referral to the agency OIG "
        "or relevant oversight authority. This referral decision must be made by a qualified "
        "contracting officer or legal counsel — not by automated tools."
    ),
}

# ---------------------------------------------------------------------------
# Helpers shared by text and Markdown renderers
# ---------------------------------------------------------------------------


def _wrap(text: str, width: int = 90, indent: str = "  ") -> str:
    return textwrap.fill(text, width=width, initial_indent=indent, subsequent_indent=indent)


def _hr(char: str = "─", width: int = 92) -> str:
    return char * width


def _grade_block(grade: int) -> str:
    label = _GRADE_LABELS.get(grade, "Unknown grade")
    return f"  COMPOSITE GRADE: {grade}/5 — {label}"


# ---------------------------------------------------------------------------
# Derived-field helpers used by Markdown renderers
# ---------------------------------------------------------------------------


def _derive_recommended_label(grade: int) -> str:
    return _RECOMMENDED_LABELS.get(grade, _RECOMMENDED_LABELS[5])


def _derive_recommended_next_step(
    grade: int,
    incomplete_sources: List[str],
    evidence_items: List[Dict[str, Any]],
) -> str:
    if grade == 0 and not incomplete_sources:
        return "no_action_publicly_explained"
    if grade == 0:
        return "monitor"
    if grade == 1:
        return "no_action_publicly_explained"
    if grade == 2:
        return "manual_public_review"
    if grade == 3:
        return "agency_file_review"
    return "referral_review_if_nonpublic_evidence_confirms"


def _derive_analyst_confidence(
    grade: int,
    incomplete_sources: List[str],
    all_source_statuses: Dict[str, str],
) -> str:
    total = len(all_source_statuses)
    n_incomplete = len(incomplete_sources)
    if n_incomplete == 0:
        return "High — all configured sources returned results"
    if n_incomplete <= 2 and grade >= 2:
        return (
            f"Moderate — {n_incomplete} of {total} source(s) incomplete; "
            "grade is still meaningful from checked sources"
        )
    if n_incomplete > 2:
        return (
            f"Low — {n_incomplete} of {total} source(s) incomplete; "
            "result may be materially incomplete"
        )
    return f"Moderate — {n_incomplete} of {total} source(s) incomplete"


def _derive_source_completeness(
    all_source_statuses: Dict[str, str],
    incomplete_sources: List[str],
) -> str:
    total = len(all_source_statuses)
    n_incomplete = len(incomplete_sources)
    complete = total - n_incomplete
    if n_incomplete == 0:
        return f"Complete — {complete}/{total} sources checked"
    return (
        f"INCOMPLETE — {complete}/{total} sources checked; "
        f"{n_incomplete} source(s) could not be verified: "
        f"{', '.join(sorted(incomplete_sources))}"
    )


def _what_corroborates(evidence_items: List[Dict[str, Any]]) -> List[str]:
    """Evidence items that support the risk indicators (grade ≥ 2, not downgraded)."""
    return [
        f"[{_SOURCE_DISPLAY_NAMES.get(item['source'], item['source'])}] "
        f"Grade {item['grade']}/5 — {item['finding']}"
        for item in evidence_items
        if item.get("grade", 0) >= 2 and not item.get("downgrade_reason")
    ]


def _what_explains_away(evidence_items: List[Dict[str, Any]]) -> List[str]:
    """Evidence items that reduce concern."""
    out = []
    for item in evidence_items:
        src = _SOURCE_DISPLAY_NAMES.get(item.get("source", ""), item.get("source", ""))
        if item.get("downgrade_reason"):
            out.append(f"[{src}] Downgraded: {item['downgrade_reason']}")
        elif item.get("public_explanation"):
            out.append(f"[{src}] Explained: {item['public_explanation']}")
    return out


def _build_unresolved_questions(
    evidence_items: List[Dict[str, Any]],
    incomplete_sources: List[str],
    grade: int,
) -> List[str]:
    questions = []

    unresolved = [
        item for item in evidence_items
        if item.get("grade", 0) >= 2
        and not item.get("downgrade_reason")
        and not item.get("public_explanation")
    ]
    for item in unresolved[:5]:
        src = _SOURCE_DISPLAY_NAMES.get(item.get("source", ""), item.get("source", ""))
        finding = item.get("finding", "")[:200]
        questions.append(f"{src}: {finding}")

    for source in sorted(incomplete_sources):
        src_display = _SOURCE_DISPLAY_NAMES.get(source, source)
        questions.append(
            f"{src_display} could not be fully checked — results may be incomplete."
        )

    if not questions and grade == 0:
        questions.append(
            "No unresolved questions from public data. Non-public agency records "
            "should still be consulted before a final determination."
        )

    return questions


def _build_innocent_explanations(
    meta: Dict[str, Any],
    evidence_items: List[Dict[str, Any]],
) -> List[str]:
    """Generate context-sensitive innocent explanations to test."""
    naics = meta.get("naics") or ""
    match_types = {item.get("match_type", "") for item in evidence_items}
    sources = {item.get("source", "") for item in evidence_items}
    findings_text = " ".join(item.get("finding", "").lower() for item in evidence_items)

    explanations: List[str] = []

    if "name_only" in match_types:
        explanations.append(
            "Name similarity without UEI/CAGE match — the flagged record may refer to a "
            "different legal entity with a similar name. Verify the UEI and CAGE code "
            "against the source record before treating as a confirmed match."
        )

    if "usaspending" in sources or "sole" in findings_text or "not competed" in findings_text:
        explanations.append(
            "OEM or incumbent supplier relationship — sole-source awards are common for "
            "proprietary equipment, specialized maintenance, or follow-on services from an "
            "established incumbent. Check the award description and J&A document for a "
            "documented OEM or exclusive-source justification."
        )

    if "parent" in findings_text or "subsidiary" in findings_text or "affiliate" in findings_text:
        explanations.append(
            "Legitimate parent/subsidiary structure — award volume or entity data may reflect "
            "a parent company relationship that is publicly recorded in SAM.gov. Verify the "
            "'Immediate Owner' and 'Highest Owner' fields in the SAM entity record."
        )

    if any(s in sources for s in ("doj", "oig", "courtlistener")):
        explanations.append(
            "Settlement without admission of liability — DOJ/OIG settlements and court filings "
            "do not establish fault; a settlement may reflect business risk management rather "
            "than actual misconduct. Review the settlement agreement for admission language."
        )

    if "sam_exclusions" in sources or "exclusion" in findings_text:
        explanations.append(
            "Exclusion for a related or predecessor entity — exclusion records may name "
            "individuals, prior entity names, or related parties that no longer apply to "
            "the current registered vendor. Cross-check the excluded name and UEI exactly."
        )

    if any(x in findings_text for x in ("8(a)", "anc", "hubzone", "set-aside", "small business")):
        explanations.append(
            "ANC/8(a)/small-business program structure — Alaska Native Corporations, tribal "
            "entities, and certified 8(a) firms operate under different competitive rules and "
            "size thresholds that are publicly documented in SAM.gov and SBA certification records."
        )

    if naics:
        explanations.append(
            f"Specialized PSC/NAICS fit — NAICS {naics} may correspond to a niche market "
            "with few qualified vendors, making limited competition or sole-source awards "
            "legitimate under FAR Part 6. Verify the number of qualified offerors for this "
            "NAICS in the relevant geographic area."
        )

    if "foreign" in findings_text or "international" in findings_text:
        explanations.append(
            "Foreign-award data-quality issue — USASpending data for foreign-entity or "
            "international awards may have registration inconsistencies that do not reflect "
            "actual compliance problems. Verify the entity's country of registration."
        )

    explanations.append(
        "Agency-specific buying pattern — some agencies have recurring requirements with "
        "a small set of qualified vendors; high award concentration may reflect legitimate "
        "specialized capability rather than an anomaly requiring escalation."
    )

    return explanations


# ---------------------------------------------------------------------------
# Markdown dossier renderer (single entity)
# ---------------------------------------------------------------------------


def render_markdown_dossier(
    result: Dict[str, Any],
    pipeline_flags: Optional[List[str]] = None,
) -> str:
    """
    Render a full Markdown dossier for a single entity review result.

    Sections (all required):
      Executive Summary · Why This Candidate Surfaced · What Public Records Corroborate
      What Public Records Explain Away · What Remains Unresolved
      What Would Require Non-Public Agency Data · Source-by-Source Findings
      Evidence Table · Innocent Explanations to Test · Recommended Next Step
      Legal/Safety Note
    """
    meta = result.get("run_metadata", {})
    composite = result.get("composite_score", {})
    source_results = result.get("source_results", [])

    entity = meta.get("entity_name", "UNKNOWN ENTITY")
    uei = meta.get("uei") or "—"
    cage = meta.get("cage") or "—"
    naics = meta.get("naics") or "—"
    run_ts = meta.get("run_timestamp", "")
    grade = composite.get("composite_grade", 0)
    incomplete = composite.get("incomplete_sources", [])
    summary = composite.get("summary", "")
    evidence_items = composite.get("evidence_items", [])
    grade_basis = composite.get("grade_basis", [])
    all_statuses = composite.get("all_source_statuses", {})

    recommended_label = _derive_recommended_label(grade)
    recommended_next_step = _derive_recommended_next_step(grade, incomplete, evidence_items)
    analyst_confidence = _derive_analyst_confidence(grade, incomplete, all_statuses)
    source_completeness = _derive_source_completeness(all_statuses, incomplete)

    # Pull error messages from source_results for display
    source_errors: Dict[str, str] = {
        sr["source"]: sr["error"]
        for sr in source_results
        if isinstance(sr, dict) and sr.get("error")
    }

    lines: List[str] = []

    # ------------------------------------------------------------------ Title
    lines.append(f"# {entity}")
    lines.append("")
    lines.append("*Public Corroboration Engine — Procurement Risk Dossier*  ")
    lines.append(f"*Generated: {run_ts}*")
    lines.append("")

    # -------------------------------------------------------- Executive Summary
    lines.append("## Executive Summary")
    lines.append("")
    lines.append("| Field | Value |")
    lines.append("|---|---|")
    lines.append(f"| **UEI** | `{uei}` |")
    lines.append(f"| **CAGE** | `{cage}` |")
    lines.append(f"| **NAICS** | `{naics}` |")
    lines.append(
        f"| **Award period** | "
        f"{meta.get('award_start', '—')} to {meta.get('award_end', '—')} |"
    )
    lines.append(
        f"| **Evidence grade** | **{grade}/5** — {_GRADE_LABELS.get(grade, '')} |"
    )
    lines.append(f"| **Recommended label** | `{recommended_label}` |")
    lines.append(f"| **Recommended next step** | `{recommended_next_step}` |")
    lines.append(f"| **Analyst confidence** | {analyst_confidence} |")
    lines.append(f"| **Source completeness** | {source_completeness} |")
    lines.append("")

    if summary:
        lines.append(summary)
        lines.append("")

    # ----------------------------------------------- Why This Candidate Surfaced
    lines.append("## Why This Candidate Surfaced")
    lines.append("")
    flags = pipeline_flags or meta.get("pipeline_flags") or []
    if flags:
        lines.append(
            "This candidate was selected by the upstream anomaly pipeline based on "
            "the following flags:"
        )
        lines.append("")
        for flag in flags:
            lines.append(f"- {flag}")
    elif grade_basis:
        lines.append(
            "This candidate surfaced based on the following public-source findings "
            "during the corroboration pass:"
        )
        lines.append("")
        for basis in grade_basis:
            lines.append(f"- {basis}")
    else:
        lines.append(
            "No upstream pipeline flags were provided. The entity was reviewed as part of "
            "a standard public-source corroboration pass."
        )
    lines.append("")

    # ---------------------------------------- What Public Records Corroborate
    lines.append("## What Public Records Corroborate")
    lines.append("")
    corroborates = _what_corroborates(evidence_items)
    if corroborates:
        for item in corroborates:
            lines.append(f"- {item}")
    else:
        lines.append(
            "*No public-source findings with unresolved grade ≥ 2 were identified across "
            "checked sources. Absence of public evidence is not proof of innocence — "
            "non-public agency records may contain relevant information.*"
        )
    lines.append("")

    # ----------------------------------------- What Public Records Explain Away
    lines.append("## What Public Records Explain Away")
    lines.append("")
    explains = _what_explains_away(evidence_items)
    if explains:
        for item in explains:
            lines.append(f"- {item}")
    else:
        lines.append(
            "*No public-source findings were identified that reduce concern. "
            "This does not independently increase risk — it means no downgrading "
            "context was found in checked public records.*"
        )
    lines.append("")

    # ---------------------------------------------------- What Remains Unresolved
    lines.append("## What Remains Unresolved")
    lines.append("")
    unresolved = _build_unresolved_questions(evidence_items, incomplete, grade)
    for q in unresolved:
        lines.append(f"- {q}")
    lines.append("")

    # --------------------------------- What Would Require Non-Public Agency Data
    lines.append("## What Would Require Non-Public Agency Data")
    lines.append("")
    lines.append(
        "The following types of records are not publicly available and would require "
        "agency-internal access to fully evaluate this entity:"
    )
    lines.append("")
    for item in [
        "Invoices and payment vouchers",
        "Technical proposals and past-performance records",
        "Contracting officer notes and source selection documentation",
        "Sole-source justification files (J&A documents)",
        "Internal communications regarding the award or delivery",
        "Certification documents (size, 8(a), HUBZone, SDVOSB, WOSB, etc.)",
        "Subcontract and teaming agreement records",
        "Delivery/task order documentation",
        "Site visit or inspection reports",
        "Financial disclosure or bonding records (if applicable)",
    ]:
        lines.append(f"- {item}")
    lines.append("")

    # ------------------------------------------------ Source-by-Source Findings
    lines.append("## Source-by-Source Findings")
    lines.append("")

    _STATUS_EMOJI = {
        "checked_found": "✅",
        "checked_not_found": "⬜",
        "skipped_no_query": "⬛",
        "skipped_missing_api_key": "⚠️",
        "checked_api_error": "❌",
        "skipped_network_disabled": "🚫",
        "skipped_source_disabled": "⬛",
        "not_applicable": "—",
        # backwards-compat aliases
        "found": "✅",
        "not_found": "⬜",
        "not_checked": "⬛",
    }

    for source in _SOURCE_ORDER:
        if source not in all_statuses:
            continue

        status = all_statuses[source]
        display = _SOURCE_DISPLAY_NAMES.get(source, source)
        emoji = _STATUS_EMOJI.get(status, "❓")

        lines.append(f"### {display}")
        lines.append("")
        lines.append(f"**Status:** {emoji} `{status}`")
        lines.append("")

        if source in source_errors:
            lines.append(f"**Error:** {source_errors[source]}")
            lines.append("")

        src_evidence = [e for e in evidence_items if e.get("source") == source]

        if src_evidence:
            for item in src_evidence:
                item_grade = item.get("grade", 0)
                match_type = item.get("match_type", "")
                match_confidence = item.get("match_confidence", "unknown")
                source_status = item.get("source_status", "")
                finding = item.get("finding", "")
                downgrade = item.get("downgrade_reason")
                expl = item.get("public_explanation")
                url = item.get("source_url", "")
                retrieved = item.get("source_retrieved_at", "")
                finding_type = item.get("finding_type", "")
                endpoint = item.get("endpoint_or_method", "")

                lines.append(
                    f"**Finding** (Grade {item_grade}/5 · match type: `{match_type}` · "
                    f"confidence: `{match_confidence}`):"
                )
                lines.append("")
                lines.append(f"> {finding}")
                lines.append("")
                if downgrade:
                    lines.append(f"*Downgrade reason:* {downgrade}")
                    lines.append("")
                if expl:
                    lines.append(f"*Public explanation:* {expl}")
                    lines.append("")
                if url:
                    lines.append(f"*Source URL:* {url}")
                    lines.append("")
                if retrieved:
                    lines.append(f"*Retrieved:* {retrieved}")
                    lines.append("")
                if source_status:
                    lines.append(f"*Source status:* `{source_status}`")
                    lines.append("")
                if finding_type:
                    lines.append(f"*Finding type:* `{finding_type}`")
                    lines.append("")
                if endpoint:
                    lines.append(f"*Endpoint:* `{endpoint}`")
                    lines.append("")

        elif status in ("checked_not_found", "not_found"):
            lines.append(
                f"No records matching this entity were identified in {display}."
            )
            lines.append("")
        elif status == "skipped_missing_api_key":
            lines.append(
                f"**{display} was not checked** — required API key is absent. "
                "This is an **incomplete source**; risk may be understated."
            )
            lines.append("")
        elif status == "checked_api_error":
            lines.append(
                f"**{display} returned an API error** — this source could not be checked. "
                "This is an **incomplete source**; risk may be understated."
            )
            lines.append("")
        elif status == "skipped_network_disabled":
            lines.append(
                f"**{display} was not checked** — network access is disabled "
                "(`CORROBORATION_NETWORK_DISABLED=1`). "
                "This is an **incomplete source**; risk may be understated."
            )
            lines.append("")
        elif status in ("skipped_no_query", "not_checked"):
            lines.append(
                f"{display} was not checked (insufficient identifying information provided, "
                "e.g. no NAICS code for SBA size check)."
            )
            lines.append("")

    # ------------------------------------------------------- Evidence Table
    lines.append("## Evidence Table")
    lines.append("")

    if evidence_items:
        lines.append(
            "| # | Source | Grade | Match Type | Confidence | Source Status | "
            "Finding (truncated to 120 chars) | Source URL | Retrieved |"
        )
        lines.append("|---|---|---|---|---|---|---|---|---|")
        for i, item in enumerate(evidence_items, 1):
            src_disp = _SOURCE_DISPLAY_NAMES.get(
                item.get("source", ""), item.get("source", "")
            )
            g = item.get("grade", 0)
            match_type = item.get("match_type", "")
            confidence = item.get("match_confidence", "unknown")
            source_status = item.get("source_status", "—")
            raw_finding = item.get("finding", "")
            finding = raw_finding[:120].replace("|", "\\|")
            if len(raw_finding) > 120:
                finding += "…"
            url = item.get("source_url") or "—"
            retrieved = item.get("source_retrieved_at") or "—"
            lines.append(
                f"| {i} | {src_disp} | {g}/5 | `{match_type}` | `{confidence}` | "
                f"`{source_status}` | {finding} | {url} | {retrieved} |"
            )
    else:
        lines.append(
            "*No evidence items were returned across checked sources. "
            "This does not rule out risk — non-public records were not checked.*"
        )
    lines.append("")

    # ------------------------------------------- Innocent Explanations to Test
    lines.append("## Innocent Explanations to Test")
    lines.append("")
    lines.append(
        "The following legitimate explanations should be ruled out before escalating "
        "this review. None of these should be assumed without verification:"
    )
    lines.append("")
    for expl in _build_innocent_explanations(meta, evidence_items):
        lines.append(f"- {expl}")
    lines.append("")

    # ------------------------------------------------- Recommended Next Step
    lines.append("## Recommended Next Step")
    lines.append("")
    lines.append(f"**`{recommended_next_step}`**")
    lines.append("")
    desc = _NEXT_STEP_DESCRIPTIONS.get(recommended_next_step, "")
    if desc:
        lines.append(desc)
        lines.append("")

    # ------------------------------------------------------- Legal/Safety Note
    lines.append("## Legal/Safety Note")
    lines.append("")
    lines.append(f"> {_LEGAL_NOTE}")
    lines.append("")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Markdown summary report renderer (multi-entity)
# ---------------------------------------------------------------------------


def render_markdown_summary_report(
    results_list: List[Dict[str, Any]],
    run_label: Optional[str] = None,
    prime_file_note: Optional[str] = None,
) -> str:
    """
    Render a multi-entity summary Markdown report.

    Sections (all required):
      Executive summary · Source coverage table · Top candidates by evidence grade
      Counts by recommended label · Counts by recommended next step
      Incomplete-source warnings · Prime-data completeness note (if applicable)
      Productization note · Absence-of-evidence warning
    """
    now_ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    run_label = run_label or f"Batch run — {now_ts}"

    lines: List[str] = []

    # ------------------------------------------------------------------ Title
    lines.append("# Public Corroboration Engine — Batch Summary Report")
    lines.append("")
    lines.append(f"*{run_label}*  ")
    lines.append(f"*Generated: {now_ts}*")
    lines.append("")

    lines.append("> **DISCLAIMER:** This report contains public-source risk indicators only.")
    lines.append(
        "> It does NOT constitute a determination of fraud, ineligibility, or wrongdoing."
    )
    lines.append(
        "> All findings require review by a qualified contracting officer, legal counsel,"
    )
    lines.append("> or OIG investigator before any adverse action is taken.")
    lines.append("")

    # ------------------------------------------- Derive per-entity summaries
    entity_summaries: List[Dict[str, Any]] = []
    label_counts: Dict[str, int] = {}
    step_counts: Dict[str, int] = {}
    entity_incomplete_count = 0
    all_source_status_counts: Dict[str, Dict[str, int]] = {}
    all_incomplete_source_counts: Dict[str, int] = {}

    for result in results_list:
        meta = result.get("run_metadata", {})
        composite = result.get("composite_score", {})
        grade = composite.get("composite_grade", 0)
        incomplete = composite.get("incomplete_sources", [])
        evidence_items = composite.get("evidence_items", [])
        all_statuses = composite.get("all_source_statuses", {})

        label = _derive_recommended_label(grade)
        next_step = _derive_recommended_next_step(grade, incomplete, evidence_items)
        confidence = _derive_analyst_confidence(grade, incomplete, all_statuses)

        label_counts[label] = label_counts.get(label, 0) + 1
        step_counts[next_step] = step_counts.get(next_step, 0) + 1

        if incomplete:
            entity_incomplete_count += 1
        for src in incomplete:
            all_incomplete_source_counts[src] = all_incomplete_source_counts.get(src, 0) + 1

        for src, status in all_statuses.items():
            if src not in all_source_status_counts:
                all_source_status_counts[src] = {}
            bucket = all_source_status_counts[src]
            bucket[status] = bucket.get(status, 0) + 1

        entity_summaries.append({
            "name": meta.get("entity_name", "UNKNOWN"),
            "uei": meta.get("uei") or "—",
            "grade": grade,
            "label": label,
            "next_step": next_step,
            "confidence": confidence,
            "incomplete": incomplete,
            "evidence_count": composite.get("evidence_count", 0),
        })

    entity_summaries.sort(key=lambda x: x["grade"], reverse=True)
    total = len(entity_summaries)

    # -------------------------------------------------- Executive Summary
    lines.append("## Executive Summary")
    lines.append("")
    lines.append(f"- **Total entities reviewed:** {total}")
    if entity_summaries:
        avg_grade = sum(e["grade"] for e in entity_summaries) / total
        max_grade = max(e["grade"] for e in entity_summaries)
        high_risk = sum(1 for e in entity_summaries if e["grade"] >= 3)
        lines.append(
            f"- **Entities with grade ≥ 3 (strong or very strong indicator):** {high_risk}"
        )
        lines.append(f"- **Highest composite grade:** {max_grade}/5")
        lines.append(f"- **Average composite grade:** {avg_grade:.1f}/5")
        lines.append(
            f"- **Entities with incomplete source coverage:** {entity_incomplete_count}"
        )
    lines.append("")

    # -------------------------------------------------- Source Coverage Table
    lines.append("## Source Coverage")
    lines.append("")
    lines.append(
        "Coverage across all reviewed entities. "
        "Sources marked *skipped* or *error* are incomplete and may understate risk."
    )
    lines.append("")
    lines.append(
        "| Source | ✅ Found | ⬜ Not Found | ⬛ Not Checked | ⚠️ Skipped (no key) | "
        "❌ API Error | 🚫 Network Disabled |"
    )
    lines.append("|---|---|---|---|---|---|---|")
    for source in _SOURCE_ORDER:
        if source not in all_source_status_counts:
            continue
        statuses = all_source_status_counts[source]
        display = _SOURCE_DISPLAY_NAMES.get(source, source)
        found = statuses.get("checked_found", 0) + statuses.get("found", 0)
        not_found = statuses.get("checked_not_found", 0) + statuses.get("not_found", 0)
        not_checked = (
            statuses.get("skipped_no_query", 0) + statuses.get("not_checked", 0)
            + statuses.get("skipped_source_disabled", 0) + statuses.get("not_applicable", 0)
        )
        lines.append(
            f"| {display} "
            f"| {found} "
            f"| {not_found} "
            f"| {not_checked} "
            f"| {statuses.get('skipped_missing_api_key', 0)} "
            f"| {statuses.get('checked_api_error', 0)} "
            f"| {statuses.get('skipped_network_disabled', 0)} |"
        )
    lines.append("")

    # --------------------------------------- Top Candidates by Evidence Grade
    lines.append("## Top Candidates by Public Evidence Grade")
    lines.append("")
    if entity_summaries:
        lines.append(
            "| Rank | Entity | UEI | Grade | Label | Next Step | Evidence Items | Source Coverage |"
        )
        lines.append("|---|---|---|---|---|---|---|---|")
        for i, e in enumerate(entity_summaries[:25], 1):
            cov = (
                f"⚠️ {len(e['incomplete'])} source(s) incomplete"
                if e["incomplete"]
                else "✅ Complete"
            )
            lines.append(
                f"| {i} | {e['name']} | `{e['uei']}` | **{e['grade']}/5** | "
                f"`{e['label']}` | `{e['next_step']}` | {e['evidence_count']} | {cov} |"
            )
    else:
        lines.append("*No entities were reviewed.*")
    lines.append("")

    # --------------------------------------- Counts by Recommended Label
    lines.append("## Counts by Recommended Label")
    lines.append("")
    lines.append("| Label | Count |")
    lines.append("|---|---|")
    for label, count in sorted(label_counts.items(), key=lambda x: -x[1]):
        lines.append(f"| `{label}` | {count} |")
    lines.append("")

    # --------------------------------------- Counts by Recommended Next Step
    lines.append("## Counts by Recommended Next Step")
    lines.append("")
    lines.append("| Next Step | Count |")
    lines.append("|---|---|")
    for step, count in sorted(step_counts.items(), key=lambda x: -x[1]):
        lines.append(f"| `{step}` | {count} |")
    lines.append("")

    # --------------------------------------------- Incomplete-source warnings
    if all_incomplete_source_counts:
        lines.append("## Incomplete Source Warnings")
        lines.append("")
        lines.append(
            "⚠️ The following sources had incomplete coverage for one or more entities. "
            "Composite grades for affected entities may understate actual risk:"
        )
        lines.append("")
        lines.append("| Source | Entities Affected |")
        lines.append("|---|---|")
        for src, count in sorted(all_incomplete_source_counts.items(), key=lambda x: -x[1]):
            display = _SOURCE_DISPLAY_NAMES.get(src, src)
            lines.append(f"| {display} | {count} |")
        lines.append("")

    # --------------------------------------- Prime data completeness caveat
    if prime_file_note:
        lines.append("## Prime Data Completeness Note")
        lines.append("")
        lines.append(f"> ⚠️ **{prime_file_note}**")
        lines.append("")
        lines.append(
            "USASpending prime award data is delivered in multiple annual files "
            "(e.g., `FY2023_All_Contracts_Full_20231231_1.csv` … `_3.csv`). "
            "If only a subset of files was ingested into the upstream pipeline, "
            "the entity's award history may be materially incomplete and this report "
            "may understate or overstate anomalies relative to the full award population. "
            "Confirm that the full file set was processed before acting on these findings."
        )
        lines.append("")

    # --------------------------------------------------- Productization note
    lines.append("## Productization Note")
    lines.append("")
    lines.append(
        "This report is produced by the **Public Corroboration Engine**, "
        "designed to support DHS/OIG procurement-risk review workflows. "
        "It converts raw procurement anomaly flags into defensible review packets. "
        "It does not replace investigator judgment or legal review."
    )
    lines.append("")
    lines.append("**Recommended integration points:**")
    lines.append("")
    for point in [
        "Pre-award review queues (contracting officer triage)",
        "Post-payment anomaly review (OIG/IG-level triage)",
        "Bid protest risk screening",
        "Debarment/exclusion overlap monitoring",
        "Small-business set-aside compliance screening",
    ]:
        lines.append(f"- {point}")
    lines.append("")

    # -------------------------------- Absence-of-evidence warning (required)
    lines.append("## Important: Absence of Public Evidence Is Not Proof of Innocence")
    lines.append("")
    lines.append(
        "> ⚠️ A grade of 0 or a `no_public_indicator` label means that no relevant "
        "> public-source evidence was identified across the checked sources. "
        "> **It does not mean the entity is compliant or cleared.** "
        "> Non-public agency records (invoices, proposals, contracting officer notes, "
        "> certification documents) may contain significant evidence not captured by "
        "> any public database. A complete risk review requires both public and "
        "> non-public record access."
    )
    lines.append("")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Plain-text report (unchanged from original — kept for backward compatibility)
# ---------------------------------------------------------------------------


def render_text_report(result: Dict[str, Any]) -> str:
    """
    Produce a plain-text report suitable for terminal output or inclusion
    in a PDF/Word document.
    """
    meta = result.get("run_metadata", {})
    composite = result.get("composite_score", {})

    entity = meta.get("entity_name", "UNKNOWN ENTITY")
    uei = meta.get("uei") or "—"
    cage = meta.get("cage") or "—"
    naics = meta.get("naics") or "—"
    run_ts = meta.get("run_timestamp", "")
    grade = composite.get("composite_grade", 0)
    incomplete = composite.get("incomplete_sources", [])
    summary = composite.get("summary", "")
    evidence_items = composite.get("evidence_items", [])
    grade_basis = composite.get("grade_basis", [])
    all_statuses = composite.get("all_source_statuses", {})

    border_char = _GRADE_BORDER.get(grade, "─")
    lines: List[str] = []

    # Header
    lines.append(_hr(border_char))
    lines.append("  PUBLIC CORROBORATION ENGINE — PROCUREMENT RISK REVIEW")
    lines.append(_hr(border_char))
    lines.append(f"  Entity:        {entity}")
    lines.append(f"  UEI:           {uei}")
    lines.append(f"  CAGE:          {cage}")
    lines.append(f"  NAICS:         {naics}")
    lines.append(
        f"  Award period:  {meta.get('award_start', '—')} to {meta.get('award_end', '—')}"
    )
    lines.append(f"  Run timestamp: {run_ts}")
    lines.append(f"  Sources run:   {', '.join(meta.get('sources_requested', []))}")
    lines.append(_hr())

    lines.append("")
    lines.append(_wrap(_DISCLAIMER, indent="  "))
    lines.append("")
    lines.append(_hr())

    # Composite grade
    lines.append("")
    lines.append(_grade_block(grade))
    lines.append("")
    if summary:
        lines.append(_wrap(summary, indent="  "))
    lines.append("")

    # Grade basis
    if grade_basis:
        lines.append("  GRADE DRIVERS:")
        for basis in grade_basis:
            lines.append(_wrap(f"• {basis}", indent="    "))
    lines.append("")

    # Source coverage table
    lines.append(_hr("─"))
    lines.append("  SOURCE COVERAGE")
    lines.append(_hr("─"))
    for source, status in sorted(all_statuses.items()):
        flag = ""
        if source in incomplete:
            flag = "  ⚠ INCOMPLETE"
        elif status in ("checked_found", "found"):
            flag = "  ✓ FOUND"
        elif status in ("checked_not_found", "not_found"):
            flag = "  — NOT FOUND"
        elif status == "skipped_missing_api_key":
            flag = "  ✗ SKIPPED (no API key)"
        elif status == "checked_api_error":
            flag = "  ✗ API ERROR"
        elif status == "skipped_network_disabled":
            flag = "  ✗ NETWORK DISABLED"
        elif status in ("skipped_no_query", "not_checked"):
            flag = "  — NOT CHECKED"
        lines.append(f"    {source:<22} {status:<30}{flag}")

    if incomplete:
        lines.append("")
        lines.append(
            _wrap(
                f"WARNING: {len(incomplete)} source(s) could not be fully checked: "
                f"{', '.join(sorted(incomplete))}. "
                "The composite grade above reflects only the sources that were successfully "
                "checked. A complete risk review requires resolving these source gaps.",
                indent="  ",
            )
        )
    lines.append("")

    # Evidence items
    if evidence_items:
        lines.append(_hr("─"))
        lines.append(
            f"  EVIDENCE ITEMS ({len(evidence_items)} total, sorted by grade descending)"
        )
        lines.append(_hr("─"))
        for i, item in enumerate(evidence_items, 1):
            g = item.get("grade", 0)
            src = item.get("source", "")
            mtype = item.get("match_type", "")
            finding = item.get("finding", "")
            url = item.get("source_url", "")
            retrieved = item.get("source_retrieved_at", "")
            downgrade = item.get("downgrade_reason")
            expl = item.get("public_explanation")

            lines.append("")
            lines.append(
                f"  [{i}] Grade {g}/5  |  Source: {src}  |  Match: {mtype}"
            )
            lines.append(f"      Retrieved: {retrieved}")
            lines.append(f"      URL: {url}")
            lines.append("")
            lines.append(_wrap(finding, indent="      "))
            if downgrade:
                lines.append("")
                lines.append(_wrap(f"DOWNGRADE REASON: {downgrade}", indent="      "))
            if expl:
                lines.append("")
                lines.append(_wrap(f"PUBLIC EXPLANATION: {expl}", indent="      "))
    else:
        lines.append(_hr("─"))
        lines.append("  No evidence items returned across checked sources.")

    # Recommended next step (added to text report for completeness)
    lines.append("")
    lines.append(_hr("─"))
    recommended_next_step = _derive_recommended_next_step(grade, incomplete, evidence_items)
    recommended_label = _derive_recommended_label(grade)
    lines.append(f"  RECOMMENDED LABEL:     {recommended_label}")
    lines.append(f"  RECOMMENDED NEXT STEP: {recommended_next_step}")
    desc = _NEXT_STEP_DESCRIPTIONS.get(recommended_next_step, "")
    if desc:
        lines.append("")
        lines.append(_wrap(desc, indent="  "))
    lines.append("")

    lines.append(_hr(border_char))
    lines.append(f"  END OF PUBLIC CORROBORATION REPORT — {entity}")
    lines.append(_hr(border_char))
    lines.append("")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# JSON report (unchanged from original)
# ---------------------------------------------------------------------------


def render_json_report(result: Dict[str, Any]) -> str:
    """
    Return a pretty-printed JSON string.  The structure is deterministic
    (sorted keys) for reproducibility and diffing.
    """
    return json.dumps(result, indent=2, sort_keys=True, default=str)
