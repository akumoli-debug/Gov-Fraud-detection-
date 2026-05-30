"""Signal extraction helpers for latent DHS public-evidence case hunting."""

from __future__ import annotations

import csv
import hashlib
import json
import re
import zipfile
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path
from typing import Any, Iterable


DHS_COMPONENT_TERMS = {
    "department of homeland security",
    "u.s. customs and border protection",
    "customs and border protection",
    "federal emergency management agency",
    "fema",
    "u.s. citizenship and immigration services",
    "uscis",
    "immigration and customs enforcement",
    "u.s. immigration and customs enforcement",
    "ice",
    "transportation security administration",
    "tsa",
    "u.s. coast guard",
    "coast guard",
    "uscg",
    "cybersecurity and infrastructure security agency",
    "cisa",
    "u.s. secret service",
    "secret service",
    "office of procurement operations",
}

UNIVERSE_FIELDS = [
    "candidate_id",
    "candidate_type",
    "recipient_or_prime",
    "subawardee",
    "piid",
    "contract_award_unique_key",
    "amount_at_issue",
    "amount_at_issue_source",
    "amount_reconciliation_status",
    "dhs_component",
    "award_description",
    "naics",
    "psc",
    "award_date",
    "extent_competed",
    "solicitation_procedures",
    "set_aside",
    "number_of_offers",
    "subaward_amount",
    "same_award_prime_total",
    "recipient_uei",
    "prime_uei",
    "subawardee_uei",
    "source_file",
    "raw_candidate_type",
]


def clean_text(value: Any) -> str:
    if value is None:
        return ""
    text = str(value).replace("\u200b", " ").strip()
    if text.lower() in {"nan", "none", "null", "n/a"}:
        return ""
    return re.sub(r"\s+", " ", text)


def norm_id(value: Any) -> str:
    return re.sub(r"[^A-Za-z0-9]", "", clean_text(value)).upper()


def norm_name(value: Any) -> str:
    text = clean_text(value).upper()
    text = re.sub(r"[^A-Z0-9 ]+", " ", text)
    for token in (" LLC", " INC", " INCORPORATED", " CORPORATION", " CORP", " CO", " LTD", " L L C"):
        text = re.sub(rf"\b{re.escape(token.strip())}\b", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def parse_amount(value: Any) -> float:
    text = clean_text(value)
    if not text:
        return 0.0
    neg = text.startswith("(") and text.endswith(")")
    text = text.strip("()")
    text = re.sub(r"[$,\s]", "", text)
    try:
        amount = float(text)
    except ValueError:
        return 0.0
    if neg:
        amount = -amount
    return abs(amount)


def parse_bool(value: Any) -> bool:
    return clean_text(value).lower() in {"1", "true", "yes", "y", "t"}


def first(row: dict[str, Any], *keys: str) -> str:
    lower = {str(k).lower(): k for k in row}
    for key in keys:
        actual = lower.get(key.lower())
        if actual is not None and clean_text(row.get(actual)):
            return clean_text(row.get(actual))
    return ""


def csv_rows(path: Path) -> Iterable[dict[str, Any]]:
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8-sig") as fh:
        yield from csv.DictReader(fh)


def jsonl_rows(path: Path) -> Iterable[dict[str, Any]]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                continue


def is_dhs_row(row: dict[str, Any]) -> bool:
    if parse_bool(first(row, "dhs_contract")):
        return True
    if first(row, "awarding_agency_code_first_non_empty", "awarding_agency_code") == "070":
        return True
    haystack = " ".join(
        first(
            row,
            key,
        )
        for key in (
            "dhs_component",
            "agency_name",
            "subagency_name",
            "awarding_agency_name",
            "awarding_agency_name_first_non_empty",
            "awarding_sub_agency_name",
            "awarding_sub_agency_name_first_non_empty",
            "prime_award_awarding_agency_name",
            "prime_award_awarding_sub_agency_name",
            "funding_agency_name",
        )
    ).lower()
    return any(term in haystack for term in DHS_COMPONENT_TERMS)


def amount_status_allows(row: dict[str, Any]) -> bool:
    status = first(row, "amount_reconciliation_status").lower()
    warning = first(row, "amount_reconciliation_warning").lower()
    corrected = first(row, "corrected_amount", "manual_corrected_amount", "amount_manually_corrected")
    if corrected:
        return True
    blocked = {"mismatch", "unresolved", "conflict", "unknown"}
    return not any(token in status or token in warning for token in blocked)


def candidate_kind(row: dict[str, Any]) -> str:
    raw = first(row, "candidate_type", "raw_candidate_type").lower()
    entity = first(row, "entity_name", "entity", "recipient_or_prime", "recipient_name", "prime_name")
    if "relationship" in raw or first(row, "subawardee_name", "subawardee"):
        return "relationship_subaward"
    if "entity" in raw and not first(row, "piid", "prime_award_piid", "matched_prime_piid"):
        return "entity_profile"
    if entity and not first(row, "piid", "prime_award_piid", "matched_prime_piid", "contract_award_unique_key"):
        return "entity_profile"
    return "prime_award"


def piid_from_key(key: str) -> str:
    parts = clean_text(key).split("_")
    if len(parts) >= 3 and parts[0] == "CONT" and parts[1] == "AWD":
        return parts[2]
    return ""


def infer_amount(row: dict[str, Any], kind: str) -> tuple[float, str]:
    if kind == "relationship_subaward":
        for key in ("subaward_amount", "raw_subaward_amount", "_subaward_amount", "subaward_amount_counted_for_cumulative", "amount_at_issue"):
            amount = parse_amount(first(row, key))
            if amount:
                return amount, key
    for key in (
        "amount_at_issue",
        "best_award_amount",
        "best_available_value",
        "current_total_value_of_award",
        "potential_total_value_of_award",
        "prime_current_total_value_of_award",
        "prime_total_dollars_obligated",
        "total_dollars_obligated",
        "total_dollars",
        "amount",
    ):
        amount = parse_amount(first(row, key))
        if amount:
            return amount, key
    return 0.0, ""


def normalize_universe_row(row: dict[str, Any], source_file: str, min_amount: float) -> dict[str, Any] | None:
    if not is_dhs_row(row):
        return None
    if not amount_status_allows(row):
        return None
    kind = candidate_kind(row)
    amount, amount_source = infer_amount(row, kind)
    if amount < min_amount:
        return None
    key = first(row, "contract_award_unique_key", "prime_award_unique_key", "matched_prime_award_unique_key", "amount_at_issue_award_key", "award_id")
    piid = first(row, "piid", "prime_award_piid", "matched_prime_piid", "amount_at_issue_piid")
    if not piid:
        piid = piid_from_key(key)
    prime = first(row, "recipient_or_prime", "prime_name", "prime_awardee_name", "recipient_name", "recipient_name_first_non_empty", "entity_name", "entity")
    subawardee = first(row, "subawardee_name", "subawardee")
    recipient = first(row, "recipient_or_prime", "recipient_name", "recipient_name_first_non_empty", "entity_name", "entity") or prime
    candidate_id = first(row, "candidate_id")
    if not candidate_id:
        base = key or piid or f"{recipient}:{subawardee}:{amount:.2f}"
        candidate_id = f"latent-{hashlib.sha1(base.encode('utf-8')).hexdigest()[:12]}"
    return {
        "candidate_id": candidate_id,
        "candidate_type": kind,
        "recipient_or_prime": prime or recipient,
        "subawardee": subawardee,
        "piid": piid,
        "contract_award_unique_key": key,
        "amount_at_issue": f"{amount:.2f}",
        "amount_at_issue_source": first(row, "amount_at_issue_source") or amount_source,
        "amount_reconciliation_status": first(row, "amount_reconciliation_status") or "ok",
        "dhs_component": first(row, "dhs_component", "subagency_name", "awarding_sub_agency_name_first_non_empty", "awarding_sub_agency_name", "prime_award_awarding_sub_agency_name"),
        "award_description": first(row, "award_description", "prime_award_base_transaction_description", "subaward_description"),
        "naics": first(row, "naics", "naics_code", "naics_code_first_non_empty"),
        "psc": first(row, "psc", "product_or_service_code", "product_or_service_code_first_non_empty"),
        "award_date": first(row, "award_date", "first_action_date", "prime_first_action_date", "subaward_action_date"),
        "extent_competed": first(row, "extent_competed", "extent_competed_first_non_empty"),
        "solicitation_procedures": first(row, "solicitation_procedures", "solicitation_procedures_first_non_empty"),
        "set_aside": first(row, "set_aside", "type_of_set_aside", "type_of_set_aside_first_non_empty"),
        "number_of_offers": first(row, "number_of_offers", "number_of_offers_received"),
        "subaward_amount": first(row, "subaward_amount", "raw_subaward_amount", "_subaward_amount"),
        "same_award_prime_total": first(row, "prime_award_total_for_matched_key", "best_available_prime_value", "prime_current_total_value_of_award"),
        "recipient_uei": first(row, "recipient_uei", "recipient_uei_first_non_empty", "entity_uei"),
        "prime_uei": first(row, "prime_uei", "prime_awardee_uei"),
        "subawardee_uei": first(row, "subawardee_uei"),
        "source_file": source_file,
        "raw_candidate_type": first(row, "candidate_type"),
        "_raw": row,
    }


def raw_prime_rows(raw_dir: Path) -> Iterable[dict[str, Any]]:
    if not raw_dir.exists():
        return []
    for zip_path in sorted(raw_dir.glob("*.zip")):
        with zipfile.ZipFile(zip_path) as zf:
            for name in zf.namelist():
                if "PrimeTransactions" not in name or not name.endswith(".csv"):
                    continue
                with zf.open(name) as raw:
                    text = (line.decode("utf-8-sig", errors="replace") for line in raw)
                    yield from csv.DictReader(text)


def build_universe(input_paths: list[Path], raw_dir: Path, min_amount: float) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str, str]] = set()
    for path in input_paths:
        for row in csv_rows(path):
            normalized = normalize_universe_row(row, str(path), min_amount)
            if not normalized:
                continue
            key = (
                normalized["candidate_type"],
                norm_id(normalized["contract_award_unique_key"] or normalized["piid"]),
                norm_name(normalized["recipient_or_prime"]),
                norm_name(normalized["subawardee"]),
            )
            if key in seen:
                continue
            seen.add(key)
            rows.append(normalized)
    if not rows:
        for row in raw_prime_rows(raw_dir):
            normalized = normalize_universe_row(row, str(raw_dir), min_amount)
            if normalized:
                rows.append(normalized)
    return sorted(rows, key=lambda r: (-parse_amount(r.get("amount_at_issue")), r.get("recipient_or_prime", "")))


def load_comet_evidence(paths: Iterable[Path]) -> dict[str, list[dict[str, Any]]]:
    by_key: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for path in paths:
        for rec in jsonl_rows(path):
            keys = evidence_keys(rec)
            for key in keys:
                by_key[key].append(rec)
    return by_key


def evidence_keys(rec: dict[str, Any]) -> set[str]:
    keys: set[str] = set()
    for value in (rec.get("candidate_id"), rec.get("piid"), rec.get("prime_name"), rec.get("subawardee_name"), rec.get("entity_name")):
        text = clean_text(value)
        if text:
            keys.add(norm_id(text) if value in (rec.get("piid"), rec.get("candidate_id")) else norm_name(text))
    return keys


def evidence_for_candidate(candidate: dict[str, Any], evidence: dict[str, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    keys = {
        norm_id(candidate.get("candidate_id")),
        norm_id(candidate.get("piid")),
        norm_name(candidate.get("recipient_or_prime")),
        norm_name(candidate.get("subawardee")),
    }
    found: list[dict[str, Any]] = []
    seen: set[int] = set()
    for key in keys:
        if not key:
            continue
        for rec in evidence.get(key, []):
            marker = id(rec)
            if marker not in seen:
                found.append(rec)
                seen.add(marker)
    return found


def infer_scope_category(candidate: dict[str, Any]) -> str:
    text = " ".join(
        clean_text(candidate.get(k)).lower()
        for k in ("award_description", "naics", "psc")
    )
    patterns = [
        ("IT", r"\b(computer|software|data|cyber|cloud|information technology|it services|telecom|system)\b|^70|^7[a-z0-9]"),
        ("construction", r"\b(construction|architect|engineering|facility|building|repair|renovation)\b|^23"),
        ("medical", r"\b(medical|health|nurse|clinical|pharma|ambulance)\b|^62"),
        ("maritime", r"\b(ship|vessel|marine|maritime|cutter|port|navigation)\b|^48"),
        ("logistics", r"\b(logistics|transport|warehouse|storage|supply|freight|delivery)\b"),
        ("staffing", r"\b(staff|labor|program support|management support|professional support)\b"),
        ("energy", r"\b(energy|fuel|generator|power|electric|utility)\b"),
        ("security", r"\b(security|guard|protective|surveillance|credential)\b"),
        ("disaster", r"\b(disaster|emergency|hurricane|fema|response|relief)\b"),
    ]
    for label, pattern in patterns:
        if re.search(pattern, text, re.IGNORECASE):
            return label
    return "other"


def load_known_public_adverse_records(paths: Iterable[Path]) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for path in paths:
        if not path.exists():
            continue
        if path.suffix.lower() == ".jsonl":
            rows = jsonl_rows(path)
        else:
            rows = csv_rows(path)
        for row in rows:
            source = " ".join(clean_text(row.get(k)) for k in ("source_name", "source_url", "source_type", "adverse_source_type", "official_source_url")).lower()
            if any(token in source for token in ("justice.gov", "doj", "oig", "gao", "sam", "courtlistener", "exclusion", "debar", "suspension")):
                records.append(row)
    return records


def adverse_match(candidate: dict[str, Any], records: list[dict[str, Any]]) -> dict[str, Any] | None:
    cand_names = {norm_name(candidate.get("recipient_or_prime")), norm_name(candidate.get("subawardee"))}
    cand_ids = {norm_id(candidate.get("piid")), norm_id(candidate.get("recipient_uei")), norm_id(candidate.get("prime_uei")), norm_id(candidate.get("subawardee_uei"))}
    cand_ids.discard("")
    cand_names.discard("")
    for rec in records:
        rec_names = {norm_name(rec.get("entity_name")), norm_name(rec.get("recipient_name")), norm_name(rec.get("prime_name")), norm_name(rec.get("subawardee_name"))}
        for alias in rec.get("aliases") or []:
            rec_names.add(norm_name(alias))
        rec_ids = {norm_id(rec.get("piid")), norm_id(rec.get("uei")), norm_id(rec.get("recipient_uei")), norm_id(rec.get("source_url"))}
        rec_names.discard("")
        rec_ids.discard("")
        if cand_ids & rec_ids:
            return {"match_reason": "PIID/UEI tied to known public adverse source", "record": rec}
        if cand_names & rec_names:
            return {"match_reason": "entity name tied to known public adverse source", "record": rec}
    return None


def source_quality_is_official(item: dict[str, Any]) -> bool:
    quality = clean_text(item.get("source_quality")).lower()
    url = clean_text(item.get("source_url")).lower()
    title = clean_text(item.get("source_title")).lower()
    if quality in {"official", "quasi_official"}:
        return True
    return any(token in url or token in title for token in ("usaspending.gov", "sam.gov", "fpds.gov", "gao.gov", "oversight.gov", "justice.gov", "oig.dhs.gov", "ecfr.gov", "acquisition.gov", "state.", ".gov"))


def summarize_public_evidence(records: list[dict[str, Any]]) -> dict[str, Any]:
    items: list[dict[str, Any]] = []
    negative: list[dict[str, Any]] = []
    for rec in records:
        for item in rec.get("evidence_items") or []:
            if isinstance(item, dict):
                items.append(item)
        for item in rec.get("negative_searches_completed") or []:
            if isinstance(item, dict):
                negative.append(item)
    concern_items = [i for i in items if i.get("raises_public_concern") or i.get("is_public_contradiction")]
    benign_items = [i for i in items if i.get("supports_benign_explanation")]
    negative_items = [i for i in items if clean_text(i.get("claim_type")).lower() == "negative_search"]
    return {
        "items": items,
        "concern_items": concern_items,
        "benign_items": benign_items,
        "negative_items": negative_items,
        "negative_searches_completed": negative,
        "official_concern_count": sum(1 for i in concern_items if source_quality_is_official(i)),
        "public_contradiction_count": sum(1 for i in concern_items if i.get("is_public_contradiction")),
    }


def build_network_counts(candidates: list[dict[str, Any]]) -> dict[str, Counter[str]]:
    pairs: Counter[str] = Counter()
    recipients: Counter[str] = Counter()
    naics_by_entity: dict[str, set[str]] = defaultdict(set)
    for c in candidates:
        pair = f"{norm_name(c.get('recipient_or_prime'))}->{norm_name(c.get('subawardee'))}"
        if c.get("subawardee"):
            pairs[pair] += 1
        entity = norm_name(c.get("recipient_or_prime"))
        if entity:
            recipients[entity] += 1
            if c.get("naics"):
                naics_by_entity[entity].add(clean_text(c.get("naics"))[:2])
    unrelated = Counter({entity: len(parts) for entity, parts in naics_by_entity.items() if len(parts) > 1})
    return {"pairs": pairs, "recipients": recipients, "unrelated_naics": unrelated}


def parse_year(value: Any) -> int:
    text = clean_text(value)
    match = re.search(r"(19|20)\d{2}", text)
    return int(match.group(0)) if match else 0


def add_concern(factors: list[dict[str, Any]], name: str, delta: int, family: str, evidence: str, reference: str = "local evidence", confidence: str = "medium", official: bool = False, gap_only: bool = False, thin_only: bool = False) -> None:
    if any(f["factor"] == name for f in factors):
        return
    factors.append(
        {
            "factor": name,
            "score_delta": delta,
            "source_family": family,
            "evidence": evidence,
            "source_reference": reference,
            "confidence": confidence,
            "official_or_quasi": official,
            "gap_only": gap_only,
            "thin_footprint_only": thin_only,
        }
    )


def extract_latent_signals(candidate: dict[str, Any], evidence_records: list[dict[str, Any]], network_counts: dict[str, Counter[str]]) -> dict[str, Any]:
    raw = candidate.get("_raw") or {}
    amount = parse_amount(candidate.get("amount_at_issue"))
    prime_total = parse_amount(candidate.get("same_award_prime_total"))
    sub_amount = parse_amount(candidate.get("subaward_amount"))
    desc = clean_text(candidate.get("award_description"))
    comp_text = " ".join(
        clean_text(v)
        for v in (
            candidate.get("extent_competed"),
            candidate.get("solicitation_procedures"),
            candidate.get("set_aside"),
            raw.get("sole_source_or_no_bid_flag"),
            raw.get("flag_sole_source"),
            raw.get("flag_not_competed"),
            raw.get("flag_one_offer"),
        )
    ).lower()
    public = summarize_public_evidence(evidence_records)
    scope = infer_scope_category(candidate)
    factors: list[dict[str, Any]] = []

    if public["public_contradiction_count"]:
        item = next(i for i in public["concern_items"] if i.get("is_public_contradiction"))
        add_concern(factors, "official_public_record_contradiction", 30, "public_evidence", clean_text(item.get("finding")), clean_text(item.get("source_url")) or "comet evidence", clean_text(item.get("confidence")) or "medium", source_quality_is_official(item))

    if amount > 10_000_000 and not public["benign_items"] and ("capability" in clean_text(raw.get("flags_fired")).lower() or "capability" in clean_text(raw.get("anomaly_categories")).lower()):
        add_concern(factors, "no_relevant_capability_evidence_over_10m", 25, "public_review", "Prior public-review fields flag capability or public-footprint gap for an award over $10M.", candidate.get("source_file", "local candidate row"), "medium", False, gap_only=True)

    award_year = parse_year(candidate.get("award_date"))
    incorporation_year = parse_year(first(raw, "incorporation_date"))
    if award_year and incorporation_year and incorporation_year >= award_year:
        add_concern(factors, "state_registration_timing_issue", 25, "state_registration", f"Incorporation year {incorporation_year} is not before award year {award_year}.", candidate.get("source_file", "local candidate row"), "medium", True)

    sam_status = " ".join((first(raw, "sam_entity_status"), first(raw, "sam_exclusion_match"))).lower()
    if "inactive" in sam_status or ("exclusion" in sam_status and "no" not in sam_status):
        add_concern(factors, "sam_status_timing_or_exclusion_issue", 25, "sam_or_exclusion", f"Local SAM/exclusion field requires review: {sam_status}.", candidate.get("source_file", "local candidate row"), "medium", True)

    license_text = " ".join(clean_text(raw.get(k)) for k in ("license_registry", "public_records_needed", "negative_searches_to_run", "capability_questions")).lower()
    if scope in {"medical", "maritime", "energy", "security"} and "license" in license_text and any(token in license_text for token in ("no matching", "not found", "needed")):
        add_concern(factors, "required_license_not_found", 25, "public_review", "Loaded public-review fields identify unresolved license/certification checks for regulated scope.", candidate.get("source_file", "local candidate row"), "medium", False)

    address_type = " ".join((first(raw, "address_property_type"), first(raw, "google_maps_observation"))).lower()
    if amount > 5_000_000 and any(token in address_type for token in ("residential", "virtual", "po box", "mailbox")):
        add_concern(factors, "residential_virtual_or_pobox_large_award", 20, "operating_footprint", f"Address/footprint field says: {address_type}.", candidate.get("source_file", "local candidate row"), "medium", False, thin_only=True)

    sole_source = any(token in comp_text for token in ("sole", "not competed", "one source", "one offer", "no-bid", "no bid")) or parse_bool(raw.get("flag_one_offer"))
    if sole_source:
        add_concern(factors, "sole_source_or_one_offer", 20 if not public["benign_items"] else 8, "award_competition", "Competition fields indicate sole-source, one-source, one-offer, no-bid, or not-competed pathway.", candidate.get("source_file", "local candidate row"), "high", True)

    emergency_text = " ".join((desc, clean_text(candidate.get("dhs_component")), clean_text(raw.get("why_flagged_plain_english")))).lower()
    if any(token in emergency_text for token in ("urgent", "emergency", "hurricane", "disaster", "border", "surge", "migrant", "detention")):
        add_concern(factors, "urgent_disaster_or_border_context", 10, "award_context", "Description/component/context contains urgent, disaster, or border-security terms.", candidate.get("source_file", "local candidate row"), "medium", True)

    if amount > 10_000_000 and (not desc or len(desc) < 30 or desc.lower() in {"support services", "professional services", "services"}):
        add_concern(factors, "vague_description_high_amount", 15, "award_description", "Award description is blank, generic, or very short for an award over $10M.", candidate.get("source_file", "local candidate row"), "medium", True, gap_only=True)

    if parse_bool(raw.get("flag_many_modifications")) or "many_modifications" in clean_text(raw.get("flags_fired")).lower():
        add_concern(factors, "large_or_many_modifications", 10, "award_pattern", "Loaded candidate flags many modifications.", candidate.get("source_file", "local candidate row"), "medium", True)

    recipient_norm = norm_name(candidate.get("recipient_or_prime"))
    if network_counts["unrelated_naics"].get(recipient_norm, 0) >= 2:
        add_concern(factors, "multiple_dhs_awards_unrelated_naics", 20, "network_pattern", "Same entity appears across multiple DHS candidates with different NAICS families.", "local candidate universe", "medium", True)
    if candidate.get("subawardee"):
        pair = f"{recipient_norm}->{norm_name(candidate.get('subawardee'))}"
        if network_counts["pairs"].get(pair, 0) >= 2 or parse_amount(first(raw, "repeated_partner_count")) >= 2:
            add_concern(factors, "same_prime_subawardee_pair_repeated", 20, "network_pattern", "Same prime/subawardee pair repeats across loaded DHS candidates.", "local candidate universe", "medium", True)

    if candidate["candidate_type"] == "relationship_subaward" and sub_amount >= 1_000_000 and ("capability" in clean_text(raw.get("flags_fired")).lower() or not public["benign_items"]):
        add_concern(factors, "large_subaward_with_capability_gap", 15, "relationship_subaward", "Relationship candidate uses subaward amount over $1M and has unresolved capability/workshare review signal.", candidate.get("source_file", "local candidate row"), "medium", True)

    if not public["benign_items"] and not any(clean_text(raw.get(k)) for k in ("wayback_website_history", "claimed_client_partner_check", "usaspending_full_history")):
        add_concern(factors, "no_website_capability_or_past_performance", 15, "public_footprint", "No loaded website, capability statement, or public past-performance support found.", candidate.get("source_file", "local candidate row"), "low", False, gap_only=True, thin_only=True)

    footprint_text = " ".join(clean_text(raw.get(k)) for k in ("google_maps_observation", "wayback_website_history", "claimed_client_partner_check", "analyst_notes")).lower()
    if not public["benign_items"] and not any(token in footprint_text for token in ("linkedin", "jobs", "office", "facility", "employees")):
        add_concern(factors, "no_jobs_linkedin_or_office_footprint", 10, "operating_footprint", "No loaded jobs, LinkedIn, office, facility, or employee footprint support found.", candidate.get("source_file", "local candidate row"), "low", False, gap_only=True, thin_only=True)

    return {
        "clean_amount_provenance": candidate.get("amount_reconciliation_status", "").lower() not in {"mismatch", "unresolved"} and amount >= 1_000_000,
        "amount_over_1m": amount >= 1_000_000,
        "relationship_amount_over_1m": candidate["candidate_type"] == "relationship_subaward" and sub_amount >= 1_000_000,
        "prime_total_over_10m": prime_total >= 10_000_000,
        "amount_is_not_entity_aggregate": candidate["candidate_type"] != "entity_profile" and bool(candidate.get("piid") or candidate.get("contract_award_unique_key")),
        "sole_source_or_one_offer": sole_source,
        "not_competed": "not competed" in comp_text,
        "urgent_or_emergency_language": any(token in emergency_text for token in ("urgent", "emergency")),
        "disaster_or_border_security_context": any(token in emergency_text for token in ("disaster", "hurricane", "border", "detention", "migrant")),
        "vague_description_high_amount": any(f["factor"] == "vague_description_high_amount" for f in factors),
        "large_modification_or_many_modifications": any(f["factor"] == "large_or_many_modifications" for f in factors),
        "set_aside_type": candidate.get("set_aside", ""),
        "award_scope_category": scope,
        "concern_factors": factors,
        "public_evidence_summary": public,
    }
