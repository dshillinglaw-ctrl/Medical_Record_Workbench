from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class PageText:
    page_number: int
    text: str
    text_source: str = "text"


@dataclass
class PdfLoadResult:
    pages: list[PageText] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


@dataclass
class SourceDocument:
    file_name: str
    file_path: str
    combined_page_start: int
    combined_page_end: int
    page_count: int
    original_order: int = 0
    document_date: str = ""
    provider_hint: str = ""
    document_type: str = ""
    intake_label: str = ""


@dataclass
class ImagingFinding:
    finding_name: str
    classification: str
    evidence_quote: str = ""
    reasoning: str = ""
    defense_interpretation: str = ""
    source_pages: list[int] = field(default_factory=list)
    confidence: float | None = None


@dataclass
class ImagingStudy:
    study_date: str = ""
    modality: str = ""
    body_part: str = ""
    impression: str = ""
    mechanism: str = ""
    source_pages: list[int] = field(default_factory=list)
    findings: list[ImagingFinding] = field(default_factory=list)


@dataclass
class ImagingRunResult:
    case_id: str
    accident_date: str
    provider_kind: str
    model_name: str
    pdf_path: str
    generated_at: str
    candidate_pages: list[int] = field(default_factory=list)
    scanned_windows: list[list[int]] = field(default_factory=list)
    studies: list[ImagingStudy] = field(default_factory=list)
    source_documents: list[SourceDocument] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ChronologyEncounter:
    encounter_date: str = ""
    provider: str = ""
    specialty: str = ""
    encounter_type: str = ""
    body_parts: list[str] = field(default_factory=list)
    symptoms: list[str] = field(default_factory=list)
    diagnoses: list[str] = field(default_factory=list)
    treatments: list[str] = field(default_factory=list)
    medications: list[str] = field(default_factory=list)
    work_status: str = ""
    accident_timing: str = "DATE_UNCLEAR"
    causation_assessment: str = "UNCLEAR"
    significance: str = ""
    evidence_quote: str = ""
    source_pages: list[int] = field(default_factory=list)


@dataclass
class ChronologySummary:
    encounter_count: int = 0
    provider_count: int = 0
    pre_accident_count: int = 0
    post_accident_count: int = 0
    date_unclear_count: int = 0
    first_post_accident_date: str = ""
    last_post_accident_date: str = ""
    body_parts: list[str] = field(default_factory=list)
    escalation_flags: list[str] = field(default_factory=list)
    gap_alerts: list[str] = field(default_factory=list)
    comparison_count: int = 0
    aggravation_candidate_count: int = 0
    new_post_accident_body_part_count: int = 0


@dataclass
class PrePostComparison:
    body_part: str = ""
    comparison_label: str = ""
    pre_accident_summary: str = ""
    post_accident_summary: str = ""
    change_summary: str = ""
    aggravation_argument: str = ""
    defense_counterpoint: str = ""
    pre_accident_pages: list[int] = field(default_factory=list)
    post_accident_pages: list[int] = field(default_factory=list)


@dataclass
class ChronologyRunResult:
    case_id: str
    accident_date: str
    provider_kind: str
    model_name: str
    pdf_path: str
    generated_at: str
    scanned_chunks: list[list[int]] = field(default_factory=list)
    encounters: list[ChronologyEncounter] = field(default_factory=list)
    summary: ChronologySummary = field(default_factory=ChronologySummary)
    comparisons: list[PrePostComparison] = field(default_factory=list)
    source_documents: list[SourceDocument] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

