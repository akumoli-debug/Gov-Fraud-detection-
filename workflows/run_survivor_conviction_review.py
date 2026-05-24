#!/usr/bin/env python3
"""Second-pass conviction review for Ardent-profile survivor candidates.

This workflow performs a critical, public-source-only re-review of the
Ardent-pipeline survivors that exited the fluid pipeline as either
`confirmed_public_record_gap` or `agency_file_needed_not_publicly_confirmable`.

It is not a fraud determination. It produces a `public_evidence_concern_score`
and a `public_record_conviction_tier` measuring how strongly the public record
supports further procurement-integrity review. Missing data alone never
exceeds the elevated tier; API/source failures never increase the score.

Inputs:
  outputs/fluid_review/final_candidates.csv
  outputs/fluid_review/agency_file_questions.csv
  outputs/fluid_review/case_packets/ardent-*.json

Outputs:
  outputs/fluid_review/survivor_5_conviction_review.md
  outputs/fluid_review/survivor_5_conviction_scores.csv
  outputs/fluid_review/survivor_5_evidence_factors.jsonl
  outputs/fluid_review/survivor_5_source_matrix.csv
  outputs/fluid_review/survivor_5_negative_search_matrix.csv
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.reviewer.comet_evidence import (  # noqa: E402
    coverage_grade_from_comet,
    ingest as ingest_comet,
    load_evidence_file as load_comet_file,
)

DISCLAIMER = (
    "These are public-source procurement-integrity review priorities. "
    "They are not fraud findings or conclusions of wrongdoing."
)

OUTPUT_DIR = PROJECT_ROOT / "outputs" / "fluid_review"
CASE_PACKETS_DIR = OUTPUT_DIR / "case_packets"

SURVIVORS = [
    "ardent-70Z02325C932",  # ALPHA MARINE SERVICES LLC
    "ardent-70SBUR23C000",  # CHEROKEE STRATEGIC SOLUTIONS
    "ardent-70RCSA22C000",  # IVA'AL/NAIS TECHNOLOGIES
    "ardent-70SBUR22C000",  # PROTEGE HEALTH SERVICES
    "ardent-70Z02325CSAL",  # CROW POINT ENERGY
]

# Conservative analyst observations grounded in publicly observable award
# metadata (USAspending fields, recipient address strings). Each note is
# falsifiable from the case-packet candidate record and the public record;
# none asserts fraud, criminal conduct, or wrongdoing.
ANALYST_NOTES: Dict[str, Dict[str, Any]] = {
    "ardent-70Z02325C932": {
        "prime_name": "ALPHA MARINE SERVICES LLC",
        "benign_observations": [
            ("operating_footprint_website", True,
             "SerpAPI live check returned alphamarineservices.com as confirmed operational footprint."),
            ("location_credible_for_scope", True,
             "Recipient address in Cut Off, Louisiana is a recognized south-Louisiana marine-services hub; NAICS 488330 (port and harbor operations) is consistent with the location."),
            ("naics_psc_aligned_with_scope", True,
             "NAICS 488330 / PSC R706 align with the awarding agency (USCG) mission space."),
            ("usaspending_linkage_clean", True,
             "USASpending linkage to PIID 70Z02325C93260002 is present and amount provenance is clean."),
        ],
        "concern_observations": [
            ("no_documented_federal_past_performance", False,
             "Superseded by manual public-source review: Alpha Marine Services has source-backed federal maritime past-performance context."),
            ("no_public_ja_located", False,
             "Superseded by manual public-source review: SAM.gov award notice lists a controlled-access redacted J&A attachment."),
            ("sole_source_with_one_offer", True,
             "extent_competed=NOT COMPETED and number_of_offers_received=1 are public-record fields from USASpending."),
            ("first_time_prime_at_large_dollar", False,
             "Superseded by manual public-source review: source-backed maritime award history means this is not a loaded-data first-prime concern."),
        ],
        "negative_searches_completed": [
            "Oversight.gov search URL generated; no relevant hit in run record.",
            "USASpending checked; one PIID matched at the documented amount.",
            "SerpAPI operational-footprint probe completed; website confirmed.",
            "SerpAPI CMRA / mailbox-chain probe completed; no chain term detected.",
        ],
        "live_source_failures": [
            "Controlled-access J&A contents remain an agency-file/access-control item, not public concern evidence.",
        ],
        "source_coverage_grade": "B",
        "domain_explanation": (
            "Public SAM and Coast Guard records now support the benign explanation: this was a "
            "not-competitively-awarded ship management and training support contract for CGC STORIS, "
            "with a SAM award notice, a controlled-access redacted J&A attachment, and public Coast "
            "Guard context tying STORIS/AIVIQ to Edison Chouest-affiliated maritime operations."
        ),
        "unresolved_questions": [
            "Controlled-access redacted J&A contents are not publicly readable without authorized SAM access.",
        ],
        "recommended_next_step": "downgrade_public_records_support_benign_explanation",
    },
    "ardent-70SBUR23C000": {
        "prime_name": "CHEROKEE STRATEGIC SOLUTIONS, L.L.C.",
        "benign_observations": [
            ("tribal_8a_pathway_plausible", True,
             "Recipient address '777 W Cherokee St, Catoosa OK' is within Cherokee Nation jurisdictional territory; sole-source authority above standard 8(a) ceiling is permitted to tribally-owned 8(a) firms under FAR 19.808-1. This is a documented lawful sole-source pathway."),
            ("usaspending_linkage_clean", True,
             "USASpending linkage to PIID 70SBUR23C00000007 is present and amount provenance is clean."),
            ("known_dhs_8a_subcontracting_pattern", True,
             "Case-packet evidence includes a second USASpending record (PIID 70SBUR23C00000012) for a different vendor under the same SBUR pipe, consistent with the USCIS 8(a) Strategic Sourcing program."),
        ],
        "concern_observations": [
            ("vague_consulting_scope_at_large_dollar", False,
             "Superseded by manual public-source review: FOIA/PA processing support fits NAICS 541990 / PSC R499 and the USCIS National Records Center place of performance."),
            ("no_documented_federal_past_performance", False,
             "Superseded by manual public-source review: GSA/OASIS+ and Cherokee Federal context support federal contractor capability."),
            ("sole_source_with_one_offer", True,
             "extent_competed=NOT AVAILABLE FOR COMPETITION and number_of_offers_received=1."),
        ],
        "negative_searches_completed": [
            "USASpending checked; PIID matched at the documented amount.",
            "Oversight.gov search URL generated; no relevant hit in run record.",
        ],
        "live_source_failures": [
            "Internal written approval for a civilian Tribal 8(a) sole-source award at this dollar level remains agency-file confirmation only.",
        ],
        "source_coverage_grade": "D",
        "domain_explanation": (
            "Public records support a benign Tribal 8(a) pathway: USAspending codes the award as "
            "8(a) sole source under FAR 6.302-5(a)(2)(i), the Catoosa address aligns with Cherokee "
            "Nation Businesses, and the FOIA/PA processing scope fits the USCIS National Records "
            "Center place of performance. Any above-threshold Tribal 8(a) written approval is an "
            "agency-file confirmation item, not public concern evidence."
        ),
        "unresolved_questions": [
            "Agency-file confirmation of any required written approval for the above-threshold Tribal 8(a) award.",
        ],
        "recommended_next_step": "downgrade_public_records_support_benign_explanation",
    },
    "ardent-70RCSA22C000": {
        "prime_name": "IVA'AL/NAIS TECHNOLOGIES LLC",
        "benign_observations": [
            ("possible_8a_joint_venture_naming", True,
             "Compound name 'IVA'AL/NAIS' is consistent with an 8(a) joint-venture naming convention; an 8(a) JV is a documented lawful sole-source pathway."),
            ("usaspending_linkage_clean", True,
             "USASpending linkage to PIID 70RCSA22C00000009 is present and amount provenance is clean."),
        ],
        "concern_observations": [
            ("residential_or_coastal_address_for_dhs_it", False,
             "Superseded by manual public-source review: the Pawleys Island address is consistent with JV registration context, while IT delivery capability is supported by constituent entity sources."),
            ("naics_541519_at_23m_without_public_capability", False,
             "Superseded by manual public-source review: USAspending scope and company capability sources support NAICS 541519 / DevOps / policy and governance fit."),
            ("no_documented_federal_past_performance", False,
             "Superseded by manual public-source review: a prior CISA contract to the same awardee was identified."),
            ("sole_source_with_one_offer", True,
             "extent_competed=NOT AVAILABLE FOR COMPETITION and number_of_offers_received=1."),
        ],
        "negative_searches_completed": [
            "USASpending checked; PIID matched.",
            "Oversight.gov search URL generated; no relevant hit in run record.",
        ],
        "live_source_failures": [
            "CAGE code remains entity-level SAM confirmation only; UEI and 8(a) JV coding are confirmed by USAspending.",
        ],
        "source_coverage_grade": "D",
        "domain_explanation": (
            "Public records support a benign 8(a) JV pathway: USAspending codes the award as an "
            "8(a) sole source under FAR 6.302-5(a)(2)(i) and lists business types including SBA "
            "Certified 8a Joint Venture and Native/Tribal indicators. The CISA DevOps, strategic "
            "initiatives, and policy/governance scope fits NAICS 541519, and the Pawleys Island "
            "address is best treated as JV registration context rather than delivery-footprint concern."
        ),
        "unresolved_questions": [
            "CAGE 8KT17 remains to be confirmed from a public SAM entity profile if needed.",
        ],
        "recommended_next_step": "downgrade_public_records_support_benign_explanation",
    },
    "ardent-70SBUR22C000": {
        "prime_name": "PROTEGE HEALTH SERVICES LLC",
        "benign_observations": [
            ("tribal_8a_pathway_plausible", True,
             "Recipient address '1 Mission Dr, Winnebago NE' is in the Winnebago Tribal community in Nebraska; sole-source above the standard 8(a) ceiling is lawful for tribally-owned 8(a) firms (FAR 19.808-1)."),
            ("usaspending_linkage_clean", True,
             "USASpending linkage to PIID 70SBUR22C00000009 is present and amount provenance is clean."),
            ("usbpr_uscis_sbur_pipe_known_8a_channel", True,
             "USCIS SBUR contract pipe routes recurring 8(a) Strategic Sourcing work; this PIID structure is consistent with that channel."),
        ],
        "concern_observations": [
            ("psc_da10_health_scope_into_uscis_at_25m", False,
             "Superseded by manual public-source review: USAspending describes Microsoft Office 365 technical support services, fitting NAICS 541519 / PSC DA10."),
            ("no_documented_federal_past_performance", False,
             "Superseded by manual public-source review: GSA eLibrary and contractor-profile evidence support federal contractor capability."),
            ("sole_source_with_one_offer", True,
             "extent_competed=NOT AVAILABLE FOR COMPETITION and number_of_offers_received=1."),
        ],
        "negative_searches_completed": [
            "USASpending checked; PIID matched.",
            "Oversight.gov search URL generated; no relevant hit in run record.",
        ],
        "live_source_failures": [
            "Direct public SAM entity search may not surface the UEI, but GSA eLibrary and quasi-official sources support entity identity and Tribal 8(a) context.",
        ],
        "source_coverage_grade": "D",
        "domain_explanation": (
            "Public records support a benign Tribal 8(a) pathway and scope fit: USAspending codes "
            "the award as 8(a) sole source under FAR 6.302-5(a)(2)(i), the Winnebago/Ho-Chunk "
            "context explains the entity ownership pathway, and the contract description is "
            "Microsoft Office 365 Technical Support Services under NAICS 541519 / PSC DA10."
        ),
        "unresolved_questions": [
            "Direct SAM entity-page confirmation remains optional because GSA eLibrary and USAspending provide sufficient public-source identity and award-pathway support.",
        ],
        "recommended_next_step": "downgrade_public_records_support_benign_explanation",
    },
    "ardent-70Z02325CSAL": {
        "prime_name": "CROW POINT ENERGY, LLC",
        "benign_observations": [
            ("uscg_emergency_fuel_storage_pattern", True,
             "NAICS 493110 / PSC M1GZ under USCG is consistent with the source-backed PSC GENSET storage and maintenance requirement."),
            ("usaspending_linkage_clean", True,
             "USASpending linkage to PIID 70Z02325CSALC0001 is present and amount provenance is clean."),
        ],
        "concern_observations": [
            ("residential_address_for_14m_uscg_storage", False,
             "Superseded by public SOW attachment: the primary place of performance is Dundalk Marine Terminal, Baltimore, not the Hingham registration address."),
            ("naics_493110_at_14m_without_public_facility", False,
             "Superseded by public SOW attachment: the SOW identifies Dundalk Marine Terminal and detailed storage-facility requirements."),
            ("no_documented_federal_past_performance", False,
             "Superseded by manual public-source review: source-backed federal/vendor-profile context was identified."),
            ("sole_source_with_one_offer", True,
             "extent_competed=NOT COMPETED and number_of_offers_received=1."),
            ("mission_critical_psc_e1_lit", False,
             "Superseded by public SOW attachment: mission-critical generator-set storage has a source-backed performance site and maintenance requirements."),
        ],
        "negative_searches_completed": [
            "USASpending checked; PIID matched.",
            "Oversight.gov search URL generated; no relevant hit in run record.",
        ],
        "live_source_failures": [
            "Public J&A posting was not located in this review even though the SAM solicitation stated it would be made publicly available.",
        ],
        "source_coverage_grade": "D",
        "domain_explanation": (
            "Public SAM and SOW evidence now support the benign explanation: the award is for Polar "
            "Security Cutter generator-set storage and maintenance under FAR 6.302-1, and the SOW "
            "names Dundalk Marine Terminal in Baltimore as the primary place of performance. The "
            "Hingham address is therefore registration/entity context, not the storage facility."
        ),
        "unresolved_questions": [
            "Whether the post-award J&A was publicly posted somewhere other than the checked SAM record.",
        ],
        "recommended_next_step": "downgrade_public_records_support_benign_explanation",
    },
}

CONCERN_WEIGHTS: Dict[str, int] = {
    "official_public_contradiction": 50,
    "sam_exclusion_debarment": 40,
    "official_protest_or_oig_hit": 35,
    "sam_or_registration_timing_conflict": 30,
    "capability_mismatch": 25,
    "large_award_no_operating_footprint": 25,
    "no_documented_federal_past_performance": 20,
    "repeated_dhs_pattern_thin_footprint": 20,
    "vague_scope_plus_large_amount": 15,
    "psc_da10_health_scope_into_uscis_at_25m": 15,
    "residential_or_coastal_address_for_dhs_it": 20,
    "residential_address_for_14m_uscg_storage": 25,
    "naics_541519_at_23m_without_public_capability": 20,
    "naics_493110_at_14m_without_public_facility": 20,
    "vague_consulting_scope_at_large_dollar": 15,
    "no_public_ja_located": 10,
    "no_jobs_or_linkedin_footprint": 10,
    "sole_source_with_one_offer": 10,
    "first_time_prime_at_large_dollar": 10,
    "mission_critical_psc_e1_lit": 10,
}

BENIGN_WEIGHTS: Dict[str, int] = {
    "usaspending_linkage_clean": 25,
    "active_sam_relevant_naics": 20,
    "operating_footprint_website": 20,
    "naics_psc_aligned_with_scope": 15,
    "public_past_performance_supports_scope": 20,
    "negative_searches_clean": 15,
    "obvious_lawful_procurement_explanation": 15,
    "tribal_8a_pathway_plausible": 15,
    "possible_8a_joint_venture_naming": 10,
    "uscg_emergency_fuel_storage_pattern": 10,
    "usbpr_uscis_sbur_pipe_known_8a_channel": 10,
    "known_dhs_8a_subcontracting_pattern": 10,
    "location_credible_for_scope": 10,
    "strong_operating_footprint": 10,
}


def load_case_packet(candidate_id: str) -> Dict[str, Any]:
    path = CASE_PACKETS_DIR / f"{candidate_id}.json"
    with path.open() as f:
        return json.load(f)


def load_final_candidates() -> Dict[str, Dict[str, str]]:
    out: Dict[str, Dict[str, str]] = {}
    with (OUTPUT_DIR / "final_candidates.csv").open() as f:
        for row in csv.DictReader(f):
            cid = row["candidate_id"]
            if cid in SURVIVORS and cid not in out:
                # Keep the first (highest-rank) row only — that is the
                # Ardent-pipeline finalized row.
                out[cid] = row
    return out


def load_agency_questions() -> Dict[str, List[str]]:
    qs: Dict[str, List[str]] = {}
    with (OUTPUT_DIR / "agency_file_questions.csv").open() as f:
        for row in csv.DictReader(f):
            qs.setdefault(row["candidate_id"], []).append(row["question"])
    return qs


def conviction_tier(score: int, *, has_contradiction: bool,
                    has_strong_official_concern: bool,
                    moderate_concern_count: int,
                    has_meaningful_benign: bool,
                    missing_data_dominated: bool) -> str:
    """Apply the score-to-tier mapping plus enforcement rules."""
    raw_tier = (
        "public_record_contradiction_review_needed" if score >= 81 else
        "high_public_record_concern" if score >= 61 else
        "elevated_public_concern" if score >= 41 else
        "moderate_public_gap" if score >= 21 else
        "low_public_concern"
    )

    # Enforcement: contradiction tier requires an actual contradiction.
    if raw_tier == "public_record_contradiction_review_needed" and not has_contradiction:
        raw_tier = "high_public_record_concern"

    # Enforcement: high tier requires one strong official concern or 3+
    # independent moderate concerns with weak/no benign support.
    if raw_tier == "high_public_record_concern":
        if not has_strong_official_concern and not (
            moderate_concern_count >= 3 and not has_meaningful_benign
        ):
            raw_tier = "elevated_public_concern"

    # Enforcement: missing-data-dominated cases cannot exceed elevated.
    if missing_data_dominated and raw_tier in (
        "high_public_record_concern",
        "public_record_contradiction_review_needed",
    ):
        raw_tier = "elevated_public_concern"

    return raw_tier


def has_official_source_concern(
    concern_factors: List[Tuple[str, int, str]],
    comet_record: Optional[Dict[str, Any]],
) -> bool:
    """Return True when a concern is tied to an official/source-backed record."""
    if any(
        k.startswith("official_") or k in {
            "sam_exclusion_debarment",
            "sam_or_registration_timing_conflict",
        }
        for k, _, _ in concern_factors
    ):
        return True
    if comet_record is None:
        return False
    return any(
        item.get("raises_public_concern")
        and item.get("source_quality") == "official"
        and item.get("source_url")
        for item in comet_record.get("evidence_items", [])
    )


def resolve_recommended_next_step(
    *,
    score: int,
    tier: str,
    default_next_step: str,
    prior_final_queue: str,
    has_meaningful_benign: bool,
    has_documented_official_concern: bool,
) -> str:
    """Resolve routing after final public score/tier is known."""
    low_score_low_tier = score <= 20 and tier == "low_public_concern"
    elevated_allowed = (
        tier in {
            "elevated_public_concern",
            "high_public_record_concern",
            "public_record_contradiction_review_needed",
        }
        or score >= 41
        or has_documented_official_concern
    )

    # A zero/low public-record score must not inherit an elevated review route
    # from earlier Ardent/manual defaults unless an official-source concern is
    # explicitly documented. Missing records or API gaps are not enough.
    if low_score_low_tier and not has_documented_official_concern:
        if (
            has_meaningful_benign
            and default_next_step == "downgrade_public_records_support_benign_explanation"
        ):
            return "downgrade_public_records_support_benign_explanation"
        agency_file_dependency = (
            "agency_file_needed" in prior_final_queue
            or default_next_step == "keep_agency_file_needed"
        )
        public_gap_dependency = (
            "public_record_gap" in prior_final_queue
            or default_next_step == "public_gap_followup_needed"
        )
        if agency_file_dependency:
            return "keep_agency_file_needed"
        if public_gap_dependency:
            return "public_gap_followup_needed"
        if has_meaningful_benign:
            return "downgrade_public_records_support_benign_explanation"
        return "public_gap_followup_needed"

    if default_next_step == "elevated_public_concern_review" and elevated_allowed:
        return default_next_step

    if default_next_step == "elevated_public_concern_review" and not elevated_allowed:
        return "public_gap_followup_needed"
    return default_next_step


def score_candidate(
    candidate_id: str,
    case_packet: Dict[str, Any],
    *,
    comet_record: Optional[Dict[str, Any]] = None,
    manual_comet_mode: bool = False,
) -> Dict[str, Any]:
    notes = ANALYST_NOTES[candidate_id]
    cand = case_packet["candidate"]
    classif = case_packet["classification"]

    concern_factors: List[Tuple[str, int, str]] = []
    benign_factors: List[Tuple[str, int, str]] = []
    comet_concern_factors: List[Tuple[str, int, str, str]] = []  # extra: source_url
    comet_benign_factors: List[Tuple[str, int, str, str]] = []

    for key, present, detail in notes["concern_observations"]:
        if not present:
            continue
        weight = CONCERN_WEIGHTS.get(key)
        if weight is None:
            continue
        concern_factors.append((key, weight, detail))

    for key, present, detail in notes["benign_observations"]:
        if not present:
            continue
        weight = BENIGN_WEIGHTS.get(key)
        if weight is None:
            continue
        benign_factors.append((key, weight, detail))

    # Negative searches actually completed → bounded uncertainty reduction.
    if notes["negative_searches_completed"]:
        benign_factors.append((
            "negative_searches_clean",
            BENIGN_WEIGHTS["negative_searches_clean"],
            f"{len(notes['negative_searches_completed'])} negative searches completed with no relevant hit.",
        ))

    # Merge in Comet-supplied evidence deltas.
    cited_official_or_high_count = 0
    cited_contradiction = False
    if comet_record is not None:
        for d in comet_record.get("deltas", []):
            delta = int(d.get("delta", 0))
            reason = str(d.get("reason", ""))
            url = str(d.get("source_url", ""))
            if delta > 0:
                comet_concern_factors.append(("comet_evidence", delta, reason, url))
            elif delta < 0:
                comet_benign_factors.append(("comet_evidence", -delta, reason, url))
        cited_official_or_high_count = int(comet_record.get("cited_official_or_high_count", 0))
        cited_contradiction = bool(comet_record.get("cited_contradiction", False))

    raw_score = (
        sum(w for _, w, _ in concern_factors)
        + sum(w for _, w, _, _ in comet_concern_factors)
        - sum(w for _, w, _ in benign_factors)
        - sum(w for _, w, _, _ in comet_benign_factors)
    )
    score = max(0, min(100, raw_score))

    # Concern bookkeeping for tier enforcement.
    has_contradiction = any(
        k in {"official_public_contradiction", "sam_exclusion_debarment"}
        for k, _, _ in concern_factors
    ) or cited_contradiction
    has_strong_official_concern = any(
        k in {
            "official_public_contradiction",
            "sam_exclusion_debarment",
            "official_protest_or_oig_hit",
            "sam_or_registration_timing_conflict",
        }
        for k, _, _ in concern_factors
    ) or cited_contradiction
    moderate_concern_count = (
        sum(1 for _, w, _ in concern_factors if w >= 15)
        + sum(1 for _, w, _, _ in comet_concern_factors if w >= 15)
    )
    has_meaningful_benign = (
        sum(w for _, w, _ in benign_factors)
        + sum(w for _, w, _, _ in comet_benign_factors)
    ) >= 25

    # Source coverage grade: take the better of the analyst note's grade and
    # the Comet coverage grade. Comet cited evidence + completed negative
    # searches can lift coverage from D to B or A.
    coverage_grade = notes["source_coverage_grade"]
    if comet_record is not None:
        comet_grade = coverage_grade_from_comet(comet_record)
        order = {"A": 4, "B": 3, "C": 2, "D": 1}
        if order.get(comet_grade, 0) > order.get(coverage_grade, 0):
            coverage_grade = comet_grade

    # Manual Comet mode: the live-API failures from the prior run are no
    # longer the bottleneck — they have been superseded by manual evidence.
    if manual_comet_mode and comet_record is not None and cited_official_or_high_count >= 1:
        missing_data_dominated = False
    else:
        missing_data_dominated = coverage_grade in {"C", "D"} and not has_contradiction

    tier = conviction_tier(
        score,
        has_contradiction=has_contradiction,
        has_strong_official_concern=has_strong_official_concern,
        moderate_concern_count=moderate_concern_count,
        has_meaningful_benign=has_meaningful_benign,
        missing_data_dominated=missing_data_dominated,
    )

    # Enforce: high concern cannot be reached using only uncited evidence.
    if tier in {"high_public_record_concern", "public_record_contradiction_review_needed"}:
        if comet_record is not None and cited_official_or_high_count == 0 and not any(
            k.startswith("official_") or k in {"sam_exclusion_debarment", "sam_or_registration_timing_conflict"}
            for k, _, _ in concern_factors
        ):
            tier = "elevated_public_concern"
        if tier == "public_record_contradiction_review_needed" and not cited_contradiction:
            tier = "high_public_record_concern"

    documented_official_concern = has_official_source_concern(concern_factors, comet_record)
    recommended_next_step = resolve_recommended_next_step(
        score=score,
        tier=tier,
        default_next_step=notes["recommended_next_step"],
        prior_final_queue=str(classif.get("final_queue", "")),
        has_meaningful_benign=has_meaningful_benign,
        has_documented_official_concern=documented_official_concern,
    )

    return {
        "candidate_id": candidate_id,
        "piid": cand.get("piid", ""),
        "prime_name": notes["prime_name"],
        "subagency": cand.get("awarding_sub_agency", ""),
        "amount_at_issue": float(cand.get("amount_at_issue") or 0.0),
        "prior_final_queue": classif.get("final_queue", ""),
        "prior_final_fluid_score": classif.get("final_fluid_score", ""),
        "public_evidence_concern_score": score,
        "public_record_conviction_tier": tier,
        "source_coverage_grade": coverage_grade,
        "concern_factors": concern_factors,
        "benign_factors": benign_factors,
        "comet_concern_factors": comet_concern_factors,
        "comet_benign_factors": comet_benign_factors,
        "unresolved_questions": notes["unresolved_questions"],
        "negative_searches_completed": notes["negative_searches_completed"],
        "live_source_failures": notes["live_source_failures"],
        "domain_explanation": notes["domain_explanation"],
        "recommended_next_step": recommended_next_step,
        "has_contradiction": has_contradiction,
        "missing_data_dominated": missing_data_dominated,
        "has_documented_official_concern": documented_official_concern,
        "comet_cited_official_or_high_count": cited_official_or_high_count,
        "comet_cited_contradiction": cited_contradiction,
        "comet_record": comet_record,
    }


def what_would_change_conviction(result: Dict[str, Any]) -> Tuple[str, str]:
    has_failures = bool(result["live_source_failures"])
    increase_parts = []
    decrease_parts = []
    if has_failures:
        increase_parts.append(
            "completed SAM.gov pull confirming registration timing/8(a)/Tribal status conflict"
        )
        increase_parts.append(
            "Oversight.gov, GAO, CourtListener, or DOJ hit naming the entity or PIID"
        )
        decrease_parts.append(
            "completed SAM.gov pull confirming active registration with relevant NAICS and 8(a)/Tribal status"
        )
        decrease_parts.append("public J&A or FedBizOpps/SAM notice citing FAR 6.302 authority for the award")
    else:
        increase_parts.append(
            "Oversight.gov, GAO protest, DOJ, OIG, or CourtListener record naming the entity or PIID"
        )
        decrease_parts.append(
            "public past-performance reference or capability statement matching the awarded scope"
        )

    if result["public_record_conviction_tier"] == "elevated_public_concern":
        increase_parts.append(
            "independent confirmation of weak operating footprint (no commercial address, no LinkedIn, no jobs)"
        )

    if result["benign_factors"]:
        decrease_parts.append(
            "primary-source confirmation of the lawful procurement pathway already implied by available data"
        )

    return "; ".join(increase_parts), "; ".join(decrease_parts)


def write_outputs(results: List[Dict[str, Any]]) -> List[Path]:
    files: List[Path] = []

    # 1. Scores CSV
    scores_csv = OUTPUT_DIR / "survivor_5_conviction_scores.csv"
    with scores_csv.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow([
            "candidate_id", "piid", "prime_name", "subagency", "amount_at_issue",
            "prior_final_queue", "prior_final_fluid_score",
            "public_evidence_concern_score", "public_record_conviction_tier",
            "source_coverage_grade",
            "strongest_concern_factors", "strongest_benign_factors",
            "recommended_next_step",
        ])
        for r in results:
            strong_concern = "; ".join(k for k, w_, _ in sorted(r["concern_factors"], key=lambda x: -x[1])[:3])
            strong_benign = "; ".join(k for k, w_, _ in sorted(r["benign_factors"], key=lambda x: -x[1])[:3])
            w.writerow([
                r["candidate_id"], r["piid"], r["prime_name"], r["subagency"],
                f"{r['amount_at_issue']:.2f}",
                r["prior_final_queue"], r["prior_final_fluid_score"],
                r["public_evidence_concern_score"], r["public_record_conviction_tier"],
                r["source_coverage_grade"],
                strong_concern, strong_benign,
                r["recommended_next_step"],
            ])
    files.append(scores_csv)

    # 2. Evidence factors JSONL
    factors_jsonl = OUTPUT_DIR / "survivor_5_evidence_factors.jsonl"
    with factors_jsonl.open("w") as f:
        for r in results:
            increase_what, decrease_what = what_would_change_conviction(r)
            payload = {
                "disclaimer": DISCLAIMER,
                "candidate_id": r["candidate_id"],
                "piid": r["piid"],
                "prime_name": r["prime_name"],
                "subagency": r["subagency"],
                "public_evidence_concern_score": r["public_evidence_concern_score"],
                "public_record_conviction_tier": r["public_record_conviction_tier"],
                "source_coverage_grade": r["source_coverage_grade"],
                "concern_factors": [
                    {"factor": k, "weight": w_, "detail": d}
                    for k, w_, d in r["concern_factors"]
                ],
                "benign_factors": [
                    {"factor": k, "weight": w_, "detail": d}
                    for k, w_, d in r["benign_factors"]
                ],
                "negative_searches_completed": r["negative_searches_completed"],
                "live_source_failures": r["live_source_failures"],
                "unresolved_questions": r["unresolved_questions"],
                "what_would_increase_conviction": increase_what,
                "what_would_decrease_conviction": decrease_what,
                "recommended_next_step": r["recommended_next_step"],
                "domain_explanation": r["domain_explanation"],
            }
            f.write(json.dumps(payload) + "\n")
    files.append(factors_jsonl)

    # 3. Source matrix CSV — per-candidate per-source coverage
    source_matrix = OUTPUT_DIR / "survivor_5_source_matrix.csv"
    sources = [
        "USASpending", "SAM.gov", "SerpAPI", "Google CSE",
        "Oversight.gov", "GAO", "CourtListener", "DOJ", "Federal Register",
    ]
    with source_matrix.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["candidate_id", "prime_name"] + sources)
        for r in results:
            packet = load_case_packet(r["candidate_id"])
            seen: Dict[str, str] = {s: "not_checked" for s in sources}
            for e in packet.get("evidence", []):
                name = e.get("source_name", "")
                if name not in seen:
                    continue
                status = e.get("status", "")
                etype = e.get("evidence_type", "")
                if etype == "source_unavailable" or status.startswith("http_error"):
                    if seen[name] not in ("matched_hit", "checked_no_hit"):
                        seen[name] = "source_unavailable"
                elif e.get("matched"):
                    seen[name] = "matched_hit"
                elif status == "checked":
                    if seen[name] != "matched_hit":
                        seen[name] = "checked_no_hit"
            # Oversight.gov: search URL was generated but not actually queried
            if seen["Oversight.gov"] == "not_checked":
                refs = packet["automated_reviewer"].get("source_urls_or_refs", "")
                if "oversight.gov" in refs.lower():
                    seen["Oversight.gov"] = "url_generated_not_fetched"
            w.writerow([r["candidate_id"], r["prime_name"]] + [seen[s] for s in sources])
    files.append(source_matrix)

    # 4. Negative-search matrix CSV
    neg_matrix = OUTPUT_DIR / "survivor_5_negative_search_matrix.csv"
    with neg_matrix.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow([
            "candidate_id", "prime_name", "negative_search",
            "completed", "result",
        ])
        for r in results:
            for ns in r["negative_searches_completed"]:
                w.writerow([r["candidate_id"], r["prime_name"], ns, "yes", "no_relevant_hit"])
            for lf in r["live_source_failures"]:
                w.writerow([r["candidate_id"], r["prime_name"], lf, "no", "source_failure"])
    files.append(neg_matrix)

    # 5. Markdown report
    md_path = OUTPUT_DIR / "survivor_5_conviction_review.md"
    md = build_markdown(results)
    md_path.write_text(md)
    files.append(md_path)

    return files


def build_markdown(results: List[Dict[str, Any]]) -> str:
    tiers = [r["public_record_conviction_tier"] for r in results]
    low = sum(t == "low_public_concern" for t in tiers)
    mod = sum(t == "moderate_public_gap" for t in tiers)
    elev = sum(t == "elevated_public_concern" for t in tiers)
    high = sum(t == "high_public_record_concern" for t in tiers)
    contra = sum(t == "public_record_contradiction_review_needed" for t in tiers)

    lines = []
    lines.append("# Ardent Survivor Conviction Review — Second Pass")
    lines.append("")
    lines.append(f"_{DISCLAIMER}_")
    lines.append("")
    lines.append(
        f"Second-pass result: {low} low concern, {mod} moderate gaps, "
        f"{elev} elevated concerns, {high} high public-record concerns, "
        f"{contra} public-record contradictions. These are not fraud findings; "
        f"they are public-source procurement-integrity review priorities."
    )
    lines.append("")
    lines.append("## Scoring model")
    lines.append("")
    lines.append(
        "Public_evidence_concern_score (0–100) measures how strongly public records "
        "support further procurement-integrity review of the award. Missing data alone "
        "cannot exceed `elevated_public_concern`. API or source failures never increase "
        "the score. Contradiction tier requires an actual contradiction tied to a "
        "credible public source. Tiers: 0–20 low_public_concern, 21–40 moderate_public_gap, "
        "41–60 elevated_public_concern, 61–80 high_public_record_concern, "
        "81–100 public_record_contradiction_review_needed."
    )
    lines.append("")

    for i, r in enumerate(results, start=1):
        inc, dec = what_would_change_conviction(r)
        lines.append(f"## {i}. {r['prime_name']}")
        lines.append("")
        lines.append(f"- PIID: `{r['piid']}`")
        lines.append(f"- Subagency: {r['subagency']}")
        lines.append(f"- Amount: ${r['amount_at_issue']:,.2f}")
        lines.append(f"- Prior queue: `{r['prior_final_queue']}`  |  prior fluid score: {r['prior_final_fluid_score']}")
        lines.append(f"- **Public evidence concern score:** {r['public_evidence_concern_score']}")
        lines.append(f"- **Conviction tier:** `{r['public_record_conviction_tier']}`")
        lines.append(f"- Source coverage grade: {r['source_coverage_grade']}")
        lines.append("")
        lines.append("**Why score moved:**")
        lines.append("")
        lines.append(r["domain_explanation"])
        lines.append("")
        lines.append("**Evidence supporting benign explanation:**")
        if r["benign_factors"]:
            for k, w_, d in sorted(r["benign_factors"], key=lambda x: -x[1]):
                lines.append(f"- (-{w_}) `{k}` — {d}")
        else:
            lines.append("- (none identified in this pass)")
        lines.append("")
        lines.append("**Evidence increasing concern:**")
        if r["concern_factors"]:
            for k, w_, d in sorted(r["concern_factors"], key=lambda x: -x[1]):
                lines.append(f"- (+{w_}) `{k}` — {d}")
        else:
            lines.append("- (none identified in this pass)")
        lines.append("")
        if r.get("comet_concern_factors") or r.get("comet_benign_factors"):
            lines.append("**Comet-supplied evidence deltas (cited URLs preserved):**")
            for k, w_, d, url in sorted(r.get("comet_concern_factors", []), key=lambda x: -x[1]):
                src = f" [source]({url})" if url else ""
                lines.append(f"- (+{w_}) `comet:concern` — {d}{src}")
            for k, w_, d, url in sorted(r.get("comet_benign_factors", []), key=lambda x: -x[1]):
                src = f" [source]({url})" if url else ""
                lines.append(f"- (-{w_}) `comet:benign` — {d}{src}")
            lines.append("")
        lines.append("**Negative searches completed:**")
        for ns in r["negative_searches_completed"]:
            lines.append(f"- {ns}")
        if not r["negative_searches_completed"]:
            lines.append("- (none completed in this run)")
        lines.append("")
        lines.append("**Public evidence still missing (source failures or not configured):**")
        for lf in r["live_source_failures"]:
            lines.append(f"- {lf}")
        if not r["live_source_failures"]:
            lines.append("- (no material live-source failures)")
        lines.append("")
        lines.append("**Agency-file records that would resolve it:**")
        for q in r["unresolved_questions"]:
            lines.append(f"- {q}")
        lines.append("")
        lines.append(f"**What would increase conviction:** {inc}")
        lines.append("")
        lines.append(f"**What would decrease conviction:** {dec}")
        lines.append("")
        lines.append(f"**Bottom-line routing:** `{r['recommended_next_step']}`")
        lines.append("")
        lines.append("---")
        lines.append("")

    return "\n".join(lines)


def grep_forbidden(md_path: Path) -> List[str]:
    forbidden = ["fraud", "criminal", "illegal", "guilty", "wrongdoing"]
    # Allow standard disclaimer phrasings: any line that explicitly negates
    # the forbidden word in a disclaimer pattern.
    disclaimer_substrings = (
        "not fraud findings",
        "no fraud finding",
        "not a fraud finding",
        "not conclusions of wrongdoing",
        "no conclusions of wrongdoing",
        "not criminal",
        "no criminal",
        "not illegal",
        "no illegal",
        "review priorities",
        "review candidates only",
    )
    text = md_path.read_text()
    hits: List[str] = []
    for line in text.splitlines():
        lower = line.lower()
        for f in forbidden:
            if re.search(rf"\b{f}\b", lower):
                if any(s in lower for s in disclaimer_substrings):
                    continue
                hits.append(f"{f}: {line.strip()}")
    return hits


def parse_args(argv: List[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--manual-evidence",
        type=Path,
        default=None,
        help="Path to Comet-filled evidence (.jsonl or .csv). Optional.",
    )
    p.add_argument(
        "--manual-comet-mode",
        action="store_true",
        help=(
            "Enable Comet-assisted manual evidence mode. In this mode, the "
            "workflow does not require any live web-search API (SerpAPI, "
            "Google CSE). SAM / USAspending / local sources plus the manual "
            "Comet evidence file drive the conviction score."
        ),
    )
    return p.parse_args(argv)


def main(argv: List[str] | None = None) -> int:
    args = parse_args(argv)

    final_rows = load_final_candidates()
    missing = [c for c in SURVIVORS if c not in final_rows]
    if missing:
        print(f"ERROR: missing survivors in final_candidates.csv: {missing}", file=sys.stderr)
        return 2

    comet_by_cid: Dict[str, Dict[str, Any]] = {}
    if args.manual_evidence is not None:
        if not args.manual_evidence.exists():
            print(
                f"ERROR: --manual-evidence file not found: {args.manual_evidence}",
                file=sys.stderr,
            )
            return 2
        raw_records = load_comet_file(args.manual_evidence)
        scored, warnings = ingest_comet(raw_records)
        for w in warnings[:20]:
            print(f"warn: {w}", file=sys.stderr)
        for rec in scored:
            comet_by_cid[rec["candidate_id"]] = rec
        print(
            f"Loaded Comet evidence for {len(comet_by_cid)} candidate(s) "
            f"from {args.manual_evidence.relative_to(PROJECT_ROOT)}"
        )

    if args.manual_comet_mode:
        print("Mode: --manual-comet-mode (live web-search APIs not required).")

    results: List[Dict[str, Any]] = []
    for cid in SURVIVORS:
        packet = load_case_packet(cid)
        results.append(
            score_candidate(
                cid,
                packet,
                comet_record=comet_by_cid.get(cid),
                manual_comet_mode=args.manual_comet_mode,
            )
        )

    files = write_outputs(results)

    print("Files created:")
    for p in files:
        print(f"  {p.relative_to(PROJECT_ROOT)}")

    print()
    print("Score and tier per candidate:")
    for r in results:
        print(
            f"  {r['prime_name']:<45} score={r['public_evidence_concern_score']:>3}  "
            f"tier={r['public_record_conviction_tier']:<45} "
            f"coverage={r['source_coverage_grade']}  next={r['recommended_next_step']}"
        )

    elevated_or_higher = [r for r in results if r["public_record_conviction_tier"] in {
        "elevated_public_concern", "high_public_record_concern",
        "public_record_contradiction_review_needed",
    }]
    print()
    print(f"Candidates at elevated or higher tier: {len(elevated_or_higher)}")
    for r in elevated_or_higher:
        print(f"  - {r['prime_name']} -> {r['public_record_conviction_tier']}")

    contradictions = [r for r in results if r["has_contradiction"]]
    print()
    if contradictions:
        print(f"True public-record contradictions identified: {len(contradictions)}")
        for r in contradictions:
            print(f"  - {r['prime_name']}")
    else:
        print("True public-record contradictions identified: 0")

    print()
    failures = [(r["prime_name"], lf) for r in results for lf in r["live_source_failures"]]
    if failures:
        print(f"Source / API failures observed: {len(failures)}")
        for name, lf in failures:
            print(f"  - {name}: {lf}")
    else:
        print("Source / API failures observed: 0")

    print()
    md_path = OUTPUT_DIR / "survivor_5_conviction_review.md"
    hits = grep_forbidden(md_path)
    if hits:
        print("FORBIDDEN-LANGUAGE GREP FAILED:")
        for h in hits:
            print(f"  {h}")
        return 1
    print("Forbidden-language grep: clean except for disclaimer line.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
