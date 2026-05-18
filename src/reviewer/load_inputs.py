"""Load enriched CSV, evidence JSONL, master candidates, and worklist."""

from __future__ import annotations

import csv
import json
import logging
import os
from typing import Any

logger = logging.getLogger(__name__)


def _csv_rows(path: str) -> list[dict[str, Any]]:
    if not path or not os.path.isfile(path):
        return []
    with open(path, newline="", encoding="utf-8-sig") as fh:
        return list(csv.DictReader(fh))


def _jsonl_rows(path: str) -> list[dict[str, Any]]:
    if not path or not os.path.isfile(path):
        return []
    rows: list[dict[str, Any]] = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                logger.warning("Skipping malformed JSONL line: %s", line[:80])
    return rows


def _find_enriched_csv(input_dir: str) -> str:
    """Locate the enriched CSV under input_dir by common naming conventions."""
    candidates = [
        "public_corroboration_enriched.csv",
        "enriched.csv",
        "corroboration_enriched.csv",
    ]
    for name in candidates:
        p = os.path.join(input_dir, name)
        if os.path.isfile(p):
            return p
    # Fallback: any file matching *enriched*.csv
    for fname in os.listdir(input_dir):
        if "enriched" in fname.lower() and fname.endswith(".csv"):
            return os.path.join(input_dir, fname)
    return ""


def _find_evidence_jsonl(input_dir: str) -> str:
    candidates = [
        "public_corroboration_evidence.jsonl",
        "evidence.jsonl",
        "corroboration_evidence.jsonl",
    ]
    for name in candidates:
        p = os.path.join(input_dir, name)
        if os.path.isfile(p):
            return p
    for fname in os.listdir(input_dir):
        if "evidence" in fname.lower() and fname.endswith(".jsonl"):
            return os.path.join(input_dir, fname)
    return ""


def load_enriched(input_dir: str, enriched_csv: str = "") -> list[dict[str, Any]]:
    path = enriched_csv or _find_enriched_csv(input_dir)
    if not path:
        logger.warning("No enriched CSV found in %s", input_dir)
        return []
    rows = _csv_rows(path)
    logger.info("Loaded %d enriched rows from %s", len(rows), path)
    return rows


def load_evidence(input_dir: str, evidence_jsonl: str = "") -> list[dict[str, Any]]:
    path = evidence_jsonl or _find_evidence_jsonl(input_dir)
    if not path:
        logger.warning("No evidence JSONL found in %s", input_dir)
        return []
    rows = _jsonl_rows(path)
    logger.info("Loaded %d evidence records from %s", len(rows), path)
    return rows


def load_master_candidates(master_csv: str) -> list[dict[str, Any]]:
    rows = _csv_rows(master_csv)
    logger.info("Loaded %d master candidate rows from %s", len(rows), master_csv)
    return rows


def load_worklist(worklist_csv: str) -> list[dict[str, Any]]:
    rows = _csv_rows(worklist_csv)
    logger.info("Loaded %d worklist rows from %s", len(rows), worklist_csv)
    return rows
