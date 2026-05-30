"""Known public-only near misses and false-positive suppressors.

These rows encode analyst-learned negative examples.  They are not permanent
exclusions from all research; they keep the default reviewer from promoting
patterns that repeatedly fail the public-only procurement-integrity standard.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from src.reviewer.latent_signal_extractors import clean_text


NEAR_MISS_FIELDS = [
    "candidate_id",
    "entity",
    "PIID",
    "near_miss_status",
    "false_positive_pattern",
    "why_not_fraud",
    "allowed_followup",
    "reviewer_instruction",
]


@dataclass(frozen=True)
class NearMissRule:
    entity_fragment: str
    piid: str
    status: str
    pattern: str
    why_not_fraud: str
    allowed_followup: str
    instruction: str


KNOWN_NEAR_MISSES: tuple[NearMissRule, ...] = (
    NearMissRule(
        "STARSIDE",
        "70CDCR26FR0000051",
        "closed_public_gap",
        "licensing/certification speculation without public reliance record",
        "No public record tied a weak licensing/certification lead to an ICE procurement claim, requirement, or payment representation.",
        "Only revisit if a public SOW, license requirement, certification, or official registry record creates a direct contradiction.",
        "Do not promote for weak licensing suspicion alone.",
    ),
    NearMissRule(
        "ASSET PROTECTION",
        "70CDCR26FR0000029",
        "closed_public_gap",
        "oversight/labor/licensing context without contract-specific contradiction",
        "Public records did not connect labor/licensing/oversight context to a false procurement representation or contract requirement.",
        "Only revisit with a public SOW/license requirement, official enforcement record, or mod narrative tied to this PIID.",
        "Keep as oversight/labor lane, not procurement-fraud proof.",
    ),
    NearMissRule(
        "G4S",
        "70CDCR25FR0000120",
        "closed_not_cold_non_fraud",
        "public scrutiny/reporting context without procurement contradiction",
        "Topical public scrutiny and possible reporting/goaling issues did not establish a public procurement-integrity contradiction.",
        "Only revisit in a reporting/goaling lane with public goal, subcontract, and agency reporting records.",
        "Exclude from cold detention-expansion discovery; do not promote for news coverage.",
    ),
    NearMissRule(
        "PARAGON",
        "70CDCR25FR0000112",
        "closed_not_cold_non_fraud",
        "ANC/8(a)/sole-source path appears facially aligned",
        "Public ANC/8(a)/sole-source context generally aligned with the procurement path; topical coverage also fails the cold screen.",
        "Only revisit if public 8(a), ANC, size, or eligibility records conflict with public award representations.",
        "Do not promote for sole-source/ANC structure alone.",
    ),
    NearMissRule(
        "PARAGON",
        "70CDCR24FR0000040",
        "closed_not_cold_non_fraud",
        "ANC/8(a)/sole-source path appears facially aligned",
        "Public ANC/8(a)/sole-source context generally aligned with the procurement path; topical coverage also fails the cold screen.",
        "Only revisit if public 8(a), ANC, size, or eligibility records conflict with public award representations.",
        "Do not promote for sole-source/ANC structure alone.",
    ),
    NearMissRule(
        "ARORA",
        "70CDCR24FR0000035",
        "closed_benign_idiq_ramp",
        "IDIQ guaranteed-minimum to task-order ramp",
        "Value growth was explained by a competed DHS Medical Staffing IDIQ; ODO medical findings did not name Arora or a public task-order function.",
        "Only revisit with public facility/labor-category SOW text and official finding tied to that exact function/date.",
        "Cap value-growth and facility-condition signals unless public records tie contractor, site, function, and requirement.",
    ),
    NearMissRule(
        "CORRECTIONS CONSULTING",
        "70CDCR25FR0000093",
        "closed_document_target_only",
        "stop-work/mod signal without public mod text",
        "HigherGov confirmed stop-work/mod context and capability history, but no public mod text or SOW exposed a contradiction.",
        "Pull public P00002 stop-work/mod text and facility/SOW list.",
        "Keep as document target only; do not promote on stop-work label without public action text.",
    ),
    NearMissRule(
        "SPECTRUM SECURITY",
        "70CDCR25FR0000002",
        "closed_benign_incumbent",
        "one-offer transport order with incumbent capability history",
        "HigherGov/public records showed ICE transport/incumbent history, weakening capability-gap theory.",
        "Pull Los Angeles P00011 change-order detail and California BSIS/labor records tied to public SOW requirements.",
        "Do not promote for one offer or transport scope alone.",
    ),
    NearMissRule(
        "SPECTRUM SECURITY",
        "70CDCR25FR0000003",
        "closed_benign_incumbent",
        "one-offer transport order with incumbent capability history",
        "HigherGov/public records showed ICE transport/incumbent history, weakening capability-gap theory.",
        "Pull Los Angeles P00011 change-order detail and California BSIS/labor records tied to public SOW requirements.",
        "Do not promote for one offer or transport scope alone.",
    ),
    NearMissRule(
        "NORTH EAST SOUTH WEST",
        "70CDCR24FR0000063",
        "closed_official_oversight_only",
        "inspection findings not tied to contractor function",
        "Pearsall ODO medical deficiencies were in-period official concerns, but no public record tied NESW to the exact deficient functions.",
        "Pull public SOW/labor categories and P00008-P00011 mod narratives.",
        "Cap inspection findings unless contractor, facility, date, labor category, and requirement are public.",
    ),
    NearMissRule(
        "TRIDANT",
        "70CDCR24P00000007",
        "closed_regulated_capability_no_public_performer_bridge",
        "regulated-capability concern without public performer/disposal-chain bridge",
        "Award scope included California medical/biohazard waste transport/disposal and CDPH list search did not find Tridant, but no public SOW/order/subcontract/disposal-chain record identified Tridant or a named hauler as the regulated transporter/disposer in a way that created a registry contradiction.",
        "Only revisit with public SOW/order/subcontract/disposal-chain text identifying the actual transporter/disposer plus official CDPH/DTSC/EPA registration or enforcement evidence for that same entity.",
        "Do not promote regulated waste scope without a public performer/disposal-chain bridge.",
    ),
    NearMissRule(
        "DENTRUST",
        "70CMSD24C00000001",
        "closed_public_claim_collision_no_same_system_bridge",
        "GAO/SSJ cybersecurity claim collision without same-system public bridge",
        "ICE/USCIS/GAO records created a useful FedRAMP/ATO/RAM claim-collision lead, but public follow-up did not identify the same Dentrust EMR/medical-data system or show ICE/USCIS reliance on the exact system/security posture found weak in the GAO Secret Service decision.",
        "Only revisit with public ICE/USCIS PWS, order, mod, authorization, FedRAMP, ATO/RAM, or product record naming the same Dentrust medical-data system and relying on a contradicted security posture.",
        "Do not promote a GAO protest weakness or component-use statement without same-system/same-requirement public reliance.",
    ),
    NearMissRule(
        "ACENTRA",
        "70CDCR26C00000002",
        "closed_timing_performance_lead_no_public_ja_collision",
        "claims-processing transition timing lead without public J&A/SOW contradiction",
        "Public IHSC, VA-FSC, and Acentra provider notices created implementation timing context, but public Acentra capability materials supported relevant claims-processing capability and no reviewed public J&A/SOW text created a procurement-integrity contradiction.",
        "Only revisit with public urgent-and-compelling J&A, SOW, or mod text promising a specific operational restoration/timeline/capability that conflicts with public IHSC/VA-FSC/Acentra notices.",
        "Keep as oversight/performance timing context unless public procurement text creates the contradiction.",
    ),
    NearMissRule(
        "THOMSON REUTERS SPECIAL SERVICES",
        "70CMSD25C00000008",
        "closed_pass_through_context_only_no_public_claim_collision",
        "high pass-through/workshare ratio without public self-performance or unique-capability claim",
        "Public data showed a one-source ICE maritime-analysis/SaaS award with a high Kpler platform-license subaward ratio, but no public SSJ/J&A/order text made a contradicted self-performance, unique-capability, pricing, or no-subcontract-reliance claim.",
        "Only revisit with public SSJ/J&A/order/SOW/pricing/subcontract text showing ICE relied on a TRSS self-performance, unique-capability, no-subcontract-reliance, or platform-pricing claim that conflicts with Kpler/license/subaward records.",
        "Cap high workshare as context only unless a public procurement claim is contradicted.",
    ),
    NearMissRule(
        "GO & ZALEZ",
        "70CDCR22P00000024",
        "closed_benign_incumbent",
        "concrete facility/range lease with aligned property and incumbent records",
        "Thunder Gun Range, Conroe place-of-performance, option/facility-improvement mods, and prior DHS/ICE/CBP range history aligned with the award.",
        "Only useful next public lead is older HSCECR12P00060 attachment/justification or public sole-source text.",
        "Do not promote for one-offer range lease once facility/incumbent explanation is supported.",
    ),
    NearMissRule(
        "SALIENT CRGT",
        "70CDCR25FR0000101",
        "closed_bridge_recompete_aligned",
        "one-offer operations-support order with aligned bridge/recompete records",
        "Public Capgemini bridge/recompete records, SWIFT forecast context, and GovCIO award aligned rather than contradicted.",
        "Need actual 70CDCR25R00000006 RFP/PWS/Q&A/amendments or FPDS/CAR mod narrative.",
        "Do not promote large one-offer operations-support awards without public RFP/mod contradiction.",
    ),
    NearMissRule(
        "AHTNA SUPPORT",
        "70CDCR22FR0000027",
        "closed_incumbent_bridge_official_oversight_only",
        "sole-source bridge explained by incumbent history; ODO concern lacks SOW tie",
        "Public notice gave sole-source bridge rationale and older competed 8(a) Port Isabel history supports continuity. ODO food-service findings are official concerns, but public SOW/corrective-action tie is missing.",
        "Need SOW/order attachment, current Texas DPS/TOPS license records, or public corrective-action/mod text tied to ODO food-service findings.",
        "Cap sole-source bridge and ODO findings unless public records create the Ardent-style claim-versus-record contradiction.",
    ),
)


def near_miss_matches(candidate: dict[str, Any]) -> list[NearMissRule]:
    entity = clean_text(candidate.get("entity") or candidate.get("recipient_or_prime") or candidate.get("subawardee")).upper()
    piid = clean_text(candidate.get("piid") or candidate.get("PIID")).upper()
    matches: list[NearMissRule] = []
    for rule in KNOWN_NEAR_MISSES:
        entity_match = rule.entity_fragment.upper() in entity if rule.entity_fragment else True
        piid_match = rule.piid.upper() == piid if rule.piid else True
        if entity_match and piid_match:
            matches.append(rule)
    return matches


def generic_false_positive_patterns(candidate: dict[str, Any], primary_signals: Any = "") -> list[str]:
    text = " ".join(
        [
            clean_text(candidate.get("entity")),
            clean_text(candidate.get("piid") or candidate.get("PIID")),
            clean_text(candidate.get("award_description") or candidate.get("description")),
            clean_text(candidate.get("benign_explanation_summary")),
            clean_text(primary_signals),
        ]
    ).lower()
    patterns: list[str] = []
    if any(term in text for term in ("guaranteed minimum", "idiq", "task order")) and any(term in text for term in ("value growth", "modification growth", "award leap")):
        patterns.append("IDIQ/task-order value growth without independent public contradiction")
    if any(term in text for term in ("one offer", "one-offer", "sole source", "no-bid", "not competed")) and not any(term in text for term in ("contradict", "registry missing", "inactive", "revoked")):
        patterns.append("competition metadata alone")
    if any(term in text for term in ("odo", "inspection", "deficienc", "detention condition")) and not any(term in text for term in ("labor categor", "sow", "statement of work", "public requirement")):
        patterns.append("facility condition/inspection finding not tied to public contractor function")
    if any(term in text for term in ("missing document", "no attachment", "document endpoint returned 0", "no public sow")):
        patterns.append("missing public documents alone")
    if ("bridge" in text or "continuity" in text) and "incumbent" in text:
        patterns.append("incumbent bridge/continuity explanation")
    if (
        "gao" in text
        and any(term in text for term in ("fedramp", "ato", "ram", "cybersecurity", "evaluation weakness", "lower confidence", "protest loss"))
        and not any(term in text for term in ("same system", "same-system", "same requirement", "same-requirement", "sole-source justification", "ssj", "public reliance"))
    ):
        patterns.append("cross-procurement cyber/evaluation weakness without same-system public reliance")
    return sorted(set(patterns))


def build_near_miss_rows(candidates: list[dict[str, Any]], final_rows: list[dict[str, Any]] | None = None) -> list[dict[str, str]]:
    final_by_id = {clean_text(row.get("candidate_id")): row for row in final_rows or []}
    rows: list[dict[str, str]] = []
    for candidate in candidates:
        cid = clean_text(candidate.get("candidate_id"))
        final = final_by_id.get(cid, {})
        for rule in near_miss_matches(candidate):
            rows.append(_row(candidate, rule))
        for pattern in generic_false_positive_patterns(candidate, final.get("primary_signals")):
            rows.append(
                {
                    "candidate_id": cid,
                    "entity": clean_text(candidate.get("entity") or candidate.get("recipient_or_prime") or candidate.get("subawardee")),
                    "PIID": clean_text(candidate.get("piid") or candidate.get("PIID")),
                    "near_miss_status": "generic_suppressor",
                    "false_positive_pattern": pattern,
                    "why_not_fraud": "This pattern is review context only unless another public record creates a direct contradiction or official regulated-capability issue.",
                    "allowed_followup": "Find public SOW/J&A/forecast/registry/court/enforcement text that creates a claim-versus-record conflict.",
                    "reviewer_instruction": "Cap below promotion when this is the strongest loaded signal.",
                }
            )
    return _dedupe(rows)


def apply_near_miss_cap(candidate: dict[str, Any], final_row: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of final_row capped when only known false-positive logic is present."""

    matches = near_miss_matches(candidate)
    generic = generic_false_positive_patterns(candidate, final_row.get("primary_signals"))
    if not matches and not generic:
        return final_row
    hard = _int(final_row.get("hard_public_contradiction_count"))
    official = _int(final_row.get("official_or_quasi_source_count"))
    route = clean_text(final_row.get("final_route"))
    if not matches and route == "agency_file_needed_not_publicly_confirmable" and (
        hard > 0
        or official > 0
        or "contradict" in clean_text(final_row.get("primary_signals")).lower()
    ):
        return final_row
    if route in {"high_public_record_concern", "elevated_public_record_concern"} and (hard > 0 or official >= 2):
        return final_row
    capped = dict(final_row)
    cap_reason = matches[0].instruction if matches else "Known false-positive pattern requires public claim-versus-record evidence before promotion."
    capped["final_route"] = "benign_explanation_confirmed" if any("benign" in m.status or "incumbent" in m.status for m in matches) else "public_gap_only"
    capped["review_level"] = "none"
    capped["final_score_0_100"] = min(_int(capped.get("final_score_0_100")), 39 if capped["final_route"] == "benign_explanation_confirmed" else 59)
    capped["final_score"] = capped["final_score_0_100"]
    capped["gate_status"] = "near_miss_false_positive_cap"
    capped["route_explanation"] = cap_reason
    return capped


def write_near_miss_ledger(path: Path, rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=NEAR_MISS_FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def _row(candidate: dict[str, Any], rule: NearMissRule) -> dict[str, str]:
    return {
        "candidate_id": clean_text(candidate.get("candidate_id")),
        "entity": clean_text(candidate.get("entity") or candidate.get("recipient_or_prime") or candidate.get("subawardee")),
        "PIID": clean_text(candidate.get("piid") or candidate.get("PIID")),
        "near_miss_status": rule.status,
        "false_positive_pattern": rule.pattern,
        "why_not_fraud": rule.why_not_fraud,
        "allowed_followup": rule.allowed_followup,
        "reviewer_instruction": rule.instruction,
    }


def _dedupe(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    seen: set[tuple[str, str, str]] = set()
    out: list[dict[str, str]] = []
    for row in rows:
        key = (row["candidate_id"], row["PIID"], row["false_positive_pattern"])
        if key in seen:
            continue
        seen.add(key)
        out.append(row)
    return out


def _int(value: Any) -> int:
    try:
        return int(float(clean_text(value) or 0))
    except ValueError:
        return 0
