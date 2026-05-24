"""Consistent local file names for public-document acquisition."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from src.reviewer.latent_signal_extractors import clean_text


SOURCE_EXTENSIONS = {
    "json": ".json",
    "text": ".txt",
    "pdf": ".pdf",
    "html": ".html",
}


def safe_entity_name(value: Any, *, max_length: int = 80) -> str:
    text = clean_text(value).upper()
    text = text.replace("&", " AND ")
    text = re.sub(r"[^A-Z0-9]+", "_", text)
    text = re.sub(r"_+", "_", text).strip("_")
    return text[:max_length].strip("_") or "UNKNOWN_ENTITY"


def safe_identifier(value: Any, *, default: str = "NO_PIID") -> str:
    text = clean_text(value).upper()
    text = re.sub(r"[^A-Z0-9-]+", "_", text)
    return re.sub(r"_+", "_", text).strip("_") or default


def format_rank(value: Any) -> str:
    text = clean_text(value)
    try:
        number = int(float(text))
    except ValueError:
        number = 0
    return f"{max(number, 0):03d}"


def normalize_source_type(value: Any) -> str:
    text = clean_text(value).lower()
    text = re.sub(r"[^a-z0-9]+", "_", text)
    return re.sub(r"_+", "_", text).strip("_") or "source"


def build_document_filename(rank: Any, entity: Any, piid: Any, source_type: Any, extension: str) -> str:
    ext = extension if extension.startswith(".") else f".{extension}"
    return f"{format_rank(rank)}_{safe_entity_name(entity)}_{safe_identifier(piid)}_{normalize_source_type(source_type)}{ext}"


def sidecar_path_for(path: Path) -> Path:
    return path.with_suffix(path.suffix + ".txt") if path.suffix.lower() == ".pdf" else path.with_suffix(".txt")


def unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    stem = path.stem
    suffix = path.suffix
    parent = path.parent
    counter = 2
    while True:
        candidate = parent / f"{stem}_{counter}{suffix}"
        if not candidate.exists():
            return candidate
        counter += 1
