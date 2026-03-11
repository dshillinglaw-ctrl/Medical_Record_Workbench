from __future__ import annotations

import json
from pathlib import Path
import shutil
import tempfile
import threading
import time
import urllib.error
import urllib.request
import unittest
from unittest import mock

from medreview_v2.gui import GuiRunRequest, build_gui_app_config, create_gui_server, derive_case_id
from tests.pdf_fixture import write_text_pdf


class GuiHelpersTests(unittest.TestCase):
    def test_derive_case_id_uses_case_label_when_present(self) -> None:
        case_id = derive_case_id('Smith MRI Review', 'MRI Sample.pdf', '2025-09-16')
        self.assertEqual(case_id, 'smith_mri_review_2025_09_16')

    def test_build_gui_app_config_applies_model_override(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            pdf_path = Path(temp_dir) / 'sample.pdf'
            pdf_path.write_bytes(b'%PDF-1.4\n')
            output_dir = Path(temp_dir) / 'outputs'
            request = GuiRunRequest(
                pdf_name='sample.pdf',
                accident_date='2025-09-16',
                provider_preset='home_qwen32_a3b',
                client_name='Client Name',
                model_override='custom-model-tag',
                ocr_mode='auto',
            )

            config = build_gui_app_config(request, pdf_path=pdf_path, output_dir=output_dir)
            self.assertEqual(config.case.case_id, 'sample_2025_09_16')
            self.assertEqual(config.provider.model, 'custom-model-tag')
            self.assertEqual(config.provider.kind, 'ollama')
            self.assertEqual(config.output_dir, output_dir)
            self.assertEqual(config.inputs.ocr_mode, 'auto')


def build_json_request(url: str, payload: dict[str, object]) -> urllib.request.Request:
    body = json.dumps(payload).encode('utf-8')
    return urllib.request.Request(
        url,
        method='POST',
        data=body,
        headers={'Content-Type': 'application/json'},
    )


def build_multipart_request(url: str, fields: dict[str, str], files: list[tuple[str, Path]]) -> urllib.request.Request:
    boundary = '----MedReviewGuiBoundary'
    body = b''
    for name, value in fields.items():
        body += (
            f'--{boundary}\r\n'
            f'Content-Disposition: form-data; name="{name}"\r\n\r\n'
            f'{value}\r\n'
        ).encode('utf-8')
    for file_name, file_path in files:
        body += (
            f'--{boundary}\r\n'
            f'Content-Disposition: form-data; name="pdf_file"; filename="{file_name}"\r\n'
            'Content-Type: application/pdf\r\n\r\n'
        ).encode('utf-8')
        body += file_path.read_bytes()
        body += b'\r\n'
    body += f'--{boundary}--\r\n'.encode('utf-8')
    return urllib.request.Request(
        url,
        method='POST',
        data=body,
        headers={'Content-Type': f'multipart/form-data; boundary={boundary}'},
    )


class GuiServerTests(unittest.TestCase):
    def test_presets_endpoint_returns_data(self) -> None:
        server, url = create_gui_server(port=0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with urllib.request.urlopen(f'{url}/api/presets', timeout=5) as response:
                payload = json.loads(response.read().decode('utf-8'))
            self.assertTrue(payload['ok'])
            preset_names = {item['name'] for item in payload['presets']}
            self.assertIn('home_qwen27', preset_names)
            self.assertIn('home_llama70', preset_names)
            self.assertIn('ocr', payload)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

    def test_app_js_is_served_as_utf8_text(self) -> None:
        server, url = create_gui_server(port=0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with urllib.request.urlopen(f'{url}/app.js', timeout=5) as response:
                body = response.read().decode('utf-8')
            self.assertIn('async function boot()', body)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

    def test_run_imaging_endpoint_starts_background_job_for_multiple_pdfs(self) -> None:
        server, url = create_gui_server(port=0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        uploaded_pdf_path: Path | None = None

        def fake_completed_payload(state, workflow, request, bundle):
            del state
            self.assertEqual(workflow, 'imaging')
            self.assertEqual(len(request.source_pdf_names), 2)
            self.assertEqual(len(bundle.source_documents), 2)
            self.assertTrue(bundle.combined_pdf_path.exists())

            from pypdf import PdfReader

            self.assertEqual(len(PdfReader(str(bundle.combined_pdf_path)).pages), 3)
            time.sleep(0.05)
            return {
                'ok': True,
                'workflow': workflow,
                'result': {
                    'case_id': 'demo_case',
                    'model_name': 'mock-provider',
                    'studies': [],
                    'source_documents': [source.__dict__ for source in bundle.source_documents],
                    'notes': ['Bundle prepared.'],
                },
                'provider_health': {'ok': True},
                'uploaded_pdf_path': str(bundle.combined_pdf_path),
                'json_report_path': 'demo.json',
                'markdown_report_path': 'demo.md',
                'csv_report_path': '',
                'markdown_report': '# Demo',
            }

        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            first_pdf = write_text_pdf(root / 'er.pdf', [['ER note']])
            second_pdf = write_text_pdf(root / 'pt.pdf', [['PT eval'], ['PT visit']])
            request = build_multipart_request(
                f'{url}/api/run-imaging',
                {
                    'accident_date': '2025-09-16',
                    'provider_preset': 'home_qwen27',
                    'case_label': 'GUI Job Test',
                    'client_name': 'Client Test',
                    'ocr_mode': 'off',
                    'jurisdiction': 'WI',
                    'selected_file_count': '2',
                },
                [
                    ('records/er.pdf', first_pdf),
                    ('records/pt.pdf', second_pdf),
                ],
            )

            try:
                with mock.patch('medreview_v2.gui._build_completed_payload', side_effect=fake_completed_payload):
                    with urllib.request.urlopen(request, timeout=5) as response:
                        payload = json.loads(response.read().decode('utf-8'))
                    self.assertTrue(payload['ok'])
                    job = payload['job']
                    uploaded_pdf_path = Path(job['uploaded_pdf_path'])
                    self.assertTrue(uploaded_pdf_path.exists())
                    self.assertIsNotNone(job['estimated_total_seconds'])

                    completed_job = None
                    deadline = time.time() + 5.0
                    while time.time() < deadline:
                        with urllib.request.urlopen(f"{url}/api/jobs/{job['job_id']}", timeout=5) as response:
                            job_payload = json.loads(response.read().decode('utf-8'))
                        if job_payload['job']['status'] == 'completed':
                            completed_job = job_payload['job']
                            break
                        time.sleep(0.05)

                    self.assertIsNotNone(completed_job)
                    self.assertEqual(completed_job['result_payload']['workflow'], 'imaging')
                    self.assertEqual(completed_job['result_payload']['markdown_report'], '# Demo')
                    self.assertEqual(len(completed_job['result_payload']['result']['source_documents']), 2)
            finally:
                if uploaded_pdf_path is not None:
                    shutil.rmtree(uploaded_pdf_path.parent, ignore_errors=True)
                server.shutdown()
                server.server_close()
                thread.join(timeout=5)

    def test_run_imaging_endpoint_rejects_upload_count_mismatch(self) -> None:
        server, url = create_gui_server(port=0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with tempfile.TemporaryDirectory() as tmp_dir:
                root = Path(tmp_dir)
                first_pdf = write_text_pdf(root / 'er.pdf', [['ER note']])
                request = build_multipart_request(
                    f'{url}/api/run-imaging',
                    {
                        'accident_date': '2025-09-16',
                        'provider_preset': 'home_qwen27',
                        'ocr_mode': 'off',
                        'jurisdiction': 'WI',
                        'selected_file_count': '2',
                    },
                    [('records/er.pdf', first_pdf)],
                )
                with self.assertRaises(urllib.error.HTTPError) as exc:
                    urllib.request.urlopen(request, timeout=5)
                self.assertEqual(exc.exception.code, 400)
                error_payload = json.loads(exc.exception.read().decode('utf-8'))
                self.assertIn('selected PDF(s)', error_payload['error'])
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)


class SavedReviewGuiServerTests(unittest.TestCase):
    def test_saved_review_endpoints_can_load_and_question_a_report(self) -> None:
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

            with mock.patch('medreview_v2.gui.GUI_OUTPUT_DIR', output_dir):
                server, url = create_gui_server(port=0)
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                try:
                    with urllib.request.urlopen(f'{url}/api/reports', timeout=5) as response:
                        reports_payload = json.loads(response.read().decode('utf-8'))
                    self.assertTrue(reports_payload['ok'])
                    self.assertEqual(len(reports_payload['reports']), 1)

                    load_request = build_json_request(
                        f'{url}/api/load-report',
                        {'report_path': str(json_path)},
                    )
                    with urllib.request.urlopen(load_request, timeout=5) as response:
                        load_payload = json.loads(response.read().decode('utf-8'))
                    self.assertTrue(load_payload['ok'])
                    self.assertEqual(load_payload['workflow'], 'chronology')
                    self.assertEqual(load_payload['result']['case_id'], 'demo_case')

                    ask_request = build_json_request(
                        f'{url}/api/ask-review',
                        {
                            'report_path': str(json_path),
                            'question': 'Why does the first ER visit matter?',
                            'provider_preset': 'mock',
                            'model_override': '',
                        },
                    )
                    with urllib.request.urlopen(ask_request, timeout=5) as response:
                        ask_payload = json.loads(response.read().decode('utf-8'))
                    self.assertTrue(ask_payload['ok'])
                    self.assertEqual(ask_payload['entry']['answer'], 'Mock provider response.')
                    self.assertEqual(len(ask_payload['qa_history']), 1)
                    self.assertTrue(Path(ask_payload['qa_log_path']).exists())
                    self.assertEqual(ask_payload['report_payload']['workflow'], 'chronology')
                finally:
                    server.shutdown()
                    server.server_close()
                    thread.join(timeout=5)


if __name__ == '__main__':
    unittest.main()



