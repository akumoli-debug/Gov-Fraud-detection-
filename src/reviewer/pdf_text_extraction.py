"""Best-effort PDF text extraction for downloaded public documents."""

from __future__ import annotations

from pathlib import Path
from typing import Any


def extract_pdf_text(path: Path) -> dict[str, Any]:
    """Return extracted text and parse metadata without requiring a PDF library."""

    try:
        import fitz  # type: ignore
    except Exception:
        fitz = None
    if fitz is not None:
        try:
            with fitz.open(path) as doc:
                text = "\n".join(page.get_text() for page in doc)
                return {
                    "text": text,
                    "page_count": len(doc),
                    "parse_status": "pdf_text_extracted" if text.strip() else "pdf_downloaded_empty_text",
                    "extractor": "pymupdf",
                }
        except Exception as exc:
            return {"text": "", "page_count": "", "parse_status": "pdf_downloaded_text_extraction_failed", "extractor": "pymupdf", "error": str(exc)}

    try:
        import pypdf  # type: ignore
    except Exception:
        pypdf = None
    if pypdf is not None:
        try:
            reader = pypdf.PdfReader(str(path))
            text = "\n".join(page.extract_text() or "" for page in reader.pages)
            return {
                "text": text,
                "page_count": len(reader.pages),
                "parse_status": "pdf_text_extracted" if text.strip() else "pdf_downloaded_empty_text",
                "extractor": "pypdf",
            }
        except Exception as exc:
            return {"text": "", "page_count": "", "parse_status": "pdf_downloaded_text_extraction_failed", "extractor": "pypdf", "error": str(exc)}

    return {"text": "", "page_count": "", "parse_status": "pdf_downloaded_text_extraction_skipped_no_library", "extractor": "", "error": ""}


def write_pdf_sidecar(path: Path, sidecar_path: Path) -> dict[str, Any]:
    result = extract_pdf_text(path)
    text = result.get("text") or ""
    if text:
        sidecar_path.parent.mkdir(parents=True, exist_ok=True)
        sidecar_path.write_text(text, encoding="utf-8", errors="ignore")
    return result
