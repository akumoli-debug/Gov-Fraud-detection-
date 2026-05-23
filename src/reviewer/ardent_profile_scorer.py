"""Ardent-profile scorer for shell-like prime contractors.

This module is anomaly triage only. It computes per-award boolean signal flags
inspired by the public-record profile of the Ardent Group ICE award
(70CDCR26C00000003), then a composite score.

A high composite score does NOT mean fraud, criminal conduct, or wrongdoing.
It only flags a candidate worth public-source procurement-integrity review.
Many signals (e.g. sole-source, urgency, letter contracts, heavy modifications)
have lawful, routine explanations and require live-source verification before
any further interpretation.

The scorer evaluates the following signal families (see workflow README):

  A. Shell-like vendor profile     (A1-A6)
  B. Sole-source urgency pattern   (B1-B6)
  C. Selection asymmetry           (C1-C3)
  D. Procedural irregularities     (D1-D4)
  E. Mission criticality           (E1-E2)

Signals that can be derived from loaded USASpending prime award data are
computed directly. Signals that require live external lookups (SAM.gov,
state SOS, J&A documents, address property checks, industry registries) are
recorded as `needs_live_check` placeholders so the downstream evidence stage
can pick them up.
"""

from __future__ import annotations

import re
import string
from dataclasses import dataclass, field
from typing import Any, Iterable

import pandas as pd


# ---------------------------------------------------------------------------
# Signal catalog
# ---------------------------------------------------------------------------

# Signals derivable from loaded prime award data alone.
DERIVABLE_SIGNALS: tuple[str, ...] = (
    "A1_no_prior_prime_history",
    "A6_zero_or_unknown_employees",
    "B1_sole_source_or_urgency_authority",
    "B2_one_offer_received",
    "B3_letter_contract_high_mods",
    "B4_modifications_past_definitization_window",
    "B6_sister_piids_short_window",
    "C1_no_prior_naics_psc_history",
    "C3_industry_license_not_found_placeholder",
    "D2_sam_posting_deficiency",
    "D3_forecast_vs_justification_placeholder",
    "D4_subcontracting_plan_missing_subawards",
    "E1_mission_critical_psc_naics",
    "E2_large_single_vendor_exposure",
)

# Signals that require live external verification — emitted as placeholder TRUE
# only when public-record fields indicate the live check is warranted.
# A2 is here because confirming "no FFATA subaward history" requires a live
# FFATA lookup; the loaded prime-transactions data does not include subawards.
LIVE_CHECK_SIGNALS: tuple[str, ...] = (
    "A2_no_prior_subaward_history_needs_live_check",
    "A3_no_operational_footprint_needs_live_check",
    "A4_address_property_or_cmra_needs_live_check",
    "A5_sam_vs_sos_mismatch_needs_live_check",
    "B5_ratification_overlap_needs_live_check",
    "C2_parallel_award_to_established_contractor_needs_live_check",
    "D1_ja_signature_integrity_needs_live_check",
)

ALL_SIGNALS: tuple[str, ...] = DERIVABLE_SIGNALS + LIVE_CHECK_SIGNALS

# Per-signal weights. The Ardent task description calls out A1, A2, B1, B2, B3,
# D4 as "core" — these get higher weights. Live-check placeholders are weighted
# lightly because they only flag a need for follow-up, not a finding.
SIGNAL_WEIGHTS: dict[str, int] = {
    # A - shell-like vendor profile
    "A1_no_prior_prime_history": 15,
    "A2_no_prior_subaward_history_needs_live_check": 6,
    "A6_zero_or_unknown_employees": 4,
    # B - sole-source urgency
    "B1_sole_source_or_urgency_authority": 15,
    "B2_one_offer_received": 12,
    "B3_letter_contract_high_mods": 12,
    "B4_modifications_past_definitization_window": 6,
    "B6_sister_piids_short_window": 5,
    # C - selection asymmetry
    "C1_no_prior_naics_psc_history": 8,
    "C3_industry_license_not_found_placeholder": 3,
    # D - procedural irregularities
    "D2_sam_posting_deficiency": 6,
    "D3_forecast_vs_justification_placeholder": 3,
    "D4_subcontracting_plan_missing_subawards": 12,
    # E - mission criticality
    "E1_mission_critical_psc_naics": 6,
    "E2_large_single_vendor_exposure": 5,
    # Live-check placeholders (light weight; trigger only when the public data
    # indicates a live check is warranted)
    "A3_no_operational_footprint_needs_live_check": 3,
    "A4_address_property_or_cmra_needs_live_check": 3,
    "A5_sam_vs_sos_mismatch_needs_live_check": 3,
    "B5_ratification_overlap_needs_live_check": 4,
    "C2_parallel_award_to_established_contractor_needs_live_check": 3,
    "D1_ja_signature_integrity_needs_live_check": 3,
}

SIGNAL_CATEGORY: dict[str, str] = {
    "A1_no_prior_prime_history": "A",
    "A2_no_prior_subaward_history_needs_live_check": "A",
    "A3_no_operational_footprint_needs_live_check": "A",
    "A4_address_property_or_cmra_needs_live_check": "A",
    "A5_sam_vs_sos_mismatch_needs_live_check": "A",
    "A6_zero_or_unknown_employees": "A",
    "B1_sole_source_or_urgency_authority": "B",
    "B2_one_offer_received": "B",
    "B3_letter_contract_high_mods": "B",
    "B4_modifications_past_definitization_window": "B",
    "B5_ratification_overlap_needs_live_check": "B",
    "B6_sister_piids_short_window": "B",
    "C1_no_prior_naics_psc_history": "C",
    "C2_parallel_award_to_established_contractor_needs_live_check": "C",
    "C3_industry_license_not_found_placeholder": "C",
    "D1_ja_signature_integrity_needs_live_check": "D",
    "D2_sam_posting_deficiency": "D",
    "D3_forecast_vs_justification_placeholder": "D",
    "D4_subcontracting_plan_missing_subawards": "D",
    "E1_mission_critical_psc_naics": "E",
    "E2_large_single_vendor_exposure": "E",
}

HIGH_SUSPICION_MIN_SIGNALS = 6
HIGH_SUSPICION_MIN_CATEGORIES = 3

DISCLAIMER = (
    "These are public-source anomaly triage and procurement-integrity review candidates only. "
    "They are not fraud findings or conclusions of wrongdoing."
)

# ---------------------------------------------------------------------------
# Vocabulary used to map raw extent_competed / set-aside text to signals
# ---------------------------------------------------------------------------

SOLE_SOURCE_TERMS = frozenset(
    {
        "SOLE SOURCE",
        "ONLY ONE SOURCE",
        "ONE SOURCE",
        "NOT COMPETED",
        "NOT AVAILABLE FOR COMPETITION",
        "UNSOLICITED RESEARCH",
    }
)

URGENCY_TERMS = frozenset(
    {
        "URGENCY",
        "URGENT",
        "UNUSUAL AND COMPELLING",
        "NATIONAL SECURITY",
        "AUTHORIZED BY STATUTE",
        "INTERNATIONAL AGREEMENT",
    }
)

LETTER_CONTRACT_TERMS = frozenset(
    {
        "LETTER CONTRACT",
        "UNDEFINITIZED",
    }
)

# NAICS / PSC families that suggest mission-critical, life-safety, healthcare,
# detention, or emergency-response work. Conservative: only widely-recognized
# detention, medical, emergency-response, custody, security, and biodefense
# codes are included.
MISSION_CRITICAL_NAICS_PREFIXES: tuple[str, ...] = (
    "621",  # Ambulatory health care
    "622",  # Hospitals
    "623",  # Nursing & residential care
    "6242",  # Emergency & relief services
    "5621",  # Waste management - includes some hazardous response
)

MISSION_CRITICAL_PSC_PREFIXES: tuple[str, ...] = (
    "Q",  # Medical services
    "G",  # Social services
    "S",  # Utilities & housekeeping (includes detention guard services S206)
    "M",  # Operation of government-owned facilities (includes detention)
    "R7",  # Management support - emergency/disaster response
)

# Strong-signal mission-critical keywords that bypass the NAICS/PSC heuristic.
MISSION_CRITICAL_KEYWORDS: tuple[str, ...] = (
    "DETENTION",
    "DETAINEE",
    "CUSTODY",
    "MEDICAL",
    "HEALTH",
    "PHARMACY",
    "PHARMACEUTICAL",
    "EMERGENCY",
    "DISASTER",
    "EVACUATION",
    "AMBULANCE",
    "QUARANTINE",
    "FIRE",
    "RESCUE",
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _norm_text(value: Any) -> str:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ""
    text = str(value).strip().upper()
    text = text.translate(str.maketrans("", "", string.punctuation))
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def _text_contains_any(value: Any, terms: Iterable[str]) -> bool:
    text = _norm_text(value)
    return bool(text) and any(term in text for term in terms)


def _to_int(value: Any, default: int = 0) -> int:
    try:
        if value is None or (isinstance(value, float) and pd.isna(value)):
            return default
        return int(float(str(value).replace(",", "").replace("$", "")))
    except (TypeError, ValueError):
        return default


def _to_float(value: Any, default: float = 0.0) -> float:
    try:
        if value is None or (isinstance(value, float) and pd.isna(value)):
            return default
        return float(str(value).replace(",", "").replace("$", ""))
    except (TypeError, ValueError):
        return default


def _col(df: pd.DataFrame, *names: str) -> pd.Series:
    for name in names:
        if name in df.columns:
            return df[name]
    return pd.Series([""] * len(df), index=df.index, dtype="object")


def _extract_piid_root(piid: str) -> str:
    """Return the unique mid-PIID root used to detect sister PIIDs.

    PIID structure is typically: agency-prefix (4-6 chars) + FY (2 chars) +
    instrument letter + serial number. The first 6 chars are the agency-FY
    routing block and do NOT distinguish vendors. To detect sister PIIDs to
    the same vendor we need the SERIAL portion. We strip the leading 6 chars
    (agency+FY) then take the next 6 chars of the serial.
    """
    text = re.sub(r"[^A-Za-z0-9]", "", str(piid or "").upper())
    if len(text) <= 6:
        return text
    return text[6:12]


# ---------------------------------------------------------------------------
# Per-row signal evaluation
# ---------------------------------------------------------------------------


@dataclass
class CandidateSignals:
    """Computed signals for one candidate award row."""

    flags: dict[str, bool] = field(default_factory=dict)
    notes: dict[str, str] = field(default_factory=dict)

    @property
    def composite_score(self) -> int:
        return sum(SIGNAL_WEIGHTS.get(name, 0) for name, lit in self.flags.items() if lit)

    @property
    def lit_signals(self) -> list[str]:
        return [name for name, lit in self.flags.items() if lit]

    @property
    def lit_categories(self) -> set[str]:
        return {SIGNAL_CATEGORY[name] for name in self.lit_signals if name in SIGNAL_CATEGORY}

    @property
    def high_suspicion(self) -> bool:
        return (
            len(self.lit_signals) >= HIGH_SUSPICION_MIN_SIGNALS
            and len(self.lit_categories) >= HIGH_SUSPICION_MIN_CATEGORIES
        )


def evaluate_row(
    row: pd.Series,
    *,
    uei_history: dict[str, dict[str, Any]] | None = None,
    naics_history_lookup: dict[tuple[str, str], int] | None = None,
    piid_sibling_lookup: dict[tuple[str, str], int] | None = None,
    parallel_award_lookup: dict[tuple[str, str], list[str]] | None = None,
) -> CandidateSignals:
    """Compute Ardent-profile signals for a single award row.

    The lookups are precomputed across the full dataset to give context the
    individual row cannot supply on its own (vendor's prior history, sister
    PIIDs, parallel awards).
    """
    uei_history = uei_history or {}
    naics_history_lookup = naics_history_lookup or {}
    piid_sibling_lookup = piid_sibling_lookup or {}
    parallel_award_lookup = parallel_award_lookup or {}

    sig = CandidateSignals()

    uei = _norm_text(row.get("recipient_uei_first_non_empty") or row.get("recipient_uei"))
    naics = _norm_text(row.get("naics_code_first_non_empty") or row.get("naics_code"))
    psc = _norm_text(row.get("product_or_service_code_first_non_empty") or row.get("product_or_service_code"))
    psc_desc = _norm_text(row.get("product_or_service_code_description_first_non_empty") or row.get("product_or_service_code_description"))
    naics_desc = _norm_text(row.get("naics_description_first_non_empty") or row.get("naics_description"))
    description_blob = " ".join(filter(None, [psc_desc, naics_desc]))

    extent = row.get("extent_competed_first_non_empty") or row.get("extent_competed")
    set_aside = row.get("type_of_set_aside_first_non_empty") or row.get("type_of_set_aside")
    contract_pricing = row.get("type_of_contract_pricing_first_non_empty") or row.get("type_of_contract_pricing")
    award_type = row.get("award_type_first_non_empty") or row.get("award_type")

    offers = _to_int(row.get("number_of_offers_received_first_non_empty") or row.get("number_of_offers_received"))
    tx_count = _to_int(row.get("transaction_count"))
    best_value = _to_float(row.get("best_available_value") or row.get("amount_at_issue"))
    awarding_agency = _norm_text(row.get("awarding_agency_name_first_non_empty") or row.get("awarding_agency_name"))
    sub_agency = _norm_text(row.get("awarding_sub_agency_name_first_non_empty") or row.get("awarding_sub_agency_name"))
    address_line_1 = _norm_text(row.get("recipient_address_line_1_first_non_empty") or row.get("recipient_address_line_1"))
    address_line_2 = _norm_text(row.get("recipient_address_line_2_first_non_empty") or row.get("recipient_address_line_2"))

    # First / latest action dates for definitization window check.
    first_date = pd.to_datetime(row.get("first_action_date"), errors="coerce")
    latest_date = pd.to_datetime(row.get("latest_action_date"), errors="coerce")
    span_days = None
    if pd.notna(first_date) and pd.notna(latest_date):
        span_days = (latest_date - first_date).days

    history = uei_history.get(uei, {})
    prior_prime_count = int(history.get("prior_award_count", 0))
    prior_subaward_count = int(history.get("prior_subaward_count", 0))

    # --- A. Shell-like vendor profile -------------------------------------
    sig.flags["A1_no_prior_prime_history"] = bool(uei) and prior_prime_count == 0
    if sig.flags["A1_no_prior_prime_history"]:
        sig.notes["A1_no_prior_prime_history"] = (
            "Loaded data shows zero prior prime contract awards for this UEI before this award. "
            "Live SAM/USASpending lookup required to confirm full federal history."
        )

    # A2 is a live-deferred placeholder. The loaded data is prime transactions,
    # not subawards, so we can never confirm A2 from this data alone. The
    # placeholder fires only when A1 already indicates a shell-like vendor —
    # this gates expensive live FFATA lookups to the candidates that warrant them.
    sig.flags["A2_no_prior_subaward_history_needs_live_check"] = sig.flags["A1_no_prior_prime_history"]
    if sig.flags["A2_no_prior_subaward_history_needs_live_check"]:
        sig.notes["A2_no_prior_subaward_history_needs_live_check"] = (
            "Live FFATA subaward lookup required to confirm the vendor has no prior subaward history. "
            "Loaded data does not include FFATA subaward records."
        )

    # A6: a proxy. Loaded data does not include headcount, so flag when small-
    # business size determination is missing AND no parent UEI is reported.
    business_size = _norm_text(row.get("contracting_officers_determination_of_business_size_first_non_empty") or row.get("contracting_officers_determination_of_business_size"))
    parent_uei = _norm_text(row.get("recipient_parent_uei_first_non_empty") or row.get("recipient_parent_uei"))
    sig.flags["A6_zero_or_unknown_employees"] = (
        not business_size and not parent_uei and bool(uei)
    )
    if sig.flags["A6_zero_or_unknown_employees"]:
        sig.notes["A6_zero_or_unknown_employees"] = (
            "Business size determination and parent UEI both blank; SAM lookup needed for headcount."
        )

    # A3/A4/A5 live-check placeholders — gated by the same shell-like signals
    # that justify spending the live-check budget on this candidate.
    shell_like = sig.flags["A1_no_prior_prime_history"]
    sig.flags["A3_no_operational_footprint_needs_live_check"] = shell_like
    sig.flags["A4_address_property_or_cmra_needs_live_check"] = shell_like and bool(address_line_1)
    sig.flags["A5_sam_vs_sos_mismatch_needs_live_check"] = shell_like

    # --- B. Sole-source urgency -------------------------------------------
    sole_source = _text_contains_any(extent, SOLE_SOURCE_TERMS)
    urgency = _text_contains_any(extent, URGENCY_TERMS) or _text_contains_any(set_aside, URGENCY_TERMS)
    sig.flags["B1_sole_source_or_urgency_authority"] = sole_source or urgency
    if sig.flags["B1_sole_source_or_urgency_authority"]:
        sig.notes["B1_sole_source_or_urgency_authority"] = (
            f"extent_competed/set-aside text indicates sole-source or urgency authority: {extent!r}."
        )

    sig.flags["B2_one_offer_received"] = offers == 1
    if sig.flags["B2_one_offer_received"]:
        sig.notes["B2_one_offer_received"] = "number_of_offers_received = 1."

    letter = _text_contains_any(award_type, LETTER_CONTRACT_TERMS) or _text_contains_any(contract_pricing, LETTER_CONTRACT_TERMS)
    high_mods = tx_count >= 5
    sig.flags["B3_letter_contract_high_mods"] = letter and high_mods
    if letter or high_mods:
        sig.notes["B3_letter_contract_high_mods"] = (
            f"award_type={award_type!r}, transaction_count={tx_count}. "
            "Letter-contract heuristic uses award_type/contract_pricing text."
        )

    # B4: modifications occurring past the 180-day FAR 16.603 window. Use
    # transaction span as proxy when transactions span > 180 days.
    sig.flags["B4_modifications_past_definitization_window"] = bool(
        high_mods and span_days is not None and span_days > 180
    )

    # B5: ratification overlap — live-check placeholder, lit only when there
    # are sister PIIDs (signal B6) suggesting overlapping performance.
    piid = _norm_text(row.get("award_id_piid") or row.get("amount_at_issue_piid"))
    piid_root = _extract_piid_root(piid)
    sibling_count = int(piid_sibling_lookup.get((uei, piid_root), 0))
    sig.flags["B6_sister_piids_short_window"] = bool(uei) and sibling_count >= 2
    sig.flags["B5_ratification_overlap_needs_live_check"] = sig.flags["B6_sister_piids_short_window"]
    if sig.flags["B6_sister_piids_short_window"]:
        sig.notes["B6_sister_piids_short_window"] = (
            f"Vendor has {sibling_count} PIIDs sharing the {piid_root!r} root in the loaded window."
        )

    # --- C. Selection asymmetry -------------------------------------------
    # C1: vendor has no prior award in this NAICS/PSC family.
    naics_prefix = naics[:4] if naics else ""
    psc_prefix = psc[:2] if psc else ""
    prior_in_naics = naics_history_lookup.get((uei, naics_prefix), 0) if uei and naics_prefix else 0
    sig.flags["C1_no_prior_naics_psc_history"] = (
        bool(uei) and (naics_prefix or psc_prefix) and prior_in_naics <= 1
    )

    # C2: parallel award to a more-established contractor on adjacent function.
    # Use the awarding sub-agency + NAICS prefix as the "adjacent function"
    # proxy. Lit only when there exists another vendor with substantially
    # larger total dollars in the same sub_agency+naics group AND this vendor
    # is in the bottom half of that group's vendor list.
    parallel_key = (sub_agency, naics_prefix)
    parallel_uei_list = parallel_award_lookup.get(parallel_key, [])
    sig.flags["C2_parallel_award_to_established_contractor_needs_live_check"] = bool(
        shell_like and parallel_uei_list and uei in parallel_uei_list
    )

    # C3: domain-specific industry license. Cannot be derived from loaded data;
    # placeholder lit when mission-critical AND shell-like.
    sig.flags["C3_industry_license_not_found_placeholder"] = (
        shell_like and any(kw in description_blob for kw in MISSION_CRITICAL_KEYWORDS)
    )

    # --- D. Procedural irregularities -------------------------------------
    # D1 J&A signature integrity — pure live-check; lit when sole-source AND shell-like
    sig.flags["D1_ja_signature_integrity_needs_live_check"] = (
        sig.flags["B1_sole_source_or_urgency_authority"] and shell_like
    )

    # D2 SAM posting deficiency proxy: any of NAICS/PSC/address missing on a
    # high-dollar award is a posting deficiency candidate.
    missing_fields = sum(
        1
        for field_val in (naics, psc, address_line_1)
        if not field_val
    )
    sig.flags["D2_sam_posting_deficiency"] = missing_fields >= 1 and best_value >= 1_000_000

    # D3 forecast vs J&A: cannot be derived from loaded data; placeholder.
    sig.flags["D3_forecast_vs_justification_placeholder"] = (
        sig.flags["B1_sole_source_or_urgency_authority"] and best_value >= 5_000_000
    )

    # D4 subcontracting plan required (>$750K) AND vendor has no loaded prime
    # history. This combination is the actionable triage: a large award to a
    # vendor that does not visibly appear elsewhere in the loaded data —
    # warrants live FFATA verification of subaward filings.
    sig.flags["D4_subcontracting_plan_missing_subawards"] = (
        best_value >= 750_000 and sig.flags["A1_no_prior_prime_history"]
    )
    if sig.flags["D4_subcontracting_plan_missing_subawards"]:
        sig.notes["D4_subcontracting_plan_missing_subawards"] = (
            "Award value exceeds the $750K small-business subcontracting-plan threshold and "
            "vendor has no loaded prime history. Live FFATA verification required to confirm "
            "whether subcontracting plan filings exist."
        )

    # --- E. Mission criticality -------------------------------------------
    psc_hit = any(psc.startswith(pref) for pref in MISSION_CRITICAL_PSC_PREFIXES) if psc else False
    naics_hit = any(naics.startswith(pref) for pref in MISSION_CRITICAL_NAICS_PREFIXES) if naics else False
    keyword_hit = any(kw in description_blob for kw in MISSION_CRITICAL_KEYWORDS)
    sig.flags["E1_mission_critical_psc_naics"] = psc_hit or naics_hit or keyword_hit

    # E2: large single-vendor exposure relative to other vendors at this sub-agency
    sig.flags["E2_large_single_vendor_exposure"] = best_value >= 25_000_000

    return sig


# ---------------------------------------------------------------------------
# Cross-row context lookups
# ---------------------------------------------------------------------------


def build_uei_history(df: pd.DataFrame) -> dict[str, dict[str, Any]]:
    """For each UEI, count prior loaded prime awards (across the dataset).

    Loaded data covers a single FY window; the count is the vendor's award
    count in the loaded window minus 1 (the current award). Zero indicates the
    award in hand is the only loaded prime award for that vendor — a strong
    A1 signal.
    """
    uei_col = next(
        (c for c in ("recipient_uei_first_non_empty", "recipient_uei", "_norm_uei") if c in df.columns),
        None,
    )
    if uei_col is None:
        return {}
    counts = df.groupby(uei_col).size().to_dict()
    out: dict[str, dict[str, Any]] = {}
    for raw_uei, count in counts.items():
        uei = _norm_text(raw_uei)
        if not uei:
            continue
        out[uei] = {
            "prior_award_count": max(0, int(count) - 1),
            # The loaded data is prime transactions, not subawards — set to 0
            # so D4/A2 trigger on UEIs with no loaded subaward presence.
            "prior_subaward_count": 0,
        }
    return out


def build_naics_history(df: pd.DataFrame) -> dict[tuple[str, str], int]:
    uei_col = next(
        (c for c in ("recipient_uei_first_non_empty", "recipient_uei") if c in df.columns),
        None,
    )
    naics_col = next(
        (c for c in ("naics_code_first_non_empty", "naics_code") if c in df.columns),
        None,
    )
    if uei_col is None or naics_col is None:
        return {}
    out: dict[tuple[str, str], int] = {}
    for raw_uei, raw_naics in zip(df[uei_col], df[naics_col]):
        uei = _norm_text(raw_uei)
        naics = _norm_text(raw_naics)[:4]
        if not uei or not naics:
            continue
        out[(uei, naics)] = out.get((uei, naics), 0) + 1
    return out


def build_piid_sibling_lookup(df: pd.DataFrame) -> dict[tuple[str, str], int]:
    uei_col = next(
        (c for c in ("recipient_uei_first_non_empty", "recipient_uei") if c in df.columns),
        None,
    )
    piid_col = next(
        (c for c in ("amount_at_issue_piid", "award_id_piid") if c in df.columns),
        None,
    )
    if uei_col is None or piid_col is None:
        return {}
    out: dict[tuple[str, str], int] = {}
    for raw_uei, raw_piid in zip(df[uei_col], df[piid_col]):
        uei = _norm_text(raw_uei)
        root = _extract_piid_root(_norm_text(raw_piid))
        if not uei or not root:
            continue
        out[(uei, root)] = out.get((uei, root), 0) + 1
    return out


def build_parallel_award_lookup(df: pd.DataFrame) -> dict[tuple[str, str], list[str]]:
    """For each (sub_agency, NAICS prefix), list the UEIs that have far less
    total $ than the top vendor in that group. These are the 'small fish' that
    may be C2 candidates if also shell-like.
    """
    uei_col = next(
        (c for c in ("recipient_uei_first_non_empty", "recipient_uei") if c in df.columns),
        None,
    )
    naics_col = next(
        (c for c in ("naics_code_first_non_empty", "naics_code") if c in df.columns),
        None,
    )
    sub_col = next(
        (c for c in ("awarding_sub_agency_name_first_non_empty", "awarding_sub_agency_name") if c in df.columns),
        None,
    )
    value_col = "best_available_value" if "best_available_value" in df.columns else None
    if not all((uei_col, naics_col, sub_col, value_col)):
        return {}

    work = pd.DataFrame(
        {
            "uei": df[uei_col].map(_norm_text),
            "naics4": df[naics_col].map(lambda v: _norm_text(v)[:4]),
            "sub": df[sub_col].map(_norm_text),
            "val": pd.to_numeric(df[value_col], errors="coerce").fillna(0.0),
        }
    )
    work = work[(work["uei"] != "") & (work["naics4"] != "") & (work["sub"] != "")]
    if work.empty:
        return {}

    grouped = work.groupby(["sub", "naics4"])
    out: dict[tuple[str, str], list[str]] = {}
    for (sub, naics4), gdf in grouped:
        if gdf["uei"].nunique() < 2:
            continue
        per_uei = gdf.groupby("uei")["val"].sum().sort_values(ascending=False)
        top = per_uei.iloc[0]
        if top <= 0:
            continue
        small_fish = [uei for uei, total in per_uei.items() if total < top * 0.25]
        if small_fish:
            out[(sub, naics4)] = small_fish
    return out


# ---------------------------------------------------------------------------
# Dataframe-level scoring entry point
# ---------------------------------------------------------------------------


def score_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    """Apply the Ardent-profile scorer to a dataframe of prime awards.

    Returns a new dataframe with one boolean column per signal, the composite
    score, the lit-signal list, lit categories, and a high-suspicion flag.
    """
    if df.empty:
        empty = df.copy()
        for sig_name in ALL_SIGNALS:
            empty[sig_name] = False
        empty["ardent_profile_score"] = 0
        empty["ardent_profile_lit_signals"] = ""
        empty["ardent_profile_lit_categories"] = ""
        empty["ardent_profile_high_suspicion"] = False
        empty["ardent_profile_notes"] = ""
        empty["ardent_profile_disclaimer"] = DISCLAIMER
        return empty

    uei_history = build_uei_history(df)
    naics_history_lookup = build_naics_history(df)
    piid_sibling_lookup = build_piid_sibling_lookup(df)
    parallel_award_lookup = build_parallel_award_lookup(df)

    flag_records: list[dict[str, Any]] = []
    for _, row in df.iterrows():
        sig = evaluate_row(
            row,
            uei_history=uei_history,
            naics_history_lookup=naics_history_lookup,
            piid_sibling_lookup=piid_sibling_lookup,
            parallel_award_lookup=parallel_award_lookup,
        )
        record: dict[str, Any] = {name: bool(sig.flags.get(name, False)) for name in ALL_SIGNALS}
        record["ardent_profile_score"] = sig.composite_score
        record["ardent_profile_lit_signals"] = "; ".join(sig.lit_signals)
        record["ardent_profile_lit_categories"] = "".join(sorted(sig.lit_categories))
        record["ardent_profile_high_suspicion"] = sig.high_suspicion
        record["ardent_profile_notes"] = " | ".join(
            f"{name}: {note}" for name, note in sig.notes.items() if sig.flags.get(name)
        )
        flag_records.append(record)

    flags_df = pd.DataFrame(flag_records, index=df.index)
    scored = pd.concat([df.reset_index(drop=True), flags_df.reset_index(drop=True)], axis=1)
    scored["ardent_profile_disclaimer"] = DISCLAIMER
    return scored


def select_top_candidates(
    scored: pd.DataFrame,
    top_n: int = 50,
    *,
    require_high_suspicion: bool = False,
) -> pd.DataFrame:
    """Return the top-N candidates by ardent_profile_score, ties broken by amount."""
    if scored.empty:
        return scored
    df = scored.copy()
    df["_score"] = pd.to_numeric(df.get("ardent_profile_score", 0), errors="coerce").fillna(0)
    df["_amount"] = pd.to_numeric(
        df.get("amount_at_issue") if "amount_at_issue" in df.columns else df.get("best_available_value"),
        errors="coerce",
    ).fillna(0)
    if require_high_suspicion and "ardent_profile_high_suspicion" in df.columns:
        df = df[df["ardent_profile_high_suspicion"].astype(bool)]
    df = df.sort_values(["_score", "_amount"], ascending=[False, False])
    df = df.head(top_n).drop(columns=["_score", "_amount"], errors="ignore")
    return df.reset_index(drop=True)
