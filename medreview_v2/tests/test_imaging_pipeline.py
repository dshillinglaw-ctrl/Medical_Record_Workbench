from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from medreview_v2.config import ProviderSettings, build_template_config
from medreview_v2.models import PageText
from medreview_v2.pipelines.imaging import build_scan_windows, run_imaging_pipeline
from medreview_v2.providers.mock import MockProvider


class ImagingPipelineTests(unittest.TestCase):
    def test_build_scan_windows_merges_overlapping_ranges(self) -> None:
        windows = build_scan_windows(
            candidate_pages=[2, 3, 7],
            total_pages=10,
            page_padding=1,
            max_window_size=6,
        )
        self.assertEqual(windows, [[1, 2, 3, 4], [6, 7, 8]])

    def test_run_imaging_pipeline_with_mock_provider(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            config = build_template_config(provider_preset="mock", case_id="demo_case")
            config.outputs.directory = str(root / "outputs")
            config.inputs.pdf_path = str(root / "medical_record.pdf")
            config.config_path = root / "case.json"

            pages = [
                PageText(page_number=1, text="Cover page"),
                PageText(
                    page_number=2,
                    text="MRI Cervical Spine. Impression: Small central disc protrusion at C5-6 with annular fissure.",
                ),
                PageText(page_number=3, text="Follow-up plan."),
            ]

            provider = MockProvider(ProviderSettings(kind="mock", model="mock-imaging-provider"))
            result = run_imaging_pipeline(config, provider, pages=pages)

            self.assertEqual(result.case_id, "demo_case")
            self.assertEqual(result.candidate_pages, [2])
            self.assertEqual(len(result.studies), 1)
            self.assertTrue(result.studies[0].findings[0].defense_interpretation)

            json_output = root / "outputs" / "demo_case_imaging_report.json"
            markdown_output = root / "outputs" / "demo_case_imaging_report.md"
            self.assertTrue(json_output.exists())
            self.assertTrue(markdown_output.exists())

    def test_run_imaging_pipeline_merges_duplicate_studies(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            config = build_template_config(provider_preset="mock", case_id="merge_case")
            config.outputs.directory = str(root / "outputs")
            config.inputs.pdf_path = str(root / "medical_record.pdf")
            config.config_path = root / "case.json"
            config.imaging.chunk_size = 2

            pages = [
                PageText(page_number=1, text="MRI Left Knee. Impression: Medial meniscus tear."),
                PageText(page_number=2, text="Findings: joint effusion and medial meniscus tear."),
                PageText(page_number=3, text="MRI Left Knee. Impression: Medial meniscus tear."),
            ]

            duplicate_payload = {
                "studies": [
                    {
                        "study_date": "2024-02-10",
                        "modality": "MRI",
                        "body_part": "Left Knee",
                        "impression": "Medial meniscus tear with effusion.",
                        "source_pages": [1, 2],
                        "findings": [
                            {
                                "finding_name": "Medial meniscus tear",
                                "classification": "ACUTE",
                                "evidence_quote": "Medial meniscus tear",
                                "reasoning": "This can be consistent with a twisting injury during a crash.",
                                "defense_interpretation": "Defense would argue the tear could predate the crash unless prior symptoms are excluded.",
                                "source_pages": [1],
                            }
                        ],
                    },
                    {
                        "study_date": "2024-02-10",
                        "modality": "MRI",
                        "body_part": "Left Knee",
                        "impression": "Medial meniscus tear with effusion.",
                        "source_pages": [2, 3],
                        "findings": [
                            {
                                "finding_name": "Joint effusion",
                                "classification": "ACUTE",
                                "evidence_quote": "effusion",
                                "reasoning": "Fluid in the joint can reflect a recent inflammatory response.",
                                "defense_interpretation": "Defense would argue effusion is non-specific and does not by itself prove crash causation.",
                                "source_pages": [2],
                            }
                        ],
                    },
                ]
            }

            provider = MockProvider(
                ProviderSettings(kind="mock", model="mock-imaging-provider"),
                canned_json=duplicate_payload,
            )
            result = run_imaging_pipeline(config, provider, pages=pages)

            self.assertEqual(len(result.studies), 1)
            self.assertEqual(sorted(result.studies[0].source_pages), [1, 2, 3])
            self.assertEqual(len(result.studies[0].findings), 2)
            self.assertTrue(all(item.defense_interpretation for item in result.studies[0].findings))


if __name__ == "__main__":
    unittest.main()
