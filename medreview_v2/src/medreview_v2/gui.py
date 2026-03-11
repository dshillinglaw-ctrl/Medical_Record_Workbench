from __future__ import annotations

import cgi
from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
from pathlib import Path
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import threading
import time
from typing import Any
from urllib.parse import urlparse
import uuid
import webbrowser

from . import __version__
from .config import (
    AppConfig,
    CaseSettings,
    ChronologySettings,
    ImagingSettings,
    InputSettings,
    OutputSettings,
    list_provider_presets,
    provider_settings_from_preset,
)
from .intake import analyze_and_order_saved_pdfs
from .models import SourceDocument
from .ocr import find_tesseract_executable
from .pdf_bundle import merge_saved_pdfs, save_uploaded_pdfs
from .pipelines.chronology import run_chronology_pipeline
from .pipelines.imaging import run_imaging_pipeline
from .prompts.review_qa import build_review_qa_prompt
from .providers.factory import build_provider
from .saved_reviews import append_conversation_log, build_saved_review_payload, list_saved_reviews, resolve_saved_review_path


PACKAGE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = PACKAGE_DIR.parents[1]
WEB_DIR = PACKAGE_DIR / "web"
GUI_RUNS_DIR = PROJECT_ROOT / "gui_runs"
GUI_OUTPUT_DIR = PROJECT_ROOT / "outputs"
DEFAULT_JURISDICTION = "WI"


@dataclass(frozen=True)
class GuiRunRequest:
    pdf_name: str
    accident_date: str
    provider_preset: str
    source_pdf_names: tuple[str, ...] = ()
    case_label: str = ""
    client_name: str = ""
    jurisdiction: str = DEFAULT_JURISDICTION
    model_override: str = ""
    ocr_mode: str = "auto"


@dataclass(frozen=True)
class PreparedUploadBundle:
    combined_pdf_path: Path
    source_documents: list[SourceDocument]
    notes: tuple[str, ...] = ()


@dataclass
class GuiJobRecord:
    job_id: str
    workflow: str
    case_id: str
    uploaded_pdf_path: str
    status: str = "queued"
    stage: str = "queued"
    message: str = "Queued"
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    started_at: str = ""
    finished_at: str = ""
    elapsed_seconds: float = 0.0
    estimated_total_seconds: float | None = None
    estimated_seconds_remaining: float | None = None
    current_step: int = 0
    total_steps: int = 0
    error: str = ""
    result_payload: dict[str, Any] | None = None
    _started_monotonic: float = field(default=0.0, repr=False, compare=False)

    def to_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "workflow": self.workflow,
            "case_id": self.case_id,
            "uploaded_pdf_path": self.uploaded_pdf_path,
            "status": self.status,
            "stage": self.stage,
            "message": self.message,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "elapsed_seconds": round(self.elapsed_seconds, 1),
            "estimated_total_seconds": round(self.estimated_total_seconds, 1)
            if self.estimated_total_seconds is not None
            else None,
            "estimated_seconds_remaining": round(self.estimated_seconds_remaining, 1)
            if self.estimated_seconds_remaining is not None
            else None,
            "current_step": self.current_step,
            "total_steps": self.total_steps,
            "error": self.error,
            "result_payload": self.result_payload,
        }


class GuiJobManager:
    def __init__(self) -> None:
        self._jobs: dict[str, GuiJobRecord] = {}
        self._lock = threading.Lock()

    def create_job(
        self,
        workflow: str,
        case_id: str,
        uploaded_pdf_path: str,
        message: str,
        estimated_total_seconds: float | None = None,
    ) -> GuiJobRecord:
        record = GuiJobRecord(
            job_id=uuid.uuid4().hex,
            workflow=workflow,
            case_id=case_id,
            uploaded_pdf_path=uploaded_pdf_path,
            message=message,
            estimated_total_seconds=estimated_total_seconds,
        )
        with self._lock:
            self._jobs[record.job_id] = record
        return record

    def start_job(self, job_id: str, stage: str, message: str) -> None:
        with self._lock:
            record = self._jobs[job_id]
            record.status = "running"
            record.stage = stage
            record.message = message
            record.started_at = datetime.now(timezone.utc).isoformat()
            record._started_monotonic = time.perf_counter()
            record.elapsed_seconds = 0.0
            record.estimated_seconds_remaining = None

    def update_job(
        self,
        job_id: str,
        *,
        stage: str | None = None,
        message: str | None = None,
        current_step: int | None = None,
        total_steps: int | None = None,
    ) -> None:
        with self._lock:
            record = self._jobs[job_id]
            if stage is not None:
                record.stage = stage
            if message is not None:
                record.message = message
            if current_step is not None:
                record.current_step = current_step
            if total_steps is not None:
                record.total_steps = total_steps
            self._refresh_timing(record)

    def complete_job(self, job_id: str, result_payload: dict[str, Any]) -> None:
        with self._lock:
            record = self._jobs[job_id]
            record.status = "completed"
            record.stage = "completed"
            record.message = "Review completed."
            record.finished_at = datetime.now(timezone.utc).isoformat()
            record.result_payload = result_payload
            record.current_step = max(record.total_steps, record.current_step)
            self._refresh_timing(record)
            record.estimated_seconds_remaining = 0.0

    def fail_job(self, job_id: str, error: str) -> None:
        with self._lock:
            record = self._jobs[job_id]
            record.status = "failed"
            record.stage = "failed"
            record.message = error
            record.error = error
            record.finished_at = datetime.now(timezone.utc).isoformat()
            self._refresh_timing(record)
            record.estimated_seconds_remaining = None

    def get_job(self, job_id: str) -> GuiJobRecord | None:
        with self._lock:
            record = self._jobs.get(job_id)
            if record is None:
                return None
            self._refresh_timing(record)
            return record

    def _refresh_timing(self, record: GuiJobRecord) -> None:
        if record._started_monotonic > 0:
            record.elapsed_seconds = max(0.0, time.perf_counter() - record._started_monotonic)
        if record.status == "running" and record.estimated_total_seconds is not None:
            record.estimated_seconds_remaining = max(0.0, record.estimated_total_seconds - record.elapsed_seconds)
        elif record.total_steps > 0 and record.current_step > 0 and record.status == "running":
            remaining_units = max(0, record.total_steps - record.current_step)
            record.estimated_seconds_remaining = record.elapsed_seconds * remaining_units / record.current_step
        elif record.status != "running":
            record.estimated_seconds_remaining = 0.0 if record.status == "completed" else None
        else:
            record.estimated_seconds_remaining = None


@dataclass(frozen=True)
class GuiAppState:
    project_root: Path
    web_dir: Path
    upload_dir: Path
    output_dir: Path
    job_manager: GuiJobManager


def slugify(value: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "_", value.strip().lower())
    cleaned = re.sub(r"_+", "_", cleaned).strip("_")
    return cleaned


def derive_case_id(case_label: str, pdf_name: str, accident_date: str) -> str:
    preferred = slugify(case_label) if case_label else ""
    stem = slugify(Path(pdf_name).stem)
    date_part = accident_date.replace("-", "_") if accident_date else "unknown_date"
    base = preferred or stem or "medical_record"
    return f"{base}_{date_part}"


def build_upload_label(source_pdf_names: list[str]) -> str:
    if not source_pdf_names:
        return "medical_record.pdf"
    if len(source_pdf_names) == 1:
        return Path(source_pdf_names[0]).name or "medical_record.pdf"

    first_stem = slugify(Path(source_pdf_names[0]).stem) or "medical_record"
    more_count = len(source_pdf_names) - 1
    return f"{first_stem}_plus_{more_count}_more.pdf"


def build_gui_app_config(
    request: GuiRunRequest,
    pdf_path: Path,
    output_dir: Path,
) -> AppConfig:
    provider = provider_settings_from_preset(request.provider_preset)
    if request.model_override.strip():
        provider.model = request.model_override.strip()

    config = AppConfig(
        case=CaseSettings(
            case_id=derive_case_id(request.case_label, request.pdf_name, request.accident_date),
            accident_date=request.accident_date,
            client_name=request.client_name.strip(),
            jurisdiction=request.jurisdiction.strip() or DEFAULT_JURISDICTION,
        ),
        inputs=InputSettings(pdf_path=str(pdf_path), ocr_mode=request.ocr_mode.strip() or "auto"),
        provider=provider,
        outputs=OutputSettings(directory=str(output_dir)),
        imaging=ImagingSettings(),
        chronology=ChronologySettings(),
    )
    config.validate()
    return config


def build_presets_payload() -> list[dict[str, str]]:
    presets: list[dict[str, str]] = []
    for item in list_provider_presets():
        aliases = ", ".join(item["aliases"])
        presets.append(
            {
                "name": item["name"],
                "label": item["label"],
                "note": item["note"],
                "kind": item["kind"],
                "model": item["model"],
                "base_url": item["base_url"],
                "api_key_env": item["api_key_env"],
                "aliases": aliases,
            }
        )
    return presets


def build_capabilities_payload() -> dict[str, Any]:
    tesseract_path = find_tesseract_executable()
    return {
        "presets": build_presets_payload(),
        "ocr": {
            "available": bool(tesseract_path),
            "engine": "tesseract",
            "path": str(tesseract_path) if tesseract_path else "",
        },
        "version": __version__,
    }


def _set_cache_headers(handler: BaseHTTPRequestHandler) -> None:
    handler.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
    handler.send_header("Pragma", "no-cache")
    handler.send_header("Expires", "0")


def _json_response(handler: BaseHTTPRequestHandler, status: int, payload: dict[str, Any]) -> None:
    body = json.dumps(payload).encode("utf-8")
    handler.send_response(status)
    _set_cache_headers(handler)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


def _text_response(handler: BaseHTTPRequestHandler, status: int, body: str, content_type: str) -> None:
    encoded = body.encode("utf-8")
    handler.send_response(status)
    _set_cache_headers(handler)
    handler.send_header("Content-Type", f"{content_type}; charset=utf-8")
    handler.send_header("Content-Length", str(len(encoded)))
    handler.end_headers()
    handler.wfile.write(encoded)


def _read_static_text(state: GuiAppState, relative_path: str) -> str:
    target = (state.web_dir / relative_path).resolve()
    if state.web_dir not in target.parents and target != state.web_dir:
        raise FileNotFoundError(relative_path)
    return target.read_text(encoding="utf-8")


def _render_index_html(state: GuiAppState) -> str:
    html = _read_static_text(state, "index.html")
    capabilities_json = json.dumps(build_capabilities_payload())
    version_token = __version__.replace('"', "")
    html = html.replace(
        '<link rel="stylesheet" href="/styles.css">',
        f'<link rel="stylesheet" href="/styles.css?v={version_token}">',
    )
    html = html.replace(
        '<script src="/app.js" defer></script>',
        f'<script>window.__MEDREVIEW_CAPABILITIES__ = {capabilities_json}; window.__MEDREVIEW_VERSION__ = "{version_token}";</script>\n  <script src="/app.js?v={version_token}" defer></script>',
    )
    return html


def _parse_json_body(handler: BaseHTTPRequestHandler) -> dict[str, Any]:
    length = int(handler.headers.get("Content-Length", "0") or "0")
    raw = handler.rfile.read(length) if length else b"{}"
    if not raw:
        return {}
    return json.loads(raw.decode("utf-8"))


def _build_provider_for_request(provider_preset: str, model_override: str):
    provider_settings = provider_settings_from_preset(provider_preset)
    if model_override.strip():
        provider_settings.model = model_override.strip()
    return build_provider(provider_settings)


def _build_saved_reviews_payload(state: GuiAppState) -> dict[str, Any]:
    return {
        "ok": True,
        "reports": list_saved_reviews(state.output_dir),
    }


def _load_saved_review(state: GuiAppState, report_path: str) -> dict[str, Any]:
    return build_saved_review_payload(state.output_dir, report_path)


def _ask_saved_review_question(state: GuiAppState, payload: dict[str, Any]) -> dict[str, Any]:
    report_path = str(payload.get("report_path", "")).strip()
    question = str(payload.get("question", "")).strip()
    provider_preset = str(payload.get("provider_preset", "home_qwen27")).strip() or "home_qwen27"
    model_override = str(payload.get("model_override", "")).strip()

    if not question:
        raise ValueError("Please enter a question about the saved review.")

    review_payload = build_saved_review_payload(state.output_dir, report_path)
    provider = _build_provider_for_request(provider_preset, model_override)
    health = provider.healthcheck()
    if not health.get("ok"):
        raise RuntimeError(health.get("message", "Provider healthcheck failed."))
    if health.get("models") and health.get("model_available") is False:
        raise RuntimeError(f"Configured model '{provider.settings.model}' is not available on the provider.")

    system_prompt, user_prompt = build_review_qa_prompt(
        review_payload,
        question,
        qa_history=review_payload.get("qa_history", []),
    )
    answer = provider.chat_text(system_prompt, user_prompt).strip()
    if not answer:
        answer = "The model returned an empty answer for this follow-up question."

    json_report_path = resolve_saved_review_path(state.output_dir, report_path)
    entry = {
        "asked_at": datetime.now(timezone.utc).isoformat(),
        "question": question,
        "answer": answer,
        "provider_preset": provider_preset,
        "model_name": provider.settings.model,
    }
    log_path = append_conversation_log(json_report_path, entry)
    refreshed_payload = build_saved_review_payload(state.output_dir, str(json_report_path))
    return {
        "ok": True,
        "entry": entry,
        "qa_history": refreshed_payload.get("qa_history", []),
        "qa_log_path": str(log_path),
        "report_payload": refreshed_payload,
        "provider_health": health,
    }


def _safe_pdf_page_count(pdf_path: Path) -> int:
    try:
        from pypdf import PdfReader
    except ImportError:
        return 0

    try:
        return len(PdfReader(str(pdf_path)).pages)
    except Exception:
        return 0


def _estimate_review_duration_seconds(workflow: str, request: GuiRunRequest, pdf_path: Path) -> float | None:
    page_count = _safe_pdf_page_count(pdf_path)
    if page_count <= 0:
        return None

    model_hint = (request.model_override.strip() or provider_settings_from_preset(request.provider_preset).model).lower()
    preset_hint = request.provider_preset.strip().lower()

    if "llama" in model_hint or "70b" in model_hint or preset_hint == "home_llama70":
        imaging_base, imaging_per_page = 150.0, 28.0
        chronology_base, chronology_per_page = 190.0, 36.0
    elif "a3b" in model_hint or preset_hint == "home_qwen32_a3b":
        imaging_base, imaging_per_page = 80.0, 14.0
        chronology_base, chronology_per_page = 105.0, 20.0
    elif "anthropic" in preset_hint or "sonnet" in model_hint:
        imaging_base, imaging_per_page = 40.0, 6.0
        chronology_base, chronology_per_page = 55.0, 8.0
    elif "openai" in preset_hint or "gpt" in model_hint:
        imaging_base, imaging_per_page = 35.0, 5.0
        chronology_base, chronology_per_page = 50.0, 7.0
    else:
        imaging_base, imaging_per_page = 95.0, 16.0
        chronology_base, chronology_per_page = 125.0, 24.0

    if workflow == "chronology":
        return chronology_base + (chronology_per_page * page_count)
    return imaging_base + (imaging_per_page * page_count)


def _build_run_directory(state: GuiAppState, case_id: str) -> Path:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    return state.upload_dir / f"{stamp}_{case_id}"


def _collect_pdf_file_fields(form: cgi.FieldStorage) -> list[Any]:
    if "pdf_file" not in form:
        raise ValueError("Please drop one or more PDFs or choose a folder to upload.")

    raw_fields = form["pdf_file"]
    fields = raw_fields if isinstance(raw_fields, list) else [raw_fields]
    file_fields: list[Any] = []
    for field_item in fields:
        if not getattr(field_item, "filename", ""):
            continue
        file_name = str(field_item.filename)
        if Path(file_name).suffix.lower() != ".pdf":
            raise ValueError("All uploaded files must be PDFs.")
        file_fields.append(field_item)

    if not file_fields:
        raise ValueError("Please choose at least one PDF file.")
    return file_fields


def _parse_and_bundle_uploads(state: GuiAppState, handler: BaseHTTPRequestHandler) -> tuple[GuiRunRequest, PreparedUploadBundle]:
    form = cgi.FieldStorage(
        fp=handler.rfile,
        headers=handler.headers,
        environ={
            "REQUEST_METHOD": "POST",
            "CONTENT_TYPE": handler.headers.get("Content-Type", ""),
            "CONTENT_LENGTH": handler.headers.get("Content-Length", "0"),
        },
        keep_blank_values=True,
    )

    file_fields = _collect_pdf_file_fields(form)
    expected_count_raw = form.getfirst("selected_file_count", "").strip()
    if expected_count_raw:
        try:
            expected_count = int(expected_count_raw)
        except ValueError as exc:
            raise ValueError("selected_file_count must be an integer when provided.") from exc
        if expected_count > 0 and len(file_fields) != expected_count:
            raise ValueError(
                f"The browser showed {expected_count} selected PDF(s), but the upload request delivered {len(file_fields)}. "
                "Please hard refresh the GUI with Ctrl+F5 and try the upload again."
            )
    source_pdf_names = [str(item.filename) for item in file_fields]
    upload_label = build_upload_label(source_pdf_names)
    request = GuiRunRequest(
        pdf_name=upload_label,
        accident_date=form.getfirst("accident_date", "").strip(),
        provider_preset=form.getfirst("provider_preset", "").strip() or "home_qwen27",
        source_pdf_names=tuple(source_pdf_names),
        case_label=form.getfirst("case_label", "").strip(),
        client_name=form.getfirst("client_name", "").strip(),
        jurisdiction=form.getfirst("jurisdiction", DEFAULT_JURISDICTION).strip() or DEFAULT_JURISDICTION,
        model_override=form.getfirst("model_override", "").strip(),
        ocr_mode=form.getfirst("ocr_mode", "auto").strip() or "auto",
    )

    case_id = derive_case_id(request.case_label, request.pdf_name, request.accident_date)
    run_dir = _build_run_directory(state, case_id)
    source_dir = run_dir / "source_pdfs"
    saved_pdfs = save_uploaded_pdfs(
        source_dir,
        [(str(field_item.filename), field_item.file) for field_item in file_fields],
    )
    ordered_saved_pdfs, intake_notes = analyze_and_order_saved_pdfs(saved_pdfs, ocr_mode=request.ocr_mode)
    combined_name = f"{slugify(case_id) or 'medical_records'}_combined.pdf"
    combined_pdf_path, source_documents = merge_saved_pdfs(ordered_saved_pdfs, run_dir / combined_name)
    bundle = PreparedUploadBundle(
        combined_pdf_path=combined_pdf_path,
        source_documents=source_documents,
        notes=tuple(intake_notes),
    )
    return request, bundle


def _build_health_payload(provider_preset: str, model_override: str) -> dict[str, Any]:
    provider = provider_settings_from_preset(provider_preset)
    if model_override.strip():
        provider.model = model_override.strip()
    return build_provider(provider).healthcheck()


def _build_pre_notes(bundle: PreparedUploadBundle) -> list[str]:
    notes = list(bundle.notes)
    notes.extend(
        [
            f"Prepared intake bundle from {len(bundle.source_documents)} source PDF(s).",
            f"Combined PDF path: {bundle.combined_pdf_path}",
        ]
    )
    if bundle.source_documents:
        preview = "; ".join(
            f"{source.intake_label or source.file_name} -> pages {source.combined_page_start}-{source.combined_page_end}"
            for source in bundle.source_documents[:6]
        )
        if len(bundle.source_documents) > 6:
            preview += f"; +{len(bundle.source_documents) - 6} more source PDF(s)"
        notes.append(f"Source PDF ranges: {preview}")
    return notes


def _build_completed_payload(
    state: GuiAppState,
    workflow: str,
    request: GuiRunRequest,
    bundle: PreparedUploadBundle,
) -> dict[str, Any]:
    config = build_gui_app_config(request, pdf_path=bundle.combined_pdf_path, output_dir=state.output_dir)
    provider = build_provider(config.provider)
    health = provider.healthcheck()
    if not health.get("ok"):
        raise RuntimeError(health.get("message", "Provider healthcheck failed."))
    if health.get("models") and health.get("model_available") is False:
        raise RuntimeError(f"Configured model '{config.provider.model}' is not available on the provider.")

    pre_notes = _build_pre_notes(bundle)
    if workflow == "imaging":
        result = run_imaging_pipeline(
            config,
            provider,
            source_documents=bundle.source_documents,
            pre_notes=pre_notes,
        )
        bundle_paths = {
            "json_report_path": str(state.output_dir / f"{result.case_id}_imaging_report.json"),
            "markdown_report_path": str(state.output_dir / f"{result.case_id}_imaging_report.md"),
            "csv_report_path": "",
            "docx_report_path": "",
        }
    elif workflow == "chronology":
        result = run_chronology_pipeline(
            config,
            provider,
            source_documents=bundle.source_documents,
            pre_notes=pre_notes,
        )
        bundle_paths = {
            "json_report_path": str(state.output_dir / f"{result.case_id}_chronology_report.json"),
            "markdown_report_path": str(state.output_dir / f"{result.case_id}_chronology_report.md"),
            "csv_report_path": str(state.output_dir / f"{result.case_id}_chronology_report.csv"),
            "docx_report_path": str(state.output_dir / f"{result.case_id}_chronology_report.docx"),
        }
    else:
        raise ValueError(f"Unsupported workflow: {workflow}")

    markdown_report = ""
    markdown_path = Path(bundle_paths["markdown_report_path"])
    if markdown_path.exists():
        markdown_report = markdown_path.read_text(encoding="utf-8")

    return {
        "ok": True,
        "workflow": workflow,
        "result": result.to_dict(),
        "provider_health": health,
        "uploaded_pdf_path": str(bundle.combined_pdf_path),
        "json_report_path": bundle_paths["json_report_path"],
        "markdown_report_path": bundle_paths["markdown_report_path"],
        "csv_report_path": bundle_paths["csv_report_path"],
        "docx_report_path": bundle_paths["docx_report_path"],
        "markdown_report": markdown_report,
    }


def _run_job(
    state: GuiAppState,
    job_id: str,
    workflow: str,
    request: GuiRunRequest,
    bundle: PreparedUploadBundle,
) -> None:
    provider_label = request.model_override.strip() or request.provider_preset
    state.job_manager.start_job(
        job_id,
        stage="preflight",
        message=f"Checking provider and model for {provider_label}.",
    )
    try:
        state.job_manager.update_job(
            job_id,
            stage="analysis",
            message=f"Running {workflow} review across {len(bundle.source_documents)} source PDF(s). Large local models can take several minutes.",
            current_step=1,
            total_steps=2,
        )
        payload = _build_completed_payload(state, workflow, request, bundle)
        state.job_manager.complete_job(job_id, payload)
    except Exception as exc:
        state.job_manager.fail_job(job_id, str(exc))


def _start_workflow_job(
    state: GuiAppState,
    workflow: str,
    request: GuiRunRequest,
    bundle: PreparedUploadBundle,
) -> GuiJobRecord:
    case_id = derive_case_id(request.case_label, request.pdf_name, request.accident_date)
    build_gui_app_config(request, pdf_path=bundle.combined_pdf_path, output_dir=state.output_dir)
    record = state.job_manager.create_job(
        workflow=workflow,
        case_id=case_id,
        uploaded_pdf_path=str(bundle.combined_pdf_path),
        message=f"Saved {len(bundle.source_documents)} source PDF(s). Waiting to start review.",
        estimated_total_seconds=_estimate_review_duration_seconds(workflow, request, bundle.combined_pdf_path),
    )
    worker = threading.Thread(
        target=_run_job,
        args=(state, record.job_id, workflow, request, bundle),
        daemon=True,
    )
    worker.start()
    return record


def create_request_handler(state: GuiAppState):
    class MedReviewGuiHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args) -> None:
            del format, args

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            if parsed.path in {"/", "/index.html"}:
                _text_response(self, 200, _render_index_html(state), "text/html")
                return
            if parsed.path == "/styles.css":
                _text_response(self, 200, _read_static_text(state, "styles.css"), "text/css")
                return
            if parsed.path == "/app.js":
                _text_response(self, 200, _read_static_text(state, "app.js"), "application/javascript")
                return
            if parsed.path == "/api/presets":
                _json_response(self, 200, {"ok": True, **build_capabilities_payload()})
                return
            if parsed.path == "/api/reports":
                _json_response(self, 200, _build_saved_reviews_payload(state))
                return
            if parsed.path.startswith("/api/jobs/"):
                job_id = parsed.path.rsplit("/", 1)[-1]
                job = state.job_manager.get_job(job_id)
                if job is None:
                    _json_response(self, 404, {"ok": False, "error": "Job not found"})
                else:
                    _json_response(self, 200, {"ok": True, "job": job.to_dict()})
                return
            _json_response(self, 404, {"ok": False, "error": "Not found"})

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            if parsed.path == "/api/healthcheck":
                try:
                    payload = _parse_json_body(self)
                    provider_preset = str(payload.get("provider_preset", "home_qwen27")).strip() or "home_qwen27"
                    model_override = str(payload.get("model_override", "")).strip()
                    health = _build_health_payload(provider_preset, model_override)
                    _json_response(self, 200, {"ok": True, "health": health})
                except Exception as exc:
                    _json_response(self, 400, {"ok": False, "error": str(exc)})
                return

            if parsed.path == "/api/load-report":
                try:
                    payload = _parse_json_body(self)
                    report_path = str(payload.get("report_path", "")).strip()
                    _json_response(self, 200, _load_saved_review(state, report_path))
                except Exception as exc:
                    _json_response(self, 400, {"ok": False, "error": str(exc)})
                return

            if parsed.path == "/api/ask-review":
                try:
                    payload = _parse_json_body(self)
                    _json_response(self, 200, _ask_saved_review_question(state, payload))
                except Exception as exc:
                    _json_response(self, 400, {"ok": False, "error": str(exc)})
                return

            if parsed.path in {"/api/run-imaging", "/api/run-chronology"}:
                try:
                    workflow = "chronology" if parsed.path.endswith("chronology") else "imaging"
                    request, bundle = _parse_and_bundle_uploads(state, self)
                    record = _start_workflow_job(state, workflow, request, bundle)
                    _json_response(self, 200, {"ok": True, "job": record.to_dict()})
                except Exception as exc:
                    _json_response(self, 400, {"ok": False, "error": str(exc)})
                return

            _json_response(self, 404, {"ok": False, "error": "Not found"})

    return MedReviewGuiHandler


def create_gui_server(host: str = "127.0.0.1", port: int = 8765) -> tuple[ThreadingHTTPServer, str]:
    state = GuiAppState(
        project_root=PROJECT_ROOT,
        web_dir=WEB_DIR,
        upload_dir=GUI_RUNS_DIR,
        output_dir=GUI_OUTPUT_DIR,
        job_manager=GuiJobManager(),
    )
    server = ThreadingHTTPServer((host, port), create_request_handler(state))
    display_host = "127.0.0.1" if host in {"0.0.0.0", ""} else host
    url = f"http://{display_host}:{server.server_port}"
    return server, url


def run_gui(host: str = "127.0.0.1", port: int = 8765, open_browser: bool = True) -> None:
    server, url = create_gui_server(host=host, port=port)
    launch_url = f"{url}/?v={datetime.now().strftime('%Y%m%d%H%M%S')}"
    print(f"MedReview GUI listening at {url}")
    print(f"Uploads are stored in {GUI_RUNS_DIR}")
    print(f"Reports are written to {GUI_OUTPUT_DIR}")
    if open_browser:
        webbrowser.open(launch_url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("Stopping MedReview GUI...")
    finally:
        server.server_close()


__all__ = [
    "GuiRunRequest",
    "PreparedUploadBundle",
    "build_capabilities_payload",
    "build_gui_app_config",
    "build_presets_payload",
    "create_gui_server",
    "derive_case_id",
    "run_gui",
    "slugify",
]













