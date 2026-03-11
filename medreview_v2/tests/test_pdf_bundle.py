from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from medreview_v2.pdf_bundle import SavedPdf, merge_saved_pdfs, normalize_upload_name
from tests.pdf_fixture import write_text_pdf


class PdfBundleTests(unittest.TestCase):
    def test_normalize_upload_name_deduplicates_conflicting_names(self) -> None:
        used_names: set[str] = set()
        first = normalize_upload_name('records/pt/visit.pdf', used_names=used_names)
        second = normalize_upload_name('other/visit.pdf', used_names=used_names)
        self.assertEqual(first, 'visit.pdf')
        self.assertEqual(second, 'visit_2.pdf')

    def test_merge_saved_pdfs_combines_pages_and_tracks_ranges(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            first_pdf = write_text_pdf(root / 'er.pdf', [['ER note page 1']])
            second_pdf = write_text_pdf(root / 'pt.pdf', [['PT eval page 1'], ['PT visit page 2']])
            combined_path, sources = merge_saved_pdfs(
                [
                    SavedPdf(original_name='records/er.pdf', saved_path=first_pdf, original_order=1, document_date='2025-09-17', provider_hint='County Hospital', document_type='Emergency Department', intake_label='2025-09-17 - Emergency Department - County Hospital'),
                    SavedPdf(original_name='records/pt.pdf', saved_path=second_pdf, original_order=2, document_date='2025-09-25', provider_hint='North PT', document_type='Physical Therapy', intake_label='2025-09-25 - Physical Therapy - North PT'),
                ],
                root / 'combined.pdf',
            )

            from pypdf import PdfReader

            self.assertTrue(combined_path.exists())
            self.assertEqual(len(PdfReader(str(combined_path)).pages), 3)
            self.assertEqual(len(sources), 2)
            self.assertEqual(sources[0].combined_page_start, 1)
            self.assertEqual(sources[0].combined_page_end, 1)
            self.assertEqual(sources[1].combined_page_start, 2)
            self.assertEqual(sources[1].combined_page_end, 3)
            self.assertEqual(sources[1].page_count, 2)
            self.assertEqual(sources[0].document_date, '2025-09-17')
            self.assertEqual(sources[1].document_type, 'Physical Therapy')
            self.assertIn('County Hospital', sources[0].intake_label)


if __name__ == '__main__':
    unittest.main()

