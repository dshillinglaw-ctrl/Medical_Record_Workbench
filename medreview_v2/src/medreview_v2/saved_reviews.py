from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
from typing import Any


REPORT_SUFFIXES = {
    'chronology': '_chronology_report.json',
    'imaging': '_imaging_report.json',
}


def resolve_saved_review_path(output_dir: Path, raw_path: str) -> Path:
    if not raw_path.strip():
        raise ValueError('A saved review path is required.')

    candidate = Path(raw_path)
    if not candidate.is_absolute():
        candidate = (output_dir / candidate).resolve()
    else:
        candidate = candidate.resolve()

    output_root = output_dir.resolve()
    if candidate != output_root and output_root not in candidate.parents:
        raise ValueError('Saved review path must be inside the outputs folder.')
    if not candidate.name.endswith('_report.json'):
        raise ValueError('Saved review path must point to a *_report.json file.')
    if not candidate.exists():
        raise FileNotFoundError(f'Saved review not found: {candidate}')
    return candidate


def conversation_log_path(json_report_path: Path) -> Path:
    return json_report_path.with_name(f'{json_report_path.stem}_qa_log.jsonl')


def load_conversation_log(json_report_path: Path) -> list[dict[str, Any]]:
    log_path = conversation_log_path(json_report_path)
    if not log_path.exists():
        return []

    entries: list[dict[str, Any]] = []
    with log_path.open('r', encoding='utf-8') as handle:
        for raw_line in handle:
            line = raw_line.strip()
            if not line:
                continue
            try:
                payload = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(payload, dict):
                entries.append(payload)
    return entries


def append_conversation_log(json_report_path: Path, entry: dict[str, Any]) -> Path:
    log_path = conversation_log_path(json_report_path)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open('a', encoding='utf-8') as handle:
        handle.write(json.dumps(entry, ensure_ascii=True) + '\n')
    return log_path


def _workflow_from_result(path: Path, payload: dict[str, Any]) -> str:
    name = path.name.lower()
    if name.endswith(REPORT_SUFFIXES['chronology']) or isinstance(payload.get('encounters'), list):
        return 'chronology'
    if name.endswith(REPORT_SUFFIXES['imaging']) or isinstance(payload.get('studies'), list):
        return 'imaging'
    raise ValueError(f'Could not determine review type for {path.name}')


def _read_report_json(path: Path) -> dict[str, Any]:
    with path.open('r', encoding='utf-8-sig') as handle:
        payload = json.load(handle)
    if not isinstance(payload, dict):
        raise ValueError(f'Saved review payload must be a JSON object: {path}')
    return payload


def _report_sidecar_paths(json_path: Path, workflow: str) -> dict[str, Path | None]:
    markdown_path = json_path.with_suffix('.md')
    csv_path = json_path.with_suffix('.csv') if workflow == 'chronology' else None
    docx_path = json_path.with_suffix('.docx') if workflow == 'chronology' else None
    return {
        'markdown': markdown_path,
        'csv': csv_path,
        'docx': docx_path,
        'qa_log': conversation_log_path(json_path),
    }


def _metadata_from_report(path: Path, payload: dict[str, Any], workflow: str) -> dict[str, Any]:
    generated_at = str(payload.get('generated_at', '')).strip()
    case_id = str(payload.get('case_id', path.stem)).strip() or path.stem
    display_time = generated_at
    if generated_at:
        try:
            display_time = datetime.fromisoformat(generated_at.replace('Z', '+00:00')).strftime('%Y-%m-%d %H:%M')
        except ValueError:
            display_time = generated_at
    label = f"{workflow.title()} | {case_id}"
    if display_time:
        label = f"{label} | {display_time}"
    return {
        'label': label,
        'workflow': workflow,
        'case_id': case_id,
        'model_name': str(payload.get('model_name', '')).strip(),
        'provider_kind': str(payload.get('provider_kind', '')).strip(),
        'generated_at': generated_at,
        'json_report_path': str(path),
        'pdf_path': str(payload.get('pdf_path', '')).strip(),
    }


def list_saved_reviews(output_dir: Path) -> list[dict[str, Any]]:
    output_dir = output_dir.resolve()
    if not output_dir.exists():
        return []

    reports: list[dict[str, Any]] = []
    for path in sorted(output_dir.glob('*_report.json'), key=lambda item: item.stat().st_mtime, reverse=True):
        try:
            payload = _read_report_json(path)
            workflow = _workflow_from_result(path, payload)
            metadata = _metadata_from_report(path, payload, workflow)
        except Exception:
            continue
        reports.append(metadata)
    return reports


def build_saved_review_payload(output_dir: Path, raw_path: str) -> dict[str, Any]:
    output_dir = output_dir.resolve()
    json_path = resolve_saved_review_path(output_dir, raw_path)
    result = _read_report_json(json_path)
    workflow = _workflow_from_result(json_path, result)
    sidecars = _report_sidecar_paths(json_path, workflow)
    markdown_path = sidecars['markdown']
    markdown_report = ''
    if markdown_path and markdown_path.exists():
        markdown_report = markdown_path.read_text(encoding='utf-8')

    metadata = _metadata_from_report(json_path, result, workflow)
    qa_history = load_conversation_log(json_path)
    csv_path = sidecars['csv']
    docx_path = sidecars['docx']

    return {
        'ok': True,
        'workflow': workflow,
        'result': result,
        'provider_health': {
            'ok': True,
            'kind': str(result.get('provider_kind', '')).strip(),
            'model': str(result.get('model_name', '')).strip(),
            'message': 'Loaded from saved review output.',
        },
        'uploaded_pdf_path': str(result.get('pdf_path', '')).strip(),
        'json_report_path': str(json_path),
        'markdown_report_path': str(markdown_path) if markdown_path and markdown_path.exists() else '',
        'csv_report_path': str(csv_path) if csv_path and csv_path.exists() else '',
        'docx_report_path': str(docx_path) if docx_path and docx_path.exists() else '',
        'markdown_report': markdown_report,
        'qa_history': qa_history,
        'qa_log_path': str(sidecars['qa_log']),
        'saved_review': metadata,
    }


__all__ = [
    'append_conversation_log',
    'build_saved_review_payload',
    'conversation_log_path',
    'list_saved_reviews',
    'load_conversation_log',
    'resolve_saved_review_path',
]
