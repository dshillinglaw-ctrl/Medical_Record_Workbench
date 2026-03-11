from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from medreview_v2.config import ProviderSettings, build_template_config
from medreview_v2.models import PageText
from medreview_v2.pipelines.chronology import (
    build_encounter_clusters,
    build_page_chunks,
    run_chronology_pipeline,
    select_chronology_candidate_pages,
)
from medreview_v2.providers.base import AiProvider
from medreview_v2.providers.mock import MockProvider


class RecoveryAwareChronologyProvider(AiProvider):
    def __init__(self) -> None:
        super().__init__(ProviderSettings(kind="mock", model="recovery-aware-provider"))

    def healthcheck(self) -> dict[str, object]:
        return {"ok": True, "kind": self.settings.kind, "model": self.settings.model}

    def list_models(self) -> list[str]:
        return [self.settings.model]

    def chat_json(self, system_prompt: str, user_prompt: str) -> dict[str, object]:
        if "RECOVERY PASS:" in user_prompt and (("[PAGE 5]" in user_prompt and "[PAGE 7]" in user_prompt) or ("[PAGE 7]" in user_prompt and "[PAGE 8]" in user_prompt)):
            return {
                "encounters": [
                    {
                        "encounter_date": "2022-05-12",
                        "provider": "ProCare Medical Group",
                        "specialty": "Primary Care",
                        "encounter_type": "Evaluation",
                        "body_parts": ["thoracic spine"],
                        "symptoms": ["back pain"],
                        "diagnoses": ["M54.6: Pain in thoracic spine"],
                        "treatments": ["ordered MRI (Thoracic Spine, W/O Contrast)"],
                        "medications": ["diclofenac sodium 75 mg tablet"],
                        "accident_timing": "PRE_ACCIDENT",
                        "causation_assessment": "LIKELY_PREEXISTING",
                        "significance": "Recovery pass captured the missed pre-accident thoracic visit.",
                        "evidence_quote": "Will order an MRI due to ongoing back pain",
                        "source_pages": [5, 6, 7, 8],
                    }
                ]
            }
        return {"encounters": []}

    def chat_text(self, system_prompt: str, user_prompt: str) -> str:
        return ""


class PromptCaptureChronologyProvider(AiProvider):
    def __init__(self) -> None:
        super().__init__(ProviderSettings(kind="mock", model="prompt-capture-provider"))
        self.prompts: list[str] = []

    def healthcheck(self) -> dict[str, object]:
        return {"ok": True, "kind": self.settings.kind, "model": self.settings.model}

    def list_models(self) -> list[str]:
        return [self.settings.model]

    def chat_json(self, system_prompt: str, user_prompt: str) -> dict[str, object]:
        self.prompts.append(user_prompt)
        if "[PAGE 3]" in user_prompt and "[PAGE 4]" in user_prompt and "[PAGE 1]" not in user_prompt and "[PAGE 2]" not in user_prompt:
            return {
                "encounters": [
                    {
                        "encounter_date": "2025-09-22",
                        "provider": "Summit Orthopedics",
                        "specialty": "Orthopedics",
                        "encounter_type": "Consultation",
                        "body_parts": ["left shoulder"],
                        "symptoms": ["shoulder pain"],
                        "diagnoses": ["rotator cuff tear"],
                        "treatments": ["ordered MRI"],
                        "medications": ["Medrol Dosepak"],
                        "accident_timing": "POST_ACCIDENT",
                        "causation_assessment": "LIKELY_RELATED",
                        "significance": "Triaged clinical chunk reached the model without the admin pages.",
                        "evidence_quote": "Orthopedic consultation for shoulder pain after MVC.",
                        "source_pages": [3, 4],
                    }
                ]
            }
        return {"encounters": []}

    def chat_text(self, system_prompt: str, user_prompt: str) -> str:
        return ""


class ChronologyPipelineTests(unittest.TestCase):
    def test_build_page_chunks_uses_overlap(self) -> None:
        chunks = build_page_chunks([1, 2, 3, 4, 5], chunk_size=3, overlap=1)
        self.assertEqual(chunks, [[1, 2, 3], [3, 4, 5]])

    def test_select_chronology_candidate_pages_skips_admin_noise(self) -> None:
        pages = [
            PageText(page_number=1, text="Fax cover sheet with insurance claim number and member ID."),
            PageText(page_number=2, text="Billing statement showing amount due, account number, and payment history."),
            PageText(page_number=3, text="App Date/Time 09/22/2025 08:30AM Chief Complaint: shoulder pain after motor vehicle collision. HPI documents reduced range of motion."),
            PageText(page_number=4, text="Assessment and Plan: left shoulder pain. Ordered MRI. Encounter Sign-Off by treating provider."),
        ]

        candidate_pages, _analysis, skipped_pages = select_chronology_candidate_pages(pages)

        self.assertEqual(candidate_pages, [3, 4])
        self.assertEqual(skipped_pages, [1, 2])

    def test_build_encounter_clusters_detects_new_visit_boundaries(self) -> None:
        candidate_pages = [
            PageText(page_number=1, text="App Date/Time 05/12/2021 08:30AM Chief Complaint: thoracic pain. HPI documents ongoing mid-back symptoms."),
            PageText(page_number=2, text="Assessment and Plan: thoracic back pain. Ordered MRI. Encounter Sign-Off by Cindy Koplitz, FNP."),
            PageText(page_number=3, text="App Date/Time 05/19/2021 09:00AM Chief Complaint: left shoulder pain after lifting. Progress note from North PT initial evaluation."),
            PageText(page_number=4, text="Assessment and Plan: shoulder strain. Start physical therapy and home exercise program."),
        ]

        clusters = build_encounter_clusters(candidate_pages)

        self.assertEqual(clusters, [[1, 2], [3, 4]])

    def test_run_chronology_pipeline_uses_triaged_clusters(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            config = build_template_config(provider_preset="mock", case_id="triage_case")
            config.outputs.directory = str(root / "outputs")
            config.inputs.pdf_path = str(root / "medical_record.pdf")
            config.config_path = root / "case.json"
            config.chronology.chunk_size = 4
            config.chronology.page_overlap = 1

            pages = [
                PageText(page_number=1, text="Fax cover sheet with insurance claim number and member ID."),
                PageText(page_number=2, text="Billing statement showing amount due, account number, and payment history."),
                PageText(page_number=3, text="App Date/Time 09/22/2025 08:30AM Orthopedic consultation for shoulder pain after MVC."),
                PageText(page_number=4, text="Assessment and Plan: rotator cuff tear. Ordered MRI. Encounter Sign-Off by provider."),
            ]

            provider = PromptCaptureChronologyProvider()
            result = run_chronology_pipeline(config, provider, pages=pages)

            self.assertEqual(result.scanned_chunks, [[3, 4]])
            self.assertEqual(len(provider.prompts), 1)
            self.assertIn("[PAGE 3]", provider.prompts[0])
            self.assertNotIn("[PAGE 1]", provider.prompts[0])
            self.assertEqual(len(result.encounters), 1)
            self.assertTrue(any("triage kept 2 of 4" in note.lower() for note in result.notes))
            self.assertTrue(any("encounter-style cluster" in note.lower() for note in result.notes))

    def test_run_chronology_pipeline_with_mock_provider(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            config = build_template_config(provider_preset="mock", case_id="chrono_case")
            config.outputs.directory = str(root / "outputs")
            config.inputs.pdf_path = str(root / "medical_record.pdf")
            config.config_path = root / "case.json"

            pages = [
                PageText(page_number=1, text="Emergency room visit on 2025-09-17 for neck pain after motor vehicle collision."),
                PageText(page_number=2, text="Physical therapy evaluation on 2025-09-25 for cervical and left shoulder pain."),
            ]

            chronology_payload = {
                "encounters": [
                    {
                        "encounter_date": "2025-09-17",
                        "provider": "County ER",
                        "specialty": "Emergency Medicine",
                        "encounter_type": "ER visit",
                        "body_parts": ["cervical spine"],
                        "symptoms": ["neck pain"],
                        "diagnoses": ["cervical strain"],
                        "treatments": ["discharge instructions", "muscle relaxer"],
                        "medications": ["Flexeril"],
                        "work_status": "",
                        "accident_timing": "POST_ACCIDENT",
                        "causation_assessment": "LIKELY_RELATED",
                        "significance": "First treatment after the crash.",
                        "evidence_quote": "neck pain after motor vehicle collision",
                        "source_pages": [1],
                    },
                    {
                        "encounter_date": "2025-09-25",
                        "provider": "North PT",
                        "specialty": "Physical Therapy",
                        "encounter_type": "Physical therapy evaluation",
                        "body_parts": ["cervical spine", "left shoulder"],
                        "symptoms": ["neck pain", "shoulder pain"],
                        "diagnoses": ["cervical strain", "shoulder sprain"],
                        "treatments": ["started PT"],
                        "medications": [],
                        "work_status": "No overhead lifting",
                        "accident_timing": "POST_ACCIDENT",
                        "causation_assessment": "LIKELY_RELATED",
                        "significance": "Conservative treatment begins.",
                        "evidence_quote": "physical therapy evaluation",
                        "source_pages": [2],
                    },
                ]
            }

            provider = MockProvider(
                ProviderSettings(kind="mock", model="mock-imaging-provider"),
                canned_json=chronology_payload,
            )
            result = run_chronology_pipeline(config, provider, pages=pages)
            markdown_path = root / "outputs" / "chrono_case_chronology_report.md"

            self.assertEqual(len(result.encounters), 2)
            self.assertEqual(result.summary.provider_count, 2)
            self.assertEqual(result.summary.post_accident_count, 2)
            self.assertTrue((root / "outputs" / "chrono_case_chronology_report.json").exists())
            self.assertTrue(markdown_path.exists())
            self.assertTrue((root / "outputs" / "chrono_case_chronology_report.csv").exists())
            self.assertTrue((root / "outputs" / "chrono_case_chronology_report.docx").exists())
            markdown_text = markdown_path.read_text(encoding="utf-8")
            self.assertIn("09-17-2025", markdown_text)
            self.assertIn("09-25-2025", markdown_text)

    def test_run_chronology_pipeline_merges_duplicate_encounters(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            config = build_template_config(provider_preset="mock", case_id="merge_case")
            config.outputs.directory = str(root / "outputs")
            config.inputs.pdf_path = str(root / "medical_record.pdf")
            config.config_path = root / "case.json"
            config.chronology.chunk_size = 2
            config.chronology.page_overlap = 1

            pages = [
                PageText(page_number=1, text="2025-09-20 Orthopedic consultation for neck pain."),
                PageText(page_number=2, text="Ordered MRI and continued Medrol Dosepak."),
                PageText(page_number=3, text="2025-09-20 Orthopedic consultation for neck pain and MRI order."),
            ]

            duplicate_payload = {
                "encounters": [
                    {
                        "encounter_date": "2025-09-20",
                        "provider": "Summit Orthopedics",
                        "specialty": "Orthopedics",
                        "encounter_type": "Consultation",
                        "body_parts": ["cervical spine"],
                        "symptoms": ["neck pain"],
                        "diagnoses": ["cervical strain"],
                        "treatments": ["ordered MRI"],
                        "medications": ["Medrol Dosepak"],
                        "accident_timing": "POST_ACCIDENT",
                        "causation_assessment": "LIKELY_RELATED",
                        "significance": "Escalation to MRI.",
                        "evidence_quote": "Ordered MRI",
                        "source_pages": [1, 2],
                    },
                    {
                        "encounter_date": "2025-09-20",
                        "provider": "Summit Orthopedics",
                        "specialty": "Orthopedics",
                        "encounter_type": "Consultation",
                        "body_parts": ["cervical spine"],
                        "symptoms": ["neck pain"],
                        "diagnoses": ["cervical strain"],
                        "treatments": ["continued Medrol Dosepak"],
                        "medications": ["Medrol Dosepak"],
                        "accident_timing": "POST_ACCIDENT",
                        "causation_assessment": "LIKELY_RELATED",
                        "significance": "Follow-up plan documented.",
                        "evidence_quote": "Ordered MRI",
                        "source_pages": [2, 3],
                    },
                ]
            }

            provider = MockProvider(
                ProviderSettings(kind="mock", model="mock-imaging-provider"),
                canned_json=duplicate_payload,
            )
            result = run_chronology_pipeline(config, provider, pages=pages)

            self.assertEqual(len(result.encounters), 1)
            self.assertEqual(sorted(result.encounters[0].source_pages), [1, 2, 3])
            self.assertIn("ordered mri", " ".join(item.lower() for item in result.encounters[0].treatments))

    def test_run_chronology_pipeline_merges_same_day_same_location_encounters(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            config = build_template_config(provider_preset="mock", case_id="same_day_case")
            config.outputs.directory = str(root / "outputs")
            config.inputs.pdf_path = str(root / "medical_record.pdf")
            config.config_path = root / "case.json"

            pages = [
                PageText(page_number=1, text="2021-05-12 primary care visit for pelvic pain."),
                PageText(page_number=2, text="2021-05-12 gyn discussion and medication refill at the same clinic."),
            ]

            same_day_payload = {
                "encounters": [
                    {
                        "encounter_date": "2021-05-12",
                        "provider": "Lakeview Family Practice",
                        "specialty": "Primary Care",
                        "encounter_type": "Office visit",
                        "body_parts": ["pelvis"],
                        "symptoms": ["pelvic pain"],
                        "diagnoses": ["pelvic pain"],
                        "treatments": ["exam"],
                        "medications": ["ibuprofen"],
                        "accident_timing": "PRE_ACCIDENT",
                        "causation_assessment": "LIKELY_PREEXISTING",
                        "significance": "Primary care assessment.",
                        "evidence_quote": "primary care visit for pelvic pain",
                        "source_pages": [1],
                    },
                    {
                        "encounter_date": "2021-05-12",
                        "provider": "Lakeview Family Practice",
                        "specialty": "Primary Care / GYN",
                        "encounter_type": "Problem follow-up",
                        "body_parts": ["pelvis"],
                        "symptoms": ["pelvic pain"],
                        "diagnoses": ["pelvic pain"],
                        "treatments": ["medication refill"],
                        "medications": ["ibuprofen"],
                        "accident_timing": "PRE_ACCIDENT",
                        "causation_assessment": "LIKELY_PREEXISTING",
                        "significance": "Same clinic follow-up note.",
                        "evidence_quote": "gyn discussion and medication refill",
                        "source_pages": [2],
                    },
                ]
            }

            provider = MockProvider(
                ProviderSettings(kind="mock", model="mock-chronology-provider"),
                canned_json=same_day_payload,
            )
            result = run_chronology_pipeline(config, provider, pages=pages)

            self.assertEqual(len(result.encounters), 1)
            self.assertEqual(result.encounters[0].encounter_date, "2021-05-12")
            self.assertIn("Primary Care", result.encounters[0].specialty)
            self.assertIn("GYN", result.encounters[0].specialty)
            self.assertEqual(sorted(result.encounters[0].source_pages), [1, 2])

    def test_run_chronology_pipeline_builds_pre_post_comparisons(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            config = build_template_config(provider_preset="mock", case_id="comparison_case")
            config.outputs.directory = str(root / "outputs")
            config.inputs.pdf_path = str(root / "medical_record.pdf")
            config.config_path = root / "case.json"

            pages = [
                PageText(page_number=1, text="2025-06-01 PCP follow-up for chronic left shoulder pain."),
                PageText(page_number=2, text="2025-09-22 Orthopedic visit after crash with MRI order and worsening shoulder pain."),
            ]

            chronology_payload = {
                "encounters": [
                    {
                        "encounter_date": "2025-06-01",
                        "provider": "Lakeview Primary Care",
                        "specialty": "Primary Care",
                        "encounter_type": "Follow-up",
                        "body_parts": ["left shoulder"],
                        "symptoms": ["left shoulder pain"],
                        "diagnoses": ["shoulder impingement"],
                        "treatments": ["home exercise program"],
                        "medications": ["ibuprofen"],
                        "accident_timing": "PRE_ACCIDENT",
                        "causation_assessment": "LIKELY_PREEXISTING",
                        "significance": "Documents a baseline shoulder complaint before the crash.",
                        "evidence_quote": "chronic left shoulder pain",
                        "source_pages": [1],
                    },
                    {
                        "encounter_date": "2025-09-22",
                        "provider": "Summit Orthopedics",
                        "specialty": "Orthopedics",
                        "encounter_type": "Initial evaluation",
                        "body_parts": ["left shoulder"],
                        "symptoms": ["left shoulder pain", "reduced range of motion"],
                        "diagnoses": ["rotator cuff tear"],
                        "treatments": ["ordered MRI", "started physical therapy"],
                        "medications": ["Medrol Dosepak"],
                        "accident_timing": "POST_ACCIDENT",
                        "causation_assessment": "AGGRAVATION_POSSIBLE",
                        "significance": "Post-accident escalation with imaging and therapy.",
                        "evidence_quote": "ordered MRI and started physical therapy",
                        "source_pages": [2],
                    },
                ]
            }

            provider = MockProvider(
                ProviderSettings(kind="mock", model="mock-imaging-provider"),
                canned_json=chronology_payload,
            )
            result = run_chronology_pipeline(config, provider, pages=pages)

            self.assertEqual(result.summary.comparison_count, 1)
            self.assertEqual(result.summary.aggravation_candidate_count, 1)
            self.assertEqual(result.comparisons[0].comparison_label, "POSSIBLE_AGGRAVATION")
            self.assertIn("left shoulder", result.comparisons[0].aggravation_argument.lower())

    def test_run_chronology_pipeline_recovers_missed_high_signal_chunk(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            config = build_template_config(provider_preset="mock", case_id="recovery_case")
            config.outputs.directory = str(root / "outputs")
            config.inputs.pdf_path = str(root / "medical_record.pdf")
            config.config_path = root / "case.json"
            config.chronology.chunk_size = 8
            config.chronology.page_overlap = 0

            pages = [
                PageText(page_number=1, text="Administrative page with patient identifiers and insurance."),
                PageText(page_number=2, text="Continuation of intake paperwork."),
                PageText(page_number=3, text="Additional chart metadata."),
                PageText(page_number=4, text="Vitals and registration information."),
                PageText(page_number=5, text="Patient Name WILLIAMS. VICTORIA App Date/Time 05/12/2022 08:30AM Chief Complaint: Pt indicated that she needs a new referral for MRI for her back."),
                PageText(page_number=6, text="History and exam for ongoing back pain. Assessment and Plan: Thoracic back pain. M54.6: Pain in thoracic spine."),
                PageText(page_number=7, text="Will order an MRI due to ongoing back pain. MRI, THORACIC SPINE, W/O CONTRAST. Continue OTC pain medication as needed."),
                PageText(page_number=8, text="Encounter Sign-Off by Cindy Koplitz, FNP on 05/12/2022."),
            ]

            provider = RecoveryAwareChronologyProvider()
            result = run_chronology_pipeline(config, provider, pages=pages)

            self.assertEqual(len(result.encounters), 1)
            self.assertEqual(result.encounters[0].encounter_date, "2022-05-12")
            self.assertIn("thoracic spine", [item.lower() for item in result.encounters[0].body_parts])
            self.assertTrue(any("triggered recovery pass" in note.lower() for note in result.notes))
            self.assertTrue(any("recovered 1 encounter candidate" in note.lower() for note in result.notes))

    def test_run_chronology_pipeline_canonicalizes_thoracic_body_parts_in_comparison(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            config = build_template_config(provider_preset="mock", case_id="thoracic_compare_case")
            config.outputs.directory = str(root / "outputs")
            config.inputs.pdf_path = str(root / "medical_record.pdf")
            config.config_path = root / "case.json"

            pages = [
                PageText(page_number=1, text="2022-05-12 PCP visit for thoracic spine pain."),
                PageText(page_number=2, text="2023-12-12 Ortho visit for thoracic back pain after crash."),
            ]
            chronology_payload = {
                "encounters": [
                    {
                        "encounter_date": "2022-05-12",
                        "provider": "ProCare Medical Group",
                        "specialty": "Primary Care",
                        "encounter_type": "Evaluation",
                        "body_parts": ["thoracic spine"],
                        "symptoms": ["back pain"],
                        "diagnoses": ["M54.6: Pain in thoracic spine"],
                        "treatments": ["ordered MRI"],
                        "medications": ["diclofenac"],
                        "accident_timing": "PRE_ACCIDENT",
                        "causation_assessment": "LIKELY_PREEXISTING",
                        "significance": "Baseline thoracic complaint.",
                        "evidence_quote": "Pain in thoracic spine",
                        "source_pages": [1],
                    },
                    {
                        "encounter_date": "2023-12-12",
                        "provider": "Midwest Orthopedic Network",
                        "specialty": "Orthopedics",
                        "encounter_type": "Consultation",
                        "body_parts": ["thoracic back", "mid thoracic"],
                        "symptoms": ["thoracic back pain"],
                        "diagnoses": ["thoracic back pain"],
                        "treatments": ["trigger point injection", "ordered MRI"],
                        "medications": ["Medrol Dosepak"],
                        "accident_timing": "POST_ACCIDENT",
                        "causation_assessment": "AGGRAVATION_POSSIBLE",
                        "significance": "Post-accident thoracic escalation.",
                        "evidence_quote": "thoracic back pain following motor vehicle accident",
                        "source_pages": [2],
                    },
                ]
            }

            provider = MockProvider(
                ProviderSettings(kind="mock", model="mock-chronology-provider"),
                canned_json=chronology_payload,
            )
            result = run_chronology_pipeline(config, provider, pages=pages)
            comparison_map = {item.body_part: item for item in result.comparisons}

            self.assertIn("Thoracic Spine", comparison_map)
            self.assertNotIn("Thoracic Back", comparison_map)
            self.assertEqual(comparison_map["Thoracic Spine"].comparison_label, "POSSIBLE_AGGRAVATION")
            self.assertIn("05-12-2022", comparison_map["Thoracic Spine"].pre_accident_summary)


if __name__ == "__main__":
    unittest.main()





