from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import shutil

from .models import SourceDocument


@dataclass(frozen=True)
class SavedPdf:
    original_name: str
    saved_path: Path
    original_order: int = 0
    document_date: str = ""
    provider_hint: str = ""
    document_type: str = ""
    intake_label: str = ""


def _slugify_filename(value: str) -> str:
    cleaned: list[str] = []
    previous_was_separator = False
    for character in value.strip().lower():
        if character.isalnum():
            cleaned.append(character)
            previous_was_separator = False
        elif not previous_was_separator:
            cleaned.append("_")
            previous_was_separator = True
    result = "".join(cleaned).strip("_")
    return result or "medical_record"


def normalize_upload_name(filename: str, used_names: set[str] | None = None) -> str:
    source = str(filename or "medical_record.pdf").replace("\\", "/").strip("/")
    base_name = Path(source).name or "medical_record.pdf"
    stem = _slugify_filename(Path(base_name).stem)
    candidate = f"{stem}.pdf"
    if used_names is None:
        return candidate

    counter = 2
    while candidate in used_names:
        candidate = f"{stem}_{counter}.pdf"
        counter += 1
    used_names.add(candidate)
    return candidate


def save_uploaded_pdfs(upload_dir: Path, uploads: list[tuple[str, object]]) -> list[SavedPdf]:
    upload_dir.mkdir(parents=True, exist_ok=True)
    used_names: set[str] = set()
    saved: list[SavedPdf] = []
    for index, (original_name, source_file) in enumerate(uploads, start=1):
        target_name = normalize_upload_name(original_name, used_names=used_names)
        target_path = upload_dir / target_name
        with target_path.open("wb") as handle:
            shutil.copyfileobj(source_file, handle)
        saved.append(SavedPdf(original_name=str(original_name), saved_path=target_path, original_order=index))
    return saved


def merge_saved_pdfs(saved_pdfs: list[SavedPdf], output_path: Path) -> tuple[Path, list[SourceDocument]]:
    if not saved_pdfs:
        raise ValueError("At least one saved PDF is required.")

    try:
        from pypdf import PdfReader, PdfWriter
    except ImportError as exc:
        raise RuntimeError(
            "pypdf is required to merge PDF files. Install dependencies from pyproject.toml first."
        ) from exc

    if len(saved_pdfs) == 1:
        reader = PdfReader(str(saved_pdfs[0].saved_path))
        page_count = len(reader.pages)
        source = SourceDocument(
            file_name=saved_pdfs[0].original_name,
            file_path=str(saved_pdfs[0].saved_path),
            combined_page_start=1,
            combined_page_end=page_count,
            page_count=page_count,
            original_order=saved_pdfs[0].original_order,
            document_date=saved_pdfs[0].document_date,
            provider_hint=saved_pdfs[0].provider_hint,
            document_type=saved_pdfs[0].document_type,
            intake_label=saved_pdfs[0].intake_label,
        )
        return saved_pdfs[0].saved_path, [source]

    writer = PdfWriter()
    sources: list[SourceDocument] = []
    next_page_number = 1

    for saved in saved_pdfs:
        reader = PdfReader(str(saved.saved_path))
        page_count = len(reader.pages)
        for page in reader.pages:
            writer.add_page(page)
        sources.append(
            SourceDocument(
                file_name=saved.original_name,
                file_path=str(saved.saved_path),
                combined_page_start=next_page_number,
                combined_page_end=next_page_number + page_count - 1,
                page_count=page_count,
                original_order=saved.original_order,
                document_date=saved.document_date,
                provider_hint=saved.provider_hint,
                document_type=saved.document_type,
                intake_label=saved.intake_label,
            )
        )
        next_page_number += page_count

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("wb") as handle:
        writer.write(handle)

    return output_path, sources


__all__ = ["SavedPdf", "merge_saved_pdfs", "normalize_upload_name", "save_uploaded_pdfs"]
