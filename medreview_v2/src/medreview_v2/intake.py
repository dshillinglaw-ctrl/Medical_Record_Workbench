from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime
from pathlib import Path
import re

from .pdf_bundle import SavedPdf
from .pdf_text import load_pdf_preview_with_notes


DATE_CONTEXT_HINTS = (
    "date of service",
    "dos",
    "visit date",
    "encounter date",
    "exam date",
    "service date",
    "admission date",
    "discharge date",
    "procedure date",
    "report date",
)

DOCUMENT_TYPE_PATTERNS: list[tuple[str, tuple[str, ...]]] = [
    ("Billing / Lien", ("invoice", "billing", "charges", "cpt", "lien", "statement", "balance")),
    ("Emergency Department", ("emergency department", "emergency room", "motor vehicle collision", "mvc", "er visit", "ed visit")),
    ("Imaging", ("mri", "ct", "x-ray", "xray", "radiology", "impression", "ultrasound", "findings")),
    ("Orthopedics", ("orthopedic", "orthopaedic", "sports medicine", "joint exam")),
    ("Pain Management", ("pain management", "epidural", "facet", "medial branch", "trigger point injection")),
    ("Physical Therapy", ("physical therapy", "pt evaluation", "therapeutic exercise", "range of motion", "manual therapy")),
    ("Chiropractic", ("chiropractic", "adjustment", "subluxation")),
    ("Primary Care", ("family medicine", "internal medicine", "primary care", "pcp", "follow up visit")),
    ("Surgery / Procedure", ("operative report", "arthroscopy", "procedure note", "surgery", "post-op")),
]

DOCUMENT_TYPE_ORDER = {
    "Emergency Department": 0,
    "Imaging": 1,
    "Orthopedics": 2,
    "Pain Management": 3,
    "Surgery / Procedure": 4,
    "Primary Care": 5,
    "Physical Therapy": 6,
    "Chiropractic": 7,
    "Billing / Lien": 8,
    "Medical Records": 9,
}

PROVIDER_LINE_HINTS = (
    "clinic",
    "center",
    "hospital",
    "orthopedic",
    "orthopaedic",
    "therapy",
    "rehab",
    "medical",
    "radiology",
    "imaging",
    "chiropractic",
    "emergency",
    "surgery",
    "medicine",
    "health",
)

MONTH_DATE_PATTERN = re.compile(
    r"\b(January|February|March|April|May|June|July|August|September|October|November|December)\s+"
    r"(\d{1,2}),\s*(\d{4})\b",
    re.IGNORECASE,
)
NUMERIC_DATE_PATTERN = re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{2,4})\b")
ISO_DATE_PATTERN = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
FIELD_PROVIDER_PATTERN = re.compile(
    r"\b(?:provider|facility|clinic|hospital|practice|treating provider|imaging center)\b\s*[:\-]\s*(.+)",
    re.IGNORECASE,
)
NOISE_LINE_PATTERN = re.compile(
    r"^(?:page\s+\d+|dob|date of birth|mrn|account|phone|fax|patient|insurance|claim|subscriber|member id)\b",
    re.IGNORECASE,
)


def _normalize_whitespace(value: str) -> str:
    return re.sub(r"\s+", " ", (value or "").strip())


def _fallback_name(original_name: str) -> str:
    stem = Path(original_name).stem.replace("_", " ").replace("-", " ")
    return _normalize_whitespace(stem).title() or "Medical Records"


def _parse_year(raw_year: str) -> int | None:
    try:
        year = int(raw_year)
    except ValueError:
        return None
    if year < 100:
        year += 2000 if year < 50 else 1900
    return year


def _safe_date(year: int, month: int, day: int) -> date | None:
    try:
        value = date(year, month, day)
    except ValueError:
        return None
    if value.year < 1990 or value.year > 2100:
        return None
    return value


def detect_document_date(text: str) -> str:
    candidates: list[tuple[int, date]] = []
    for raw_line in text.splitlines():
        line = _normalize_whitespace(raw_line)
        if not line:
            continue
        line_lower = line.lower()
        context_score = 0 if any(hint in line_lower for hint in DATE_CONTEXT_HINTS) else 1

        for match in ISO_DATE_PATTERN.finditer(line):
            parsed = _safe_date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
            if parsed:
                candidates.append((context_score, parsed))

        for match in NUMERIC_DATE_PATTERN.finditer(line):
            year = _parse_year(match.group(3))
            if year is None:
                continue
            parsed = _safe_date(year, int(match.group(1)), int(match.group(2)))
            if parsed:
                candidates.append((context_score, parsed))

        for match in MONTH_DATE_PATTERN.finditer(line):
            try:
                parsed = datetime.strptime(match.group(0), "%B %d, %Y").date()
            except ValueError:
                continue
            if 1990 <= parsed.year <= 2100:
                candidates.append((context_score, parsed))

    if not candidates:
        return ""

    candidates.sort(key=lambda item: (item[0], item[1]))
    return candidates[0][1].isoformat()


def classify_document_type(text: str, original_name: str) -> str:
    haystack = f"{original_name}\n{text}".lower()
    for document_type, keywords in DOCUMENT_TYPE_PATTERNS:
        if any(keyword in haystack for keyword in keywords):
            return document_type
    return "Medical Records"


def detect_provider_hint(text: str, original_name: str) -> str:
    for raw_line in text.splitlines():
        line = _normalize_whitespace(raw_line)
        if not line:
            continue
        match = FIELD_PROVIDER_PATTERN.search(line)
        if match:
            provider = _normalize_whitespace(match.group(1))
            if provider:
                return provider

    for raw_line in text.splitlines()[:24]:
        line = _normalize_whitespace(raw_line)
        if not line or len(line) < 4 or len(line) > 90:
            continue
        if NOISE_LINE_PATTERN.search(line):
            continue
        if detect_document_date(line):
            continue
        lower_line = line.lower()
        if any(hint in lower_line for hint in PROVIDER_LINE_HINTS):
            return line

    return _fallback_name(original_name)


def build_intake_label(saved_pdf: SavedPdf) -> str:
    date_part = saved_pdf.document_date or "Undated"
    type_part = saved_pdf.document_type or "Medical Records"
    provider_part = saved_pdf.provider_hint or _fallback_name(saved_pdf.original_name)
    return f"{date_part} - {type_part} - {provider_part}"


def _sort_key(saved_pdf: SavedPdf) -> tuple[int, str, int, int, str]:
    return (
        0 if saved_pdf.document_date else 1,
        saved_pdf.document_date or "9999-12-31",
        DOCUMENT_TYPE_ORDER.get(saved_pdf.document_type or "Medical Records", 99),
        saved_pdf.original_order,
        saved_pdf.original_name.lower(),
    )


def analyze_and_order_saved_pdfs(
    saved_pdfs: list[SavedPdf],
    *,
    ocr_mode: str = "auto",
) -> tuple[list[SavedPdf], list[str]]:
    annotated: list[SavedPdf] = []
    notes: list[str] = []

    for saved_pdf in saved_pdfs:
        try:
            preview = load_pdf_preview_with_notes(saved_pdf.saved_path, ocr_mode=ocr_mode, max_pages=3)
            preview_text = "\n".join(page.text.strip() for page in preview.pages if page.text.strip())
            document_date = detect_document_date(preview_text)
            document_type = classify_document_type(preview_text, saved_pdf.original_name)
            provider_hint = detect_provider_hint(preview_text, saved_pdf.original_name)
            enriched = replace(
                saved_pdf,
                document_date=document_date,
                document_type=document_type,
                provider_hint=provider_hint,
            )
            enriched = replace(enriched, intake_label=build_intake_label(enriched))
        except Exception as exc:
            provider_hint = _fallback_name(saved_pdf.original_name)
            enriched = replace(
                saved_pdf,
                document_type="Medical Records",
                provider_hint=provider_hint,
            )
            enriched = replace(enriched, intake_label=build_intake_label(enriched))
            notes.append(f"Intake labeling fell back to the file name for {saved_pdf.original_name}: {exc}")
        else:
            notes.append(f"Labeled {saved_pdf.original_name} as {enriched.intake_label}.")
        annotated.append(enriched)

    ordered = sorted(annotated, key=_sort_key)
    if len(ordered) > 1:
        ordered_labels = "; ".join(item.intake_label for item in ordered[:6])
        if len(ordered) > 6:
            ordered_labels += f"; +{len(ordered) - 6} more source PDF(s)"
        notes.append(f"Auto-ordered source PDFs by detected document date where available: {ordered_labels}")
    return ordered, notes


__all__ = [
    "analyze_and_order_saved_pdfs",
    "build_intake_label",
    "classify_document_type",
    "detect_document_date",
    "detect_provider_hint",
]
