from __future__ import annotations

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from medreview_v2.pdf_text import load_pdf_pages, load_pdf_pages_with_notes
from tests.pdf_fixture import write_image_pdf, write_text_pdf


class PdfTextTests(unittest.TestCase):
    def test_load_pdf_pages_reads_generated_pdf(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            pdf_path = write_text_pdf(
                root / "sample_imaging.pdf",
                [[
                    "MRI Cervical Spine",
                    "Impression: Small central disc protrusion at C5-6.",
                    "Mild annular fissure is present.",
                ]],
            )
            pages = load_pdf_pages(pdf_path)
            self.assertEqual(len(pages), 1)
            self.assertIn("MRI Cervical Spine", pages[0].text)
            self.assertIn("disc protrusion", pages[0].text)

    def test_auto_ocr_notes_when_tesseract_is_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            pdf_path = write_image_pdf(root / "scanned.pdf", ["Cervical MRI Report", "Bone marrow edema present"])
            with patch("medreview_v2.pdf_text.find_tesseract_executable", return_value=None):
                result = load_pdf_pages_with_notes(pdf_path, ocr_mode="auto")
            self.assertEqual(len(result.pages), 1)
            self.assertTrue(any("Tesseract was not found" in note for note in result.notes))

    def test_auto_ocr_can_replace_low_text_pages_when_mocked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            pdf_path = write_image_pdf(root / "scanned.pdf", ["Shoulder MRI", "Partial tear"])
            with patch("medreview_v2.pdf_text.find_tesseract_executable", return_value=Path("C:/fake/tesseract.exe")):
                with patch(
                    "medreview_v2.pdf_text._ocr_page_images",
                    return_value=("Recovered OCR text for the shoulder MRI", ["OCR recovered text from page 1."]),
                ):
                    result = load_pdf_pages_with_notes(pdf_path, ocr_mode="auto")
            self.assertEqual(result.pages[0].text_source, "ocr")
            self.assertIn("Recovered OCR text", result.pages[0].text)
            self.assertTrue(any("OCR text was applied" in note for note in result.notes))


if __name__ == "__main__":
    unittest.main()

