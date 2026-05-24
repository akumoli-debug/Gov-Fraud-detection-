"""Automated SAM.gov public-document acquisition for selected candidates."""

from __future__ import annotations

import csv
import json
import os
import subprocess
import time
import urllib.parse
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from src.reviewer.document_file_naming import build_document_filename, normalize_source_type, safe_entity_name, sidecar_path_for, unique_path
from src.reviewer.latent_signal_extractors import clean_text, parse_bool
from src.reviewer.pdf_text_extraction import write_pdf_sidecar
from src.reviewer.sam_api_client import SamApiClient, SamApiError, classify_contract_award_context, extract_contract_award_fields
from src.reviewer.source_note_writer import write_source_note


MANIFEST_FIELDS = [
    "candidate_id",
    "rank",
    "entity",
    "piid",
    "source_type",
    "source_name",
    "direct_or_related",
    "query",
    "url",
    "local_path",
    "sidecar_path",
    "match_confidence",
    "parse_status",
    "attachment_classification",
    "evidence_use",
    "notes",
]

FAILURE_FIELDS = [
    "candidate_id",
    "rank",
    "entity",
    "piid",
    "query",
    "attempted_source",
    "error_type",
    "error_message",
    "manual_next_step",
]


def run_autocollect(
    acquisition_plan: Path,
    output_root: Path,
    manifest_dir: Path,
    *,
    top_n: int = 25,
    mode: str = "public-only",
    dry_run: bool = False,
    rerun_core: bool = False,
    max_api_results: int = 10,
    include_benign: bool = False,
    no_download_attachments: bool = False,
    sleep_seconds: float = 0.5,
    client: SamApiClient | None = None,
    run_core_command: list[str] | None = None,
    raw_dir: Path | None = None,
) -> dict[str, Any]:
    if mode != "public-only":
        raise ValueError("Only public-only mode is supported.")
    output_root.mkdir(parents=True, exist_ok=True)
    manifest_dir.mkdir(parents=True, exist_ok=True)
    ensure_public_document_dirs(output_root)
    candidates = select_candidates(read_acquisition_plan(acquisition_plan), top_n=top_n, include_benign=include_benign)
    sam_client = client or SamApiClient(os.environ.get("SAM_API_KEY", ""))
    manifest_rows: list[dict[str, str]] = []
    failure_rows: list[dict[str, str]] = []
    notes_written: list[str] = []
    for candidate in candidates:
        details = note_details()
        queries = build_query_attempts(candidate)
        details["queries_attempted"].extend(query["query"] for query in queries)
        if dry_run:
            for query in queries:
                manifest_rows.append(manifest_row(candidate, "planned_query", "SAM.gov", "planned", query["query"], "", "", "", "dry_run", "", "query_plan", "Dry run; no API call or download attempted."))
            write_candidate_note(output_root, candidate, details)
            notes_written.append(note_path(output_root, candidate))
            continue
        if not sam_client.has_key():
            for query in queries:
                manifest_rows.append(manifest_row(candidate, "planned_query", "SAM.gov", "planned", query["query"], "", "", "", "api_key_missing", "", "query_plan", "SAM_API_KEY missing; query recorded for manual/API rerun."))
            add_failure(failure_rows, candidate, "", "SAM.gov APIs", "missing_api_key", "SAM_API_KEY is not set", manual_next_step(candidate, "Set SAM_API_KEY or collect SAM notice/entity/award/exclusion records manually."))
            details["failures"].append("SAM_API_KEY missing; manual fallback required for SAM API collection.")
            write_candidate_note(output_root, candidate, details)
            notes_written.append(note_path(output_root, candidate))
            continue
        collect_opportunities(sam_client, candidate, queries, output_root, manifest_rows, failure_rows, details, max_api_results=max_api_results, no_download_attachments=no_download_attachments, sleep_seconds=sleep_seconds)
        collect_awards(sam_client, candidate, output_root, manifest_rows, failure_rows, details, max_api_results=max_api_results, sleep_seconds=sleep_seconds, raw_dir=raw_dir or Path("data/raw"))
        collect_entities(sam_client, candidate, output_root, manifest_rows, failure_rows, details, max_api_results=max_api_results, sleep_seconds=sleep_seconds)
        collect_exclusions(sam_client, candidate, output_root, manifest_rows, failure_rows, details, max_api_results=max_api_results, sleep_seconds=sleep_seconds)
        write_candidate_note(output_root, candidate, details)
        notes_written.append(note_path(output_root, candidate))
    write_csv(manifest_dir / "autocollection_manifest.csv", manifest_rows, MANIFEST_FIELDS)
    write_csv(manifest_dir / "autocollection_failures.csv", failure_rows, FAILURE_FIELDS)
    manual_tasks = build_manual_fallback_tasks(failure_rows)
    (manifest_dir / "manual_fallback_tasks.md").write_text(manual_tasks, encoding="utf-8")
    summary = build_summary(candidates, manifest_rows, failure_rows, notes_written, manifest_dir)
    write_summary(manifest_dir / "autocollection_summary.md", summary)
    if rerun_core and not dry_run:
        subprocess.run(run_core_command or ["python3", "workflows/run_core_procurement_integrity_pipeline.py", "--raw-dir", "data/raw", "--output-dir", "outputs/core_review", "--min-amount", "1000000", "--top-n", "50"], check=False)
    return summary


def read_acquisition_plan(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8-sig") as fh:
        return list(csv.DictReader(fh))


def select_candidates(rows: list[dict[str, Any]], *, top_n: int, include_benign: bool = False) -> list[dict[str, Any]]:
    deduped: dict[str, dict[str, Any]] = {}
    for row in rows:
        if not include_benign and clean_text(row.get("final_route")) == "benign_explanation_confirmed":
            continue
        key = clean_text(row.get("candidate_id")) or f"{row.get('acquisition_priority_rank')}|{row.get('PIID')}|{row.get('entity')}"
        existing = deduped.get(key, {})
        merged = dict(existing)
        merged.update({k: v for k, v in row.items() if clean_text(v)})
        deduped[key] = merged
    candidates = list(deduped.values())
    selected = [row for row in candidates if parse_bool(row.get("selected_for_manual_collection"))]
    pool = selected or candidates
    pool.sort(key=lambda row: (_rank_int(row), clean_text(row.get("entity"))))
    return pool[:top_n]


def build_query_attempts(candidate: dict[str, Any]) -> list[dict[str, str]]:
    piid = clean_text(candidate.get("PIID") or candidate.get("piid"))
    entity = clean_text(candidate.get("entity") or candidate.get("recipient") or candidate.get("recipient_or_prime"))
    component = clean_text(candidate.get("DHS component") or candidate.get("dhs_component") or candidate.get("agency/component"))
    referenced_idv = clean_text(candidate.get("referenced_idv") or candidate.get("referenced IDV") or candidate.get("referenced_idv_piid"))
    naics = clean_text(candidate.get("NAICS") or candidate.get("naics"))
    psc = clean_text(candidate.get("PSC") or candidate.get("psc"))
    attempts: list[dict[str, str]] = []
    if piid:
        attempts.append({"purpose": "exact_piid", "query": piid})
        if entity:
            attempts.append({"purpose": "piid_entity", "query": f'"{piid}" "{entity}"'})
    if referenced_idv:
        attempts.append({"purpose": "referenced_idv", "query": referenced_idv})
    if entity and component:
        attempts.append({"purpose": "entity_component", "query": f'"{entity}" "{component}"'})
    for term in ("sole source", "J&A", "justification", "intent to sole source", "sources sought", "RFI"):
        if entity:
            attempts.append({"purpose": normalize_source_type(term), "query": f'"{entity}" "{term}"'})
    if component and naics:
        attempts.append({"purpose": "naics_component", "query": f'"{component}" "{naics}"'})
    if component and psc:
        attempts.append({"purpose": "psc_component", "query": f'"{component}" "{psc}"'})
    seen: set[str] = set()
    unique: list[dict[str, str]] = []
    for attempt in attempts:
        if attempt["query"] not in seen:
            unique.append(attempt)
            seen.add(attempt["query"])
    return unique


def candidate_value(candidate: dict[str, Any], *keys: str) -> str:
    for key in keys:
        value = clean_text(candidate.get(key))
        if value:
            return value
    return ""


def candidate_piid(candidate: dict[str, Any]) -> str:
    return candidate_value(candidate, "PIID", "piid", "award_id_piid", "prime_award_piid")


def candidate_referenced_idv(candidate: dict[str, Any]) -> str:
    return candidate_value(candidate, "referenced_idv", "referenced IDV", "referenced_idv_piid", "parent_award_id_piid", "prime_award_parent_piid")


def candidate_entity(candidate: dict[str, Any]) -> str:
    return candidate_value(candidate, "entity", "recipient", "recipient_or_prime", "recipient_name", "prime_awardee_name")


def candidate_uei(candidate: dict[str, Any]) -> str:
    return candidate_value(candidate, "UEI", "uei", "ueiSAM", "recipient_uei", "prime_uei", "awardeeUniqueEntityId")


def candidate_cage(candidate: dict[str, Any]) -> str:
    return candidate_value(candidate, "CAGE", "cage", "cageCode", "recipient_cage_code", "awardeeCageCode")


def candidate_signed_date(candidate: dict[str, Any]) -> str:
    return candidate_value(candidate, "date_signed", "action_date", "prime_award_base_action_date", "award_date", "base_action_date")


def collect_opportunities(
    client: SamApiClient,
    candidate: dict[str, Any],
    queries: list[dict[str, str]],
    output_root: Path,
    manifest_rows: list[dict[str, str]],
    failure_rows: list[dict[str, str]],
    details: dict[str, Any],
    *,
    max_api_results: int,
    no_download_attachments: bool,
    sleep_seconds: float,
) -> None:
    found_notice = False
    found_attachment = False
    exact_match = False
    seen_notices: set[str] = set()
    seen_attachments: set[str] = set()
    for query in queries:
        try:
            results = client.search_opportunities(
                query["query"],
                max_results=max_api_results,
                piid=candidate_piid(candidate),
                referenced_idv=candidate_referenced_idv(candidate),
                entity=candidate_entity(candidate),
                naics=clean_text(candidate.get("NAICS") or candidate.get("naics")),
                psc=clean_text(candidate.get("PSC") or candidate.get("psc")),
                signed_date=candidate_signed_date(candidate),
            )
            append_last_attempt_urls(details, client)
        except SamApiError as exc:
            add_failure(failure_rows, candidate, query["query"], "SAM opportunities", "api_error", str(exc), manual_next_step(candidate, "Search SAM Contract Opportunities manually by PIID, entity, and J&A/sole-source terms."))
            details["failures"].append(f"SAM opportunities query failed: {query['query']} ({exc})")
            continue
        if sleep_seconds:
            time.sleep(sleep_seconds)
        for idx, result in enumerate(results, start=1):
            notice_key = notice_name(result) or json.dumps(result, sort_keys=True)
            if notice_key in seen_notices:
                continue
            seen_notices.add(notice_key)
            found_notice = True
            direct = direct_or_related(result, candidate)
            exact_match = exact_match or direct == "direct"
            json_path, txt_path = save_json_and_txt(output_root / "sam_notices", candidate, "sam_notice", idx, result, opportunity_text(result))
            manifest_rows.append(manifest_row(candidate, "sam_notice", notice_name(result), direct, query["query"], result_url(result), str(json_path), str(txt_path), "json_saved", "", "notice_metadata", "SAM opportunity metadata saved."))
            details["results_found"].append(f"SAM opportunity: {notice_name(result)}")
            details["notices_saved"].append(str(json_path))
            for url in attachment_links(result):
                if url in seen_attachments:
                    continue
                seen_attachments.add(url)
                found_attachment = True
                classification = classify_attachment(url)
                if no_download_attachments:
                    manifest_rows.append(manifest_row(candidate, "attachment", url, direct, query["query"], url, "", "", "download_skipped", classification, "attachment_link", "Attachment link exposed; download disabled."))
                    continue
                download_attachment(client, candidate, output_root, manifest_rows, failure_rows, details, url, classification, direct, query["query"])
    if not found_notice:
        add_failure(failure_rows, candidate, "", "SAM opportunities", "exact_piid_not_found", "No SAM opportunity result returned by API queries.", manual_next_step(candidate, "Search SAM.gov Contract Opportunities manually by PIID, entity, and J&A/sole-source terms."))
        details["failures"].append("No SAM opportunity result found.")
    elif not found_attachment:
        add_failure(failure_rows, candidate, "", "SAM opportunities attachments", "attachments_not_exposed", "Opportunity metadata found but no public attachment links were exposed.", manual_next_step(candidate, "Open the SAM notice manually and check attachments/links."))
        details["failures"].append("SAM opportunity found but attachments were not exposed through API response.")
    details["exact_piid_match_found"] = "yes" if exact_match else "no"


def append_last_attempt_urls(details: dict[str, Any], client: Any) -> None:
    for attempt in getattr(client, "last_attempts", []) or []:
        details["api_endpoints"].append(clean_text(getattr(attempt, "redacted_url", "")))


def collect_awards(client: SamApiClient, candidate: dict[str, Any], output_root: Path, manifest_rows: list[dict[str, str]], failure_rows: list[dict[str, str]], details: dict[str, Any], *, max_api_results: int, sleep_seconds: float, raw_dir: Path) -> None:
    piid = candidate_piid(candidate)
    referenced_idv = candidate_referenced_idv(candidate)
    entity = candidate_entity(candidate)
    uei = candidate_uei(candidate)
    cage = candidate_cage(candidate)
    try:
        results = client.search_contract_awards(piid=piid, referenced_idv=referenced_idv, uei=uei, cage=cage, legal_name=entity, signed_date=candidate_signed_date(candidate), max_results=max_api_results)
        append_last_attempt_urls(details, client)
    except SamApiError as exc:
        add_failure(failure_rows, candidate, piid, "SAM contract awards", "api_error", str(exc), manual_next_step(candidate, "Search SAM Contract Awards manually by PIID, referenced IDV, UEI, CAGE, and legal name."))
        details["failures"].append(f"SAM award query failed: {exc}")
        return
    if sleep_seconds:
        time.sleep(sleep_seconds)
    if not results:
        local_record = find_local_award_record(candidate, raw_dir)
        if local_record:
            payload = {"source_type": "local_usaspending_or_fpds_export", "evidence_use": "award_linkage_only", "manual_next_step": "Verify in SAM Contract Awards UI or Data Bank.", "record": local_record}
            json_path, txt_path = save_json_and_txt(output_root / "other", candidate, "local_usaspending_or_fpds_export", 1, payload, award_text(local_record))
            manifest_rows.append(manifest_row(candidate, "local_usaspending_or_fpds_export", piid or "local award", "direct", piid, "", str(json_path), str(txt_path), "json_saved", "", "award_linkage_only", "Local raw award export saved because SAM Contract Awards API returned no record; verify in SAM Contract Awards UI or Data Bank."))
            details["award_records_saved"].append(str(json_path))
            add_failure(failure_rows, candidate, piid, "SAM contract awards", "sam_award_api_zero_local_award_available", "SAM Contract Awards API returned zero but local raw USAspending/FPDS export contains the award.", manual_next_step(candidate, "Verify in SAM Contract Awards UI or Data Bank."))
            return
        add_failure(failure_rows, candidate, piid, "SAM contract awards", "award_not_found", "No contract award record returned.", manual_next_step(candidate, "Search SAM Contract Awards manually by PIID, referenced IDV, UEI, CAGE, and legal name."))
        return
    for idx, result in enumerate(results, start=1):
        relationship = classify_result_relationship(result, candidate)
        direct = direct_or_related_from_match(relationship)
        evidence_use = classify_contract_award_context(result)
        json_path, txt_path = save_json_and_txt(output_root / "other", candidate, "sam_award", idx, result, award_text(result))
        manifest_rows.append(manifest_row(candidate, "sam_award", piid or "award", direct, piid, result_url(result), str(json_path), str(txt_path), "json_saved", "", evidence_use, f"SAM contract award metadata saved; match={relationship}."))
        details["award_records_saved"].append(str(json_path))


def collect_entities(client: SamApiClient, candidate: dict[str, Any], output_root: Path, manifest_rows: list[dict[str, str]], failure_rows: list[dict[str, str]], details: dict[str, Any], *, max_api_results: int, sleep_seconds: float) -> None:
    entity = candidate_entity(candidate)
    uei = candidate_uei(candidate)
    cage = candidate_cage(candidate)
    try:
        results = client.search_entities(legal_name=entity, uei=uei, cage=cage, max_results=max_api_results)
        append_last_attempt_urls(details, client)
    except SamApiError as exc:
        add_failure(failure_rows, candidate, uei or cage or entity, "SAM entity", "api_error", str(exc), manual_next_step(candidate, "Search SAM Entity Information manually by UEI, CAGE, or legal business name."))
        details["failures"].append(f"SAM entity query failed: {exc}")
        return
    if sleep_seconds:
        time.sleep(sleep_seconds)
    if not results:
        add_failure(failure_rows, candidate, uei or cage or entity, "SAM entity", "entity_not_found", "No public entity record returned.", manual_next_step(candidate, "Search SAM Entity Information manually by UEI, CAGE, or legal business name."))
        return
    for idx, result in enumerate(results, start=1):
        relationship = classify_result_relationship(result, candidate)
        json_path, txt_path = save_json_and_txt(output_root / "state_entities", candidate, "sam_entity_profile", idx, result, entity_text(result))
        manifest_rows.append(manifest_row(candidate, "sam_entity", entity, direct_or_related_from_match(relationship), uei or cage or entity, result_url(result), str(json_path), str(txt_path), "json_saved", "", "entity_metadata", f"SAM entity profile metadata saved as entity context; match={relationship}."))
        details["entity_records_saved"].append(str(json_path))


def collect_exclusions(client: SamApiClient, candidate: dict[str, Any], output_root: Path, manifest_rows: list[dict[str, str]], failure_rows: list[dict[str, str]], details: dict[str, Any], *, max_api_results: int, sleep_seconds: float) -> None:
    entity = candidate_entity(candidate)
    uei = candidate_uei(candidate)
    cage = candidate_cage(candidate)
    query = uei or cage or entity
    try:
        results = client.search_exclusions(legal_name=entity, uei=uei, cage=cage, max_results=max_api_results)
        append_last_attempt_urls(details, client)
    except SamApiError as exc:
        add_failure(failure_rows, candidate, query, "SAM exclusions", "api_error", str(exc), manual_next_step(candidate, "Search SAM exclusions manually by UEI, CAGE, or legal name."))
        details["failures"].append(f"SAM exclusions query failed: {exc}")
        return
    if sleep_seconds:
        time.sleep(sleep_seconds)
    details["exclusion_searches"].append(f"{query}: {len(results)} result(s)")
    payload = {"query": query, "results": results, "negative_evidence_note": "No result is negative evidence only, not concern evidence."}
    json_path, txt_path = save_json_and_txt(output_root / "other", candidate, "sam_exclusions", 1, payload, exclusions_text(payload))
    manifest_rows.append(manifest_row(candidate, "sam_exclusions", entity, "related", query, "", str(json_path), str(txt_path), "json_saved", "", "negative_evidence_context", "SAM exclusion lookup saved; no-result is negative evidence only."))


def download_attachment(client: SamApiClient, candidate: dict[str, Any], output_root: Path, manifest_rows: list[dict[str, str]], failure_rows: list[dict[str, str]], details: dict[str, Any], url: str, classification: str, direct: str, query: str) -> None:
    try:
        downloaded = client.download(url)
    except SamApiError as exc:
        add_failure(failure_rows, candidate, query, "SAM attachment", "download_error", str(exc), f"Download public attachment manually: {url}")
        details["failures"].append(f"Attachment download failed: {url} ({exc})")
        return
    folder = attachment_folder(output_root, classification)
    extension = extension_from_url_or_type(url, downloaded.content_type)
    path = unique_path(folder / build_document_filename(candidate.get("acquisition_priority_rank"), candidate.get("entity"), candidate.get("PIID"), classification, extension))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(downloaded.content)
    sidecar = ""
    parse_status = "downloaded"
    if path.suffix.lower() == ".pdf":
        sidecar_path = sidecar_path_for(path)
        result = write_pdf_sidecar(path, sidecar_path)
        parse_status = clean_text(result.get("parse_status")) or "pdf_downloaded_text_extraction_failed"
        sidecar = str(sidecar_path) if sidecar_path.exists() else ""
    manifest_rows.append(manifest_row(candidate, "attachment", url, direct, query, url, str(path), sidecar, parse_status, classification, "source_attachment", "Public SAM attachment downloaded."))
    details["attachments_saved"].append(str(path))


def classify_attachment(value: str) -> str:
    text = clean_text(value).lower().replace("_", " ").replace("-", " ")
    parts = [part for part in text.replace("\\", "/").split("/") if part]
    basename = parts[-1] if parts else text
    if any(term in text for term in ("j&a", "j and a", "justification and approval", "justification")) or basename.startswith("ja.") or " ja." in basename:
        if "limited" in text:
            return "limited_source_justification"
        if "sole" in text:
            return "sole_source_justification"
        return "ja"
    if "limited source" in text:
        return "limited_source_justification"
    if "sole source" in text or "intent to sole" in text:
        return "sole_source_justification"
    if "pws" in text or "performance work statement" in text:
        return "pws"
    if "sow" in text or "statement of work" in text:
        return "sow"
    if "sources sought" in text:
        return "sources_sought"
    if "rfi" in text or "request for information" in text:
        return "rfi"
    if "award" in text and "notice" in text:
        return "award_notice"
    if "amendment" in text:
        return "amendment"
    if "solicitation" in text:
        return "solicitation"
    return "other_attachment"


def attachment_folder(output_root: Path, classification: str) -> Path:
    if classification in {"ja", "limited_source_justification", "sole_source_justification"}:
        return output_root / "justifications"
    if classification in {"rfi", "sources_sought"}:
        return output_root / "forecasts"
    return output_root / "sam_notices"


def direct_or_related(result: dict[str, Any], candidate: dict[str, Any]) -> str:
    return direct_or_related_from_match(classify_result_relationship(result, candidate))


def direct_or_related_from_match(match: str) -> str:
    return "direct" if match == "direct_exact_piid_match" else "related"


def classify_result_relationship(result: dict[str, Any], candidate: dict[str, Any]) -> str:
    piid = candidate_piid(candidate).upper()
    referenced = candidate_referenced_idv(candidate).upper()
    uei = candidate_uei(candidate).upper()
    cage = candidate_cage(candidate).upper()
    entity = normalize_name(candidate_entity(candidate))
    fields = extract_contract_award_fields(result)
    result_piid = clean_text(fields.get("piid")).upper()
    result_referenced = clean_text(fields.get("referenced_idv")).upper()
    result_uei = clean_text(fields.get("uei")).upper()
    result_cage = clean_text(fields.get("cage")).upper()
    result_entity = normalize_name(fields.get("awardee_name") or find_nested_value(result, "legalBusinessName"))
    if piid and result_piid == piid:
        return "direct_exact_piid_match"
    if referenced and result_referenced == referenced:
        if entity and result_entity == entity and result_piid and result_piid != piid:
            return "related_award_family_context"
        return "direct_exact_referenced_idv_match"
    if uei and result_uei == uei:
        return "direct_exact_uei_match"
    if cage and result_cage == cage:
        return "direct_exact_cage_match"
    if entity and result_entity == entity:
        return "entity_name_match"
    haystack = json.dumps(result, sort_keys=True).upper()
    if piid and piid in haystack:
        return "direct_exact_piid_match"
    if referenced and referenced in haystack:
        return "related_award_family_context"
    if entity and entity in normalize_name(haystack):
        return "entity_name_match"
    return "unrelated_name_match"


def normalize_name(value: Any) -> str:
    text = clean_text(value).upper()
    for token in (",", ".", " LLC", " INC", " L.P", " LP", " CORP", " CORPORATION"):
        text = text.replace(token, "")
    return " ".join(text.split())


def attachment_links(result: dict[str, Any]) -> list[str]:
    links = result.get("resourceLinks") or result.get("resourceLink") or []
    if isinstance(links, str):
        return [links]
    if isinstance(links, list):
        return [clean_text(link) for link in links if clean_text(link)]
    return []


def result_url(result: dict[str, Any]) -> str:
    for key in ("uiLink", "url", "description", "additionalInfoLink"):
        if clean_text(result.get(key)):
            return clean_text(result.get(key))
    links = result.get("links")
    if isinstance(links, list):
        for link in links:
            if isinstance(link, dict) and clean_text(link.get("href")):
                return clean_text(link.get("href"))
    return ""


def notice_name(result: dict[str, Any]) -> str:
    return clean_text(result.get("noticeId") or result.get("solicitationNumber") or result.get("title") or "SAM opportunity")


def save_json_and_txt(folder: Path, candidate: dict[str, Any], source_type: str, index: int, payload: dict[str, Any], text: str) -> tuple[Path, Path]:
    folder.mkdir(parents=True, exist_ok=True)
    typed = source_type if index == 1 else f"{source_type}_{index}"
    json_path = unique_path(folder / build_document_filename(candidate.get("acquisition_priority_rank"), candidate.get("entity"), candidate.get("PIID"), typed, ".json"))
    txt_path = json_path.with_suffix(".txt")
    json_path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    txt_path.write_text(text.rstrip() + "\n", encoding="utf-8")
    return json_path, txt_path


def opportunity_text(result: dict[str, Any]) -> str:
    return "\n".join(
        [
            f"Notice ID: {clean_text(result.get('noticeId'))}",
            f"Title: {clean_text(result.get('title'))}",
            f"Solicitation Number: {clean_text(result.get('solicitationNumber'))}",
            f"Agency: {clean_text(result.get('department') or result.get('fullParentPathName'))}",
            f"Office: {clean_text(result.get('office'))}",
            f"Posted Date: {clean_text(result.get('postedDate'))}",
            f"Response Date: {clean_text(result.get('responseDeadLine'))}",
            f"Notice Type: {clean_text(result.get('type') or result.get('baseType'))}",
            f"Description: {clean_text(result.get('description'))}",
            f"Set-Aside: {clean_text(result.get('typeOfSetAsideDescription') or result.get('setAside'))}",
            f"NAICS: {clean_text(result.get('naicsCode'))}",
            f"PSC: {clean_text(result.get('classificationCode'))}",
            f"Archive Date: {clean_text(result.get('archiveDate'))}",
            f"UI Link: {clean_text(result.get('uiLink'))}",
            f"Resource Links: {'; '.join(attachment_links(result))}",
        ]
    )


def award_text(result: dict[str, Any]) -> str:
    fields = extract_contract_award_fields(result)
    if any(fields.values()):
        return "\n".join(
            [
                "SAM Contract Award",
                f"PIID: {fields.get('piid')}",
                f"Referenced IDV: {fields.get('referenced_idv')}",
                f"Awardee: {fields.get('awardee_name')}",
                f"UEI: {fields.get('uei')}",
                f"CAGE: {fields.get('cage')}",
                f"Award Type: {fields.get('award_type')}",
                f"Total Contract Value: {fields.get('total_contract_value')}",
                f"NAICS: {fields.get('naics')}",
                f"PSC: {fields.get('psc')}",
                f"Contract Opportunities Notice: {fields.get('contract_opportunities_notice')}",
                f"Competition: {fields.get('competition')}",
                f"Number of Offers: {fields.get('number_of_offers')}",
                f"Set-Aside: {fields.get('set_aside')}",
                f"Evidence use: {classify_contract_award_context(result)}",
            ]
        )
    return flatten_summary(
        "SAM Contract Award",
        result,
        ("piid", "referencedIDVPIID", "awardeeName", "awardee", "ueiSAM", "cageCode", "parent", "dollarsObligated", "totalDollarsObligated", "dateSigned", "periodOfPerformanceStartDate", "periodOfPerformanceCurrentEndDate", "naics", "psc", "extentCompeted", "numberOfOffersReceived", "typeOfSetAside", "typeOfContractPricing", "undefinitizedAction", "subcontractPlan"),
    )


def entity_text(result: dict[str, Any]) -> str:
    return flatten_summary("SAM Entity", result, ("legalBusinessName", "ueiSAM", "cageCode", "entityType", "registrationStatus", "expirationDate", "physicalAddress", "businessTypes", "naics", "psc", "entityHierarchyInformation"))


def exclusions_text(payload: dict[str, Any]) -> str:
    return f"SAM Exclusions Query: {clean_text(payload.get('query'))}\nResult count: {len(payload.get('results') or [])}\nNo-result note: no result is negative evidence only, not concern evidence.\n"


def flatten_summary(title: str, payload: dict[str, Any], fields: tuple[str, ...]) -> str:
    text = json.dumps(payload, sort_keys=True)
    lines = [title]
    for field in fields:
        lines.append(f"{field}: {find_nested_value(payload, field) or ('present' if field in text else '')}")
    return "\n".join(lines)


def find_nested_value(value: Any, key: str) -> str:
    if isinstance(value, dict):
        for current_key, current_value in value.items():
            if current_key.lower() == key.lower():
                return clean_text(current_value if not isinstance(current_value, (dict, list)) else json.dumps(current_value, sort_keys=True))
            found = find_nested_value(current_value, key)
            if found:
                return found
    if isinstance(value, list):
        for item in value:
            found = find_nested_value(item, key)
            if found:
                return found
    return ""


def extension_from_url_or_type(url: str, content_type: str) -> str:
    lowered = url.lower().split("?", 1)[0]
    for ext in (".pdf", ".docx", ".doc", ".txt", ".csv", ".json", ".html"):
        if lowered.endswith(ext):
            return ext
    if "pdf" in content_type.lower():
        return ".pdf"
    if "json" in content_type.lower():
        return ".json"
    if "html" in content_type.lower():
        return ".html"
    return ".bin"


def manifest_row(candidate: dict[str, Any], source_type: str, source_name: str, direct_or_related_value: str, query: str, url: str, local_path: str, sidecar_path: str, parse_status: str, attachment_classification: str, evidence_use: str, notes: str) -> dict[str, str]:
    return {
        "candidate_id": clean_text(candidate.get("candidate_id")),
        "rank": clean_text(candidate.get("acquisition_priority_rank") or candidate.get("rank")),
        "entity": clean_text(candidate.get("entity") or candidate.get("recipient") or candidate.get("recipient_or_prime")),
        "piid": clean_text(candidate.get("PIID") or candidate.get("piid")),
        "source_type": source_type,
        "source_name": source_name,
        "direct_or_related": direct_or_related_value,
        "query": query,
        "url": url,
        "local_path": local_path,
        "sidecar_path": sidecar_path,
        "match_confidence": "high" if direct_or_related_value == "direct" else ("medium" if direct_or_related_value == "related" else "planned"),
        "parse_status": parse_status,
        "attachment_classification": attachment_classification,
        "evidence_use": evidence_use,
        "notes": notes,
    }


def add_failure(rows: list[dict[str, str]], candidate: dict[str, Any], query: str, attempted_source: str, error_type: str, error_message: str, manual_next_step: str) -> None:
    rows.append(
        {
            "candidate_id": clean_text(candidate.get("candidate_id")),
            "rank": clean_text(candidate.get("acquisition_priority_rank") or candidate.get("rank")),
            "entity": clean_text(candidate.get("entity") or candidate.get("recipient") or candidate.get("recipient_or_prime")),
            "piid": clean_text(candidate.get("PIID") or candidate.get("piid")),
            "query": query,
            "attempted_source": attempted_source,
            "error_type": error_type,
            "error_message": error_message,
            "manual_next_step": manual_next_step,
        }
    )


def manual_next_step(candidate: dict[str, Any], instruction: str) -> str:
    urls = manual_sam_search_urls(candidate)
    if not urls:
        return instruction
    return f"{instruction} Manual URLs: " + " ; ".join(f"{label}: {url}" for label, url in urls.items())


def manual_sam_search_urls(candidate: dict[str, Any]) -> dict[str, str]:
    piid = candidate_piid(candidate)
    entity = candidate_entity(candidate)
    uei = candidate_uei(candidate)
    urls: dict[str, str] = {}
    if piid:
        urls["Contract Awards PIID"] = sam_search_url("fpds", piid)
        urls["Contract Opportunities PIID"] = sam_search_url("opp", piid)
    if entity:
        urls["Contracting Entity"] = sam_search_url("opp", entity)
        urls["Entity Information"] = sam_search_url("entity", uei or entity)
    elif uei:
        urls["Entity Information"] = sam_search_url("entity", uei)
    return urls


def sam_search_url(index: str, keywords: str) -> str:
    return "https://sam.gov/search/?" + urllib.parse.urlencode({"index": index, "keywords": keywords})


def find_local_award_record(candidate: dict[str, Any], raw_dir: Path) -> dict[str, Any]:
    piid = candidate_piid(candidate).upper()
    if not piid or not raw_dir.exists():
        return {}
    for path in sorted(raw_dir.glob("*")):
        if path.suffix.lower() == ".zip":
            found = find_local_award_record_in_zip(path, piid)
        elif path.suffix.lower() in {".csv", ".txt"}:
            found = find_local_award_record_in_csv(path, piid)
        else:
            found = {}
        if found:
            return found
    return {}


def find_local_award_record_in_zip(path: Path, piid: str) -> dict[str, Any]:
    try:
        with zipfile.ZipFile(path) as zf:
            for name in zf.namelist():
                if not name.lower().endswith((".csv", ".txt")):
                    continue
                with zf.open(name) as fh:
                    reader = csv.DictReader((line.decode("utf-8", errors="replace") for line in fh))
                    for row in reader:
                        if local_row_matches_piid(row, piid):
                            return {"local_source_archive": str(path), "local_source_member": name, **row}
    except (OSError, zipfile.BadZipFile, csv.Error):
        return {}
    return {}


def find_local_award_record_in_csv(path: Path, piid: str) -> dict[str, Any]:
    try:
        with path.open(newline="", encoding="utf-8-sig") as fh:
            for row in csv.DictReader(fh):
                if local_row_matches_piid(row, piid):
                    return {"local_source_file": str(path), **row}
    except (OSError, csv.Error, UnicodeDecodeError):
        return {}
    return {}


def local_row_matches_piid(row: dict[str, Any], piid: str) -> bool:
    for key in ("award_id_piid", "prime_award_piid", "PIID", "piid", "procurementInstrumentIdentifier"):
        if clean_text(row.get(key)).upper() == piid:
            return True
    return False


def build_manual_fallback_tasks(failure_rows: list[dict[str, str]]) -> str:
    groups = {
        "exact PIID not found": {"exact_piid_not_found", "missing_api_key"},
        "opportunity found but attachments not exposed": {"attachments_not_exposed"},
        "award record found but no J&A/notice": {"award_not_found"},
        "SAM award API zero but local raw award available": {"sam_award_api_zero_local_award_available"},
        "SAM entity lookup failed": {"entity_not_found"},
        "state registry still needed": {"state_registry_needed"},
        "regulated registry still needed": {"regulated_registry_needed"},
    }
    by_group: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in failure_rows:
        placed = False
        for group, error_types in groups.items():
            if row["error_type"] in error_types or (group.startswith("SAM entity") and row["attempted_source"] == "SAM entity"):
                by_group[group].append(row)
                placed = True
        if not placed:
            by_group["exact PIID not found"].append(row)
    lines = [
        "# Manual Fallback Tasks",
        "",
        "Public-source procurement-integrity triage only. These tasks fill collection gaps; they do not make findings.",
    ]
    for group in groups:
        lines.extend(["", f"## {group}", ""])
        rows = by_group.get(group, [])
        if not rows:
            lines.append("- No tasks.")
            continue
        for row in rows:
            lines.append(f"- Rank {row['rank']} | {row['entity']} | {row['piid']} | {row['manual_next_step']} Query: {row['query']}")
    return "\n".join(lines).rstrip() + "\n"


def build_summary(candidates: list[dict[str, Any]], manifest_rows: list[dict[str, str]], failure_rows: list[dict[str, str]], notes_written: list[str], manifest_dir: Path) -> dict[str, Any]:
    sources = Counter(row["source_type"] for row in manifest_rows)
    attachments = [row for row in manifest_rows if row["source_type"] == "attachment"]
    return {
        "candidate_count": len(candidates),
        "notices_found": sources["sam_notice"],
        "attachments_downloaded": sum(1 for row in attachments if row["local_path"]),
        "jas_downloaded": sum(1 for row in attachments if row["attachment_classification"] in {"ja", "limited_source_justification", "sole_source_justification"} and row["local_path"]),
        "award_records_found": sources["sam_award"] + sources["local_usaspending_or_fpds_export"],
        "entity_records_found": sources["sam_entity"],
        "exclusions_searched": sources["sam_exclusions"],
        "failure_count": len(failure_rows),
        "failure_types": dict(Counter(row["error_type"] for row in failure_rows)),
        "notes_written": notes_written,
        "manifest_path": str(manifest_dir / "autocollection_manifest.csv"),
        "failures_path": str(manifest_dir / "autocollection_failures.csv"),
        "manual_tasks_path": str(manifest_dir / "manual_fallback_tasks.md"),
        "summary_path": str(manifest_dir / "autocollection_summary.md"),
        "next_command": "python3 workflows/run_core_procurement_integrity_pipeline.py --raw-dir data/raw --output-dir outputs/core_review --min-amount 1000000 --top-n 50",
    }


def write_summary(path: Path, summary: dict[str, Any]) -> None:
    lines = [
        "# Public Document Autocollection Summary",
        "",
        "Public-source procurement-integrity triage only. This run collected or planned public source records; it did not promote candidates.",
        "",
        f"- Candidates processed: {summary['candidate_count']}",
        f"- Notices found: {summary['notices_found']}",
        f"- Attachments downloaded: {summary['attachments_downloaded']}",
        f"- J&As downloaded: {summary['jas_downloaded']}",
        f"- Award records found: {summary['award_records_found']}",
        f"- Entity records found: {summary['entity_records_found']}",
        f"- Exclusions searched: {summary['exclusions_searched']}",
        f"- Failures/manual fallback count: {summary['failure_count']}",
        "",
        "## Output Paths",
        "",
        f"- Manifest: `{summary['manifest_path']}`",
        f"- Failures: `{summary['failures_path']}`",
        f"- Manual fallback tasks: `{summary['manual_tasks_path']}`",
        "",
        "## Next Command",
        "",
        f"```bash\n{summary['next_command']}\n```",
    ]
    path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")


def write_csv(path: Path, rows: list[dict[str, str]], fields: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def ensure_public_document_dirs(root: Path) -> None:
    for name in ("sam_notices", "justifications", "forecasts", "state_entities", "regulated_registries", "other"):
        (root / name).mkdir(parents=True, exist_ok=True)


def write_candidate_note(output_root: Path, candidate: dict[str, Any], details: dict[str, Any]) -> None:
    write_source_note(Path(note_path(output_root, candidate)), candidate, details)


def note_path(output_root: Path, candidate: dict[str, Any]) -> str:
    return str(output_root / "other" / build_document_filename(candidate.get("acquisition_priority_rank"), candidate.get("entity"), candidate.get("PIID"), "autocollect_notes", ".txt"))


def note_details() -> dict[str, Any]:
    return {
        "queries_attempted": [],
        "api_endpoints": [],
        "results_found": [],
        "notices_saved": [],
        "attachments_saved": [],
        "award_records_saved": [],
        "entity_records_saved": [],
        "exclusion_searches": [],
        "failures": [],
        "exact_piid_match_found": "no",
        "only_related_context_found": "no",
    }


def _rank_int(row: dict[str, Any]) -> int:
    try:
        return int(float(clean_text(row.get("acquisition_priority_rank") or row.get("rank") or 999999)))
    except ValueError:
        return 999999
