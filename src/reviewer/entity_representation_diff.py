"""Compare SAM/state/entity representation details when local evidence exists."""

from __future__ import annotations

import csv
import json
from collections import defaultdict
from pathlib import Path
from typing import Any

from src.reviewer.latent_signal_extractors import clean_text


ENTITY_DIFF_FIELDS = [
    "candidate_id",
    "PIID",
    "entity",
    "SAM_legal_entity_type",
    "state_entity_type",
    "state_status",
    "formation_date",
    "registered_agent",
    "address_type",
    "parent_subsidiary_or_JV",
    "SAM_type_vs_state_type_mismatch",
    "inactive_or_revoked_during_award",
    "formed_close_to_award",
    "CMRA_or_mailbox_address",
    "residential_principal_office",
    "shared_registered_agent_cluster",
    "legal_name_or_DBA_mismatch",
    "sources",
]


def _row_blob(row: dict[str, Any], evidence: list[dict[str, Any]]) -> str:
    cid = clean_text(row.get("candidate_id"))
    parts = [json.dumps(row, sort_keys=True)]
    for item in evidence:
        if cid and cid == clean_text(item.get("candidate_id")):
            parts.append(json.dumps(item, sort_keys=True))
    return "\n".join(parts)


def build_entity_representation_diff(candidates: list[dict[str, Any]], evidence_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    evidence_by_id: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in evidence_rows:
        cid = clean_text(item.get("candidate_id"))
        if cid:
            evidence_by_id[cid].append(item)
    for candidate in candidates:
        blob = _row_blob(candidate, evidence_by_id.get(clean_text(candidate.get("candidate_id")), []))
        low = blob.lower()
        sam_type = clean_text(candidate.get("sam_legal_entity_type") or candidate.get("business_types"))
        state_type = clean_text(candidate.get("state_entity_type"))
        state_status = clean_text(candidate.get("state_status") or candidate.get("state_registration_status"))
        formation = clean_text(candidate.get("formation_date") or candidate.get("state_formation_date"))
        agent = clean_text(candidate.get("registered_agent"))
        address_type = clean_text(candidate.get("address_type"))
        parent = clean_text(candidate.get("parent_subsidiary_or_JV") or candidate.get("parent_uei"))
        mismatch = bool(sam_type and state_type and sam_type.lower() != state_type.lower())
        inactive = any(term in low for term in ("state_status: inactive", "state registration status inactive", "revoked", "dissolved", "not in good standing"))
        formed_close = "formed_close_to_award" in low or "formed close" in low
        mailbox = any(term in low for term in ("cmra", "ups store", "virtual mailbox", "mailbox"))
        residential = "residential principal office" in low or "residential_address" in low
        shared_agent = "shared registered agent" in low or "registered_agent_cluster" in low
        name_mismatch = "dba mismatch" in low or "legal_name_or_dba_mismatch" in low or "legal name mismatch" in low
        if not any((mismatch, inactive, formed_close, mailbox, residential, shared_agent, name_mismatch, sam_type, state_type, state_status, formation, agent, address_type, parent)):
            continue
        rows.append(
            {
                "candidate_id": candidate.get("candidate_id", ""),
                "PIID": candidate.get("piid", ""),
                "entity": candidate.get("entity", ""),
                "SAM_legal_entity_type": sam_type,
                "state_entity_type": state_type,
                "state_status": state_status,
                "formation_date": formation,
                "registered_agent": agent,
                "address_type": address_type,
                "parent_subsidiary_or_JV": parent,
                "SAM_type_vs_state_type_mismatch": "yes" if mismatch else "no",
                "inactive_or_revoked_during_award": "yes" if inactive else "no",
                "formed_close_to_award": "yes" if formed_close else "no",
                "CMRA_or_mailbox_address": "yes" if mailbox else "no",
                "residential_principal_office": "yes" if residential else "no",
                "shared_registered_agent_cluster": "yes" if shared_agent else "no",
                "legal_name_or_DBA_mismatch": "yes" if name_mismatch else "no",
                "sources": "loaded local SAM/state/entity evidence",
            }
        )
    rows.sort(key=lambda row: (row["entity"], row["PIID"]))
    return rows


def write_entity_diff(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=ENTITY_DIFF_FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
