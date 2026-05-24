from __future__ import annotations

import unittest
from pathlib import Path

from src.reviewer.document_file_naming import build_document_filename, format_rank, safe_entity_name, safe_identifier, sidecar_path_for


class DocumentFileNamingTests(unittest.TestCase):
    def test_file_naming_sanitizes_entity_names(self) -> None:
        name = build_document_filename(1, "Training, Rehabilitation, & Development Institute, Inc.", "70 ABC/123", "SAM Notice", ".pdf")
        self.assertEqual(name, "001_TRAINING_REHABILITATION_AND_DEVELOPMENT_INSTITUTE_INC_70_ABC_123_sam_notice.pdf")

    def test_rank_and_identifier_defaults(self) -> None:
        self.assertEqual(format_rank("7"), "007")
        self.assertEqual(safe_entity_name(""), "UNKNOWN_ENTITY")
        self.assertEqual(safe_identifier(""), "NO_PIID")

    def test_pdf_sidecar_path_preserves_pdf_suffix(self) -> None:
        self.assertEqual(sidecar_path_for(Path("x.pdf")).name, "x.pdf.txt")


if __name__ == "__main__":
    unittest.main()
