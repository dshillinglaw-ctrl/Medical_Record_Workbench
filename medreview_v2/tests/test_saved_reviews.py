from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from medreview_v2.prompts.review_qa import build_review_qa_prompt
from medreview_v2.saved_reviews import append_conversation_log, build_saved_review_payload, list_saved_reviews


class SavedReviewsTests(unittest.TestCase):
    def test_list_and_load_saved_chronology_review(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            output_dir = Path(tmp_dir)
            json_path = output_dir / 'demo_case_chronology_report.json'
            json_path.write_text(
                '{\n'
                '  "case_id": "demo_case",\n'
                '  "accident_date": "2025-09-16",\n'
                '  "provider_kind": "ollama",\n'
                '  "model_name": "qwen3.5:27b",\n'
                '  "pdf_path": "C:/combined.pdf",\n'
                '  "generated_at": "2026-03-11T12:00:00+00:00",\n'
                '  "encounters": [\n'
                '    {\n'
                '      "encounter_date": "2025-09-17",\n'
                '      "provider": "County ER",\n'
                '      "specialty": "Emergency Medicine",\n'
                '      "encounter_type": "ER visit",\n'
                '      "body_parts": ["cervical spine"],\n'
                '      "symptoms": ["neck pain"],\n'
                '      "diagnoses": ["cervical strain"],\n'
                '      "treatments": ["discharge instructions"],\n'
                '      "medications": ["Flexeril"],\n'
                '      "work_status": "",\n'
                '      "accident_timing": "POST_ACCIDENT",\n'
                '      "causation_assessment": "LIKELY_RELATED",\n'
                '      "significance": "First treatment after the crash.",\n'
                '      "evidence_quote": "neck pain after motor vehicle collision",\n'
                '      "source_pages": [1]\n'
                '    }\n'
                '  ],\n'
                '  "summary": {\n'
                '    "encounter_count": 1,\n'
                '    "provider_count": 1,\n'
                '    "pre_accident_count": 0,\n'
                '    "post_accident_count": 1,\n'
                '    "date_unclear_count": 0,\n'
                '    "first_post_accident_date": "2025-09-17",\n'
                '    "last_post_accident_date": "2025-09-17",\n'
                '    "body_parts": ["cervical spine"],\n'
                '    "escalation_flags": [],\n'
                '    "gap_alerts": [],\n'
                '    "comparison_count": 0,\n'
                '    "aggravation_candidate_count": 0,\n'
                '    "new_post_accident_body_part_count": 1\n'
                '  },\n'
                '  "comparisons": [],\n'
                '  "source_documents": [],\n'
                '  "notes": ["Chronology completed."]\n'
                '}\n',
                encoding='utf-8',
            )
            (output_dir / 'demo_case_chronology_report.md').write_text('# Demo chronology\n', encoding='utf-8')
            (output_dir / 'demo_case_chronology_report.csv').write_text('Encounter Date\n', encoding='utf-8')
            (output_dir / 'demo_case_chronology_report.docx').write_bytes(b'docx')

            append_conversation_log(
                json_path,
                {
                    'asked_at': '2026-03-11T12:30:00+00:00',
                    'question': 'What matters most about the ER visit?',
                    'answer': 'It is the first documented post-accident treatment.',
                    'provider_preset': 'mock',
                    'model_name': 'mock-imaging-provider',
                },
            )

            reports = list_saved_reviews(output_dir)
            self.assertEqual(len(reports), 1)
            self.assertEqual(reports[0]['workflow'], 'chronology')
            self.assertEqual(reports[0]['case_id'], 'demo_case')

            payload = build_saved_review_payload(output_dir, str(json_path))
            self.assertEqual(payload['workflow'], 'chronology')
            self.assertEqual(payload['result']['case_id'], 'demo_case')
            self.assertEqual(len(payload['qa_history']), 1)
            self.assertTrue(payload['docx_report_path'].endswith('.docx'))

    def test_build_review_qa_prompt_uses_structured_context(self) -> None:
        review_payload = {
            'workflow': 'chronology',
            'markdown_report': 'Imaging performed months post-accident reveals soft tissue contusion.\n',
            'result': {
                'case_id': 'demo_case',
                'accident_date': '2025-09-16',
                'pdf_path': 'C:/combined.pdf',
                'model_name': 'qwen3.5:27b',
                'summary': {
                    'encounter_count': 1,
                    'comparison_count': 1,
                    'aggravation_candidate_count': 1,
                    'body_parts': ['cervical spine'],
                    'gap_alerts': [],
                },
                'comparisons': [
                    {
                        'body_part': 'Cervical Spine',
                        'comparison_label': 'POSSIBLE_AGGRAVATION',
                        'pre_accident_summary': 'Mild prior neck pain.',
                        'post_accident_summary': 'Post-accident imaging shows contusion.',
                        'change_summary': 'Soft tissue contusion appears after the crash.',
                        'aggravation_argument': 'The comparison supports aggravation.',
                        'defense_counterpoint': 'Defense may argue there was another event.',
                        'pre_accident_pages': [2],
                        'post_accident_pages': [14],
                    }
                ],
                'encounters': [
                    {
                        'encounter_date': '2025-12-01',
                        'provider': 'Summit Imaging',
                        'specialty': 'Radiology',
                        'encounter_type': 'MRI',
                        'body_parts': ['cervical spine'],
                        'symptoms': ['neck pain'],
                        'diagnoses': ['soft tissue contusion'],
                        'treatments': ['MRI performed'],
                        'medications': [],
                        'work_status': '',
                        'accident_timing': 'POST_ACCIDENT',
                        'causation_assessment': 'AGGRAVATION_POSSIBLE',
                        'significance': 'Imaging months later still shows contusion.',
                        'evidence_quote': 'soft tissue contusion',
                        'source_pages': [14],
                    }
                ],
            },
        }

        system_prompt, user_prompt = build_review_qa_prompt(
            review_payload,
            'What does it tell you that there is soft tissue contusion months after the accident?',
            qa_history=[],
        )

        self.assertIn('saved review', system_prompt.lower())
        self.assertIn('soft tissue contusion', user_prompt.lower())
        self.assertIn('Source pages: 14', user_prompt)
        self.assertIn('USER QUESTION', user_prompt)


if __name__ == '__main__':
    unittest.main()

