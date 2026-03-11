from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from medreview_v2.intake import analyze_and_order_saved_pdfs
from medreview_v2.pdf_bundle import SavedPdf
from tests.pdf_fixture import write_text_pdf


class IntakeAnalysisTests(unittest.TestCase):
    def test_analyze_and_order_saved_pdfs_detects_dates_and_labels(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            er_pdf = write_text_pdf(
                root / 'er.pdf',
                [[
                    'County Hospital Emergency Department',
                    'Date of Service: 09/17/2025',
                    'Neck pain after motor vehicle collision.',
                ]],
            )
            pt_pdf = write_text_pdf(
                root / 'pt.pdf',
                [[
                    'North Physical Therapy',
                    'Date of Service: 09/25/2025',
                    'PT evaluation for neck and shoulder pain.',
                ]],
            )

            ordered, notes = analyze_and_order_saved_pdfs(
                [
                    SavedPdf(original_name='records/pt.pdf', saved_path=pt_pdf, original_order=2),
                    SavedPdf(original_name='records/er.pdf', saved_path=er_pdf, original_order=1),
                ],
                ocr_mode='off',
            )

            self.assertEqual([item.original_name for item in ordered], ['records/er.pdf', 'records/pt.pdf'])
            self.assertEqual(ordered[0].document_date, '2025-09-17')
            self.assertEqual(ordered[0].document_type, 'Emergency Department')
            self.assertIn('County Hospital', ordered[0].provider_hint)
            self.assertIn('2025-09-25 - Physical Therapy', ordered[1].intake_label)
            self.assertTrue(any('Auto-ordered source PDFs' in note for note in notes))


if __name__ == '__main__':
    unittest.main()
