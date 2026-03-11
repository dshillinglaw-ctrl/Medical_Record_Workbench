from __future__ import annotations

from pathlib import Path
from typing import Any

from .models import PageText, PdfLoadResult
from .ocr import find_tesseract_executable, ocr_image_bytes


VALID_OCR_MODES = {"off", "auto", "force"}


def _page_needs_ocr(text: str) -> bool:
    normalized = "".join(character for character in text if character.isalnum())
    return len(normalized) < 40


def _page_images_for_ocr(page: Any) -> list[Any]:
    images = list(getattr(page, "images", []))
    if not images:
        return []
    ranked = sorted(images, key=lambda item: len(getattr(item, "data", b"")), reverse=True)
    return [item for item in ranked if len(getattr(item, "data", b"")) >= 2048][:3]


def _ocr_page_images(page: Any, page_number: int) -> tuple[str, list[str]]:
    notes: list[str] = []
    image_entries = _page_images_for_ocr(page)
    if not image_entries:
        return "", [f"OCR skipped page {page_number}: no large embedded page image was found."]

    fragments: list[str] = []
    for image_index, image in enumerate(image_entries, start=1):
        image_name = str(getattr(image, "name", f"page_{page_number}_{image_index}.png"))
        image_bytes = bytes(getattr(image, "data", b""))
        if not image_bytes:
            continue
        try:
            ocr_text = ocr_image_bytes(image_bytes, image_name)
        except Exception as exc:
            notes.append(f"OCR failed on page {page_number} image {image_index}: {exc}")
            continue
        if ocr_text.strip():
            fragments.append(ocr_text.strip())

    combined = "\n\n".join(fragment for fragment in fragments if fragment)
    if combined:
        notes.append(f"OCR recovered text from page {page_number}.")
    elif not notes:
        notes.append(f"OCR ran on page {page_number} but did not recover text.")
    return combined, notes


def _load_pdf_pages_with_notes(
    pdf_path: str | Path,
    *,
    ocr_mode: str = "off",
    max_pages: int | None = None,
) -> PdfLoadResult:
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise RuntimeError(
            "pypdf is required to read PDF files. Install dependencies from pyproject.toml first."
        ) from exc

    mode = (ocr_mode or "off").strip().lower()
    if mode not in VALID_OCR_MODES:
        raise ValueError(f"Unsupported OCR mode: {ocr_mode}")

    path = Path(pdf_path)
    if not path.exists():
        raise FileNotFoundError(f"PDF not found: {path}")

    reader = PdfReader(str(path))
    pages: list[PageText] = []
    notes: list[str] = []

    tesseract_path = find_tesseract_executable() if mode != "off" else None
    if mode == "off":
        notes.append("OCR mode is off. Using embedded PDF text only.")
    elif tesseract_path:
        notes.append(f"OCR mode is {mode}. Tesseract detected at {tesseract_path}.")
    else:
        notes.append(
            "OCR was requested, but Tesseract was not found on this machine. Proceeding with embedded PDF text only."
        )

    ocr_attempted_pages: list[int] = []
    ocr_applied_pages: list[int] = []
    ocr_empty_pages: list[int] = []

    for index, page in enumerate(reader.pages, start=1):
        if max_pages is not None and index > max_pages:
            break

        extracted_text = (page.extract_text() or "").strip()
        final_text = extracted_text
        text_source = "text"

        should_try_ocr = mode == "force" or (mode == "auto" and _page_needs_ocr(extracted_text))
        if should_try_ocr:
            ocr_attempted_pages.append(index)
            if tesseract_path:
                ocr_text, ocr_notes = _ocr_page_images(page, index)
                notes.extend(ocr_notes)
                if ocr_text.strip():
                    if mode == "force" and extracted_text:
                        final_text = f"{extracted_text}\n\n[OCR Fallback]\n{ocr_text.strip()}"
                        text_source = "text+ocr"
                    elif len(ocr_text.strip()) > len(extracted_text):
                        final_text = ocr_text.strip()
                        text_source = "ocr"
                    elif not extracted_text:
                        final_text = ocr_text.strip()
                        text_source = "ocr"
                    ocr_applied_pages.append(index)
                else:
                    ocr_empty_pages.append(index)

        pages.append(PageText(page_number=index, text=final_text, text_source=text_source))

    if max_pages is not None:
        notes.append(f"Preview loader inspected the first {len(pages)} page(s) for intake analysis.")

    if ocr_attempted_pages:
        notes.append(
            f"OCR was attempted on {len(ocr_attempted_pages)} page(s): {', '.join(str(page) for page in ocr_attempted_pages[:12])}"
        )
    if ocr_applied_pages:
        notes.append(
            f"OCR text was applied to {len(ocr_applied_pages)} page(s): {', '.join(str(page) for page in ocr_applied_pages[:12])}"
        )
    if ocr_empty_pages:
        notes.append(
            f"OCR did not recover text on {len(ocr_empty_pages)} page(s): {', '.join(str(page) for page in ocr_empty_pages[:12])}"
        )

    return PdfLoadResult(pages=pages, notes=notes)


def load_pdf_pages_with_notes(pdf_path: str | Path, ocr_mode: str = "off") -> PdfLoadResult:
    return _load_pdf_pages_with_notes(pdf_path, ocr_mode=ocr_mode)


def load_pdf_preview_with_notes(
    pdf_path: str | Path,
    *,
    ocr_mode: str = "off",
    max_pages: int = 3,
) -> PdfLoadResult:
    if max_pages < 1:
        raise ValueError("max_pages must be >= 1")
    return _load_pdf_pages_with_notes(pdf_path, ocr_mode=ocr_mode, max_pages=max_pages)


def load_pdf_pages(pdf_path: str | Path, ocr_mode: str = "off") -> list[PageText]:
    return load_pdf_pages_with_notes(pdf_path, ocr_mode=ocr_mode).pages
