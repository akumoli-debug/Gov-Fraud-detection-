"""Regulated/specialized capability checks for Ardent-style review."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from collections import defaultdict
from typing import Any

from src.reviewer.latent_signal_extractors import clean_text


REGULATED_CAPABILITY_FIELDS = [
    "candidate_id",
    "PIID",
    "entity",
    "service_category",
    "required_public_markers",
    "markers_found",
    "markers_not_found",
    "contradiction_flag",
    "benign_capability_flag",
    "sources",
]


CATEGORY_RULES = [
    ("PBM / pharmacy benefit manager", ("pharmacy benefit", "pbm", "bin/pcn", "claims processing"), ("NCPDP listing", "BIN/PCN evidence", "state PBM registry", "pharmacy network evidence", "PBM past performance")),
    ("aviation", ("aircraft", "aviation", "flight", "faa", "airframe"), ("FAA registry/certificates where applicable", "aviation past performance")),
    ("maritime/boats", ("boat", "vessel", "maritime", "ship", "watercraft", "interceptor"), ("manufacturer/OEM evidence", "USCG/CBP prior vessel contracts")),
    ("medical/health staffing", ("medical", "health", "nurse", "physician", "clinical", "ambulance"), ("NPI/CMS/state licensing where applicable", "health staffing past performance")),
    ("security guard/protective services", ("security guard", "protective", "guard service", "armed guard"), ("state security license where applicable", "protective-services past performance")),
    ("construction", ("construction", "renovation", "build", "repair", "roof", "electrical"), ("contractor license where available", "bonding", "state registration")),
    ("IT/cyber/software", ("software", "cyber", "cloud", "fedramp", "system", "information technology", "it "), ("product evidence", "FedRAMP/CMMC where applicable", "contract vehicle/past performance")),
]


def service_category(row: dict[str, Any]) -> tuple[str, tuple[str, ...]]:
    text = " ".join(clean_text(row.get(key)).lower() for key in ("award_description", "naics", "psc", "score_reasons", "concern_factors_json"))
    for category, terms, markers in CATEGORY_RULES:
        if any(term in text for term in terms):
            return category, markers
    return "unclassified", ()


def _evidence_text(
    row: dict[str, Any],
    docs_by_piid: dict[str, list[dict[str, Any]]],
    evidence_by_id: dict[str, list[dict[str, Any]]],
) -> str:
    cid = clean_text(row.get("candidate_id"))
    piid = clean_text(row.get("piid"))
    pieces = [json.dumps(row, sort_keys=True)]
    for doc in docs_by_piid.get(piid, []):
        pieces.append(clean_text(doc.get("_text")))
    for evidence in evidence_by_id.get(cid, []):
        pieces.append(json.dumps(evidence, sort_keys=True))
    return "\n".join(pieces).lower()


def run_regulated_capability_checks(candidates: list[dict[str, Any]], docs: list[dict[str, Any]], evidence_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    docs_by_piid: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for doc in docs:
        piid = clean_text(doc.get("PIID / notice_id / solicitation_id"))
        if piid:
            docs_by_piid[piid].append(doc)
    evidence_by_id: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for evidence in evidence_rows:
        cid = clean_text(evidence.get("candidate_id"))
        if cid:
            evidence_by_id[cid].append(evidence)
    for candidate in candidates:
        category, markers = service_category(candidate)
        if category == "unclassified":
            continue
        evidence = _evidence_text(candidate, docs_by_piid, evidence_by_id)
        found: list[str] = []
        missing: list[str] = []
        sources: list[str] = []
        for marker in markers:
            marker_terms = [part.strip().lower() for part in marker.replace("/", " ").replace("-", " ").split() if len(part.strip()) >= 3]
            if any(term in evidence for term in marker_terms):
                found.append(marker)
            elif any(neg in evidence for neg in ("not found", "no match", "registry missing", "license not found", "not listed")):
                missing.append(marker)
        for doc in docs_by_piid.get(clean_text(candidate.get("piid")), []):
            sources.append(clean_text(doc.get("attachment_path or URL")))
        contradiction = "yes" if missing and not found and category in {"PBM / pharmacy benefit manager", "aviation", "medical/health staffing", "security guard/protective services", "construction"} else "no"
        benign = "yes" if found else "no"
        rows.append(
            {
                "candidate_id": candidate.get("candidate_id", ""),
                "PIID": candidate.get("piid", ""),
                "entity": candidate.get("entity", ""),
                "service_category": category,
                "required_public_markers": "; ".join(markers),
                "markers_found": "; ".join(found),
                "markers_not_found": "; ".join(missing),
                "contradiction_flag": contradiction,
                "benign_capability_flag": benign,
                "sources": "; ".join(source for source in sources if source),
            }
        )
    rows.sort(key=lambda row: (row["contradiction_flag"] != "yes", row["entity"], row["PIID"]))
    return rows


def write_capability_checks(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=REGULATED_CAPABILITY_FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
