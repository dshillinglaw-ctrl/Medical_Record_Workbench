from __future__ import annotations

from datetime import date, datetime, timezone
import json
from pathlib import Path
import re

from ..config import AppConfig
from ..models import ImagingFinding, ImagingRunResult, ImagingStudy, PageText, SourceDocument
from ..pdf_text import load_pdf_pages_with_notes
from ..prompts.imaging import IMAGING_SYSTEM_PROMPT, build_imaging_user_prompt
from ..providers.base import AiProvider


IMAGING_SIGNAL_PATTERNS: list[tuple[re.Pattern[str], str, int]] = [
    (re.compile(r"\bMRI\b", re.IGNORECASE), "mri", 3),
    (re.compile(r"\bCT\b", re.IGNORECASE), "ct", 3),
    (re.compile(r"\bX[- ]?RAY\b", re.IGNORECASE), "xray", 3),
    (re.compile(r"\bEMG\b", re.IGNORECASE), "emg", 3),
    (re.compile(r"\bULTRASOUND\b", re.IGNORECASE), "ultrasound", 3),
    (re.compile(r"\bRADIOLOGY\b", re.IGNORECASE), "radiology", 2),
    (re.compile(r"\bIMPRESSION\b", re.IGNORECASE), "impression", 2),
    (re.compile(r"\bFINDINGS\b", re.IGNORECASE), "findings", 1),
    (re.compile(r"\bANNULAR\b|\bHERNIAT\w*\b|\bPROTRUSION\b|\bBULGE\b|\bEDEMA\b|\bEFFUSION\b", re.IGNORECASE), "injury-language", 1),
]


def score_page_for_imaging(text: str) -> tuple[int, list[str]]:
    normalized = " ".join(text.split())
    if len(normalized) < 40:
        return 0, []

    score = 0
    hits: list[str] = []
    for pattern, label, weight in IMAGING_SIGNAL_PATTERNS:
        if pattern.search(normalized):
            score += weight
            hits.append(label)

    hit_set = set(hits)
    if "impression" in hit_set and hit_set.intersection({"mri", "ct", "xray", "emg", "ultrasound", "radiology"}):
        score += 2
        hits.append("impression+modality")

    if re.search(r"\bCERVICAL\b|\bLUMBAR\b|\bTHORACIC\b|\bSHOULDER\b|\bKNEE\b|\bHIP\b|\bHEAD\b", normalized, re.IGNORECASE):
        score += 1
        hits.append("body-part")

    return score, hits


def analyze_candidate_pages(pages: list[PageText]) -> list[tuple[int, int, list[str]]]:
    scored_pages: list[tuple[int, int, list[str]]] = []
    for page in pages:
        score, hits = score_page_for_imaging(page.text)
        if score >= 3:
            scored_pages.append((page.page_number, score, hits))
    return scored_pages


def select_candidate_pages(pages: list[PageText], keywords: list[str]) -> list[int]:
    del keywords
    return [page_number for page_number, _score, _hits in analyze_candidate_pages(pages)]


def build_scan_windows(
    candidate_pages: list[int],
    total_pages: int,
    page_padding: int,
    max_window_size: int,
) -> list[list[int]]:
    if not candidate_pages:
        return []

    padded_ranges: list[tuple[int, int]] = []
    for page_number in candidate_pages:
        start = max(1, page_number - page_padding)
        end = min(total_pages, page_number + page_padding)
        padded_ranges.append((start, end))

    padded_ranges.sort()
    merged: list[tuple[int, int]] = []
    for start, end in padded_ranges:
        if not merged or start > merged[-1][1] + 1:
            merged.append((start, end))
        else:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))

    windows: list[list[int]] = []
    for start, end in merged:
        current = list(range(start, end + 1))
        while current:
            windows.append(current[:max_window_size])
            current = current[max_window_size:]
    return windows


def normalize_page_list(raw_pages: list[int] | tuple[int, ...] | None, fallback_pages: list[int]) -> list[int]:
    source = raw_pages if raw_pages else fallback_pages
    pages = [int(page) for page in source if str(page).isdigit()]
    return sorted(set(pages))


def normalize_finding(raw: dict, fallback_pages: list[int]) -> ImagingFinding:
    source_pages = normalize_page_list(raw.get("source_pages"), fallback_pages)
    confidence = raw.get("confidence")
    if confidence is not None:
        try:
            confidence = float(confidence)
        except (TypeError, ValueError):
            confidence = None

    return ImagingFinding(
        finding_name=str(raw.get("finding_name", "")).strip(),
        classification=str(raw.get("classification", raw.get("category", "INDETERMINATE"))).strip().upper(),
        evidence_quote=str(raw.get("evidence_quote", "")).strip(),
        reasoning=str(raw.get("reasoning", "")).strip(),
        defense_interpretation=str(raw.get("defense_interpretation", "")).strip(),
        source_pages=source_pages,
        confidence=confidence,
    )


def normalize_study(raw: dict, fallback_pages: list[int]) -> ImagingStudy:
    findings = raw.get("findings", raw.get("causality_breakdown", []))
    if isinstance(findings, dict):
        findings = [findings]

    source_pages = normalize_page_list(raw.get("source_pages"), fallback_pages)
    return ImagingStudy(
        study_date=str(raw.get("study_date", raw.get("date", ""))).strip(),
        modality=str(raw.get("modality", "")).strip(),
        body_part=str(raw.get("body_part", "")).strip(),
        impression=str(raw.get("impression", "")).strip(),
        mechanism=str(raw.get("mechanism", "")).strip(),
        source_pages=source_pages,
        findings=[normalize_finding(item, source_pages) for item in findings if isinstance(item, dict)],
    )


def normalize_studies(payload: dict, fallback_pages: list[int]) -> list[ImagingStudy]:
    studies = payload.get("studies", payload.get("scans", []))
    if isinstance(studies, dict):
        studies = [studies]
    if not isinstance(studies, list):
        return []
    return [normalize_study(item, fallback_pages) for item in studies if isinstance(item, dict)]


def normalize_key_part(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", value.lower()).strip()


def choose_preferred_text(current: str, candidate: str) -> str:
    current = current.strip()
    candidate = candidate.strip()
    if len(candidate) > len(current):
        return candidate
    return current


def merge_page_numbers(left: list[int], right: list[int]) -> list[int]:
    return sorted(set(left).union(right))


def finding_key(finding: ImagingFinding) -> str:
    return "|".join(
        [
            normalize_key_part(finding.finding_name),
            normalize_key_part(finding.classification),
            normalize_key_part(finding.evidence_quote)[:120],
        ]
    )


def merge_findings(findings: list[ImagingFinding]) -> list[ImagingFinding]:
    merged: dict[str, ImagingFinding] = {}
    ordered_keys: list[str] = []
    for finding in findings:
        key = finding_key(finding)
        if key not in merged:
            merged[key] = ImagingFinding(
                finding_name=finding.finding_name,
                classification=finding.classification,
                evidence_quote=finding.evidence_quote,
                reasoning=finding.reasoning,
                defense_interpretation=finding.defense_interpretation,
                source_pages=list(finding.source_pages),
                confidence=finding.confidence,
            )
            ordered_keys.append(key)
            continue

        existing = merged[key]
        existing.finding_name = choose_preferred_text(existing.finding_name, finding.finding_name)
        existing.classification = choose_preferred_text(existing.classification, finding.classification)
        existing.evidence_quote = choose_preferred_text(existing.evidence_quote, finding.evidence_quote)
        existing.reasoning = choose_preferred_text(existing.reasoning, finding.reasoning)
        existing.defense_interpretation = choose_preferred_text(
            existing.defense_interpretation, finding.defense_interpretation
        )
        existing.source_pages = merge_page_numbers(existing.source_pages, finding.source_pages)
        if finding.confidence is not None:
            if existing.confidence is None or finding.confidence > existing.confidence:
                existing.confidence = finding.confidence

    return [merged[key] for key in ordered_keys]


def study_key(study: ImagingStudy) -> str:
    key_parts = [
        normalize_key_part(study.study_date),
        normalize_key_part(study.modality),
        normalize_key_part(study.body_part),
        normalize_key_part(study.impression)[:120],
    ]
    if any(key_parts[:3]):
        return "|".join(key_parts)
    pages_key = ",".join(str(page) for page in study.source_pages)
    return f"pages:{pages_key}|{key_parts[-1]}"


def merge_studies(studies: list[ImagingStudy]) -> list[ImagingStudy]:
    merged: dict[str, ImagingStudy] = {}
    ordered_keys: list[str] = []
    for study in studies:
        key = study_key(study)
        if key not in merged:
            merged[key] = ImagingStudy(
                study_date=study.study_date,
                modality=study.modality,
                body_part=study.body_part,
                impression=study.impression,
                mechanism=study.mechanism,
                source_pages=list(study.source_pages),
                findings=list(study.findings),
            )
            ordered_keys.append(key)
            continue

        existing = merged[key]
        existing.study_date = choose_preferred_text(existing.study_date, study.study_date)
        existing.modality = choose_preferred_text(existing.modality, study.modality)
        existing.body_part = choose_preferred_text(existing.body_part, study.body_part)
        existing.impression = choose_preferred_text(existing.impression, study.impression)
        existing.mechanism = choose_preferred_text(existing.mechanism, study.mechanism)
        existing.source_pages = merge_page_numbers(existing.source_pages, study.source_pages)
        existing.findings = merge_findings(existing.findings + study.findings)

    return [merged[key] for key in ordered_keys]


def parse_study_date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError:
        return date.max


def sort_studies(studies: list[ImagingStudy]) -> list[ImagingStudy]:
    return sorted(
        studies,
        key=lambda study: (
            parse_study_date(study.study_date),
            study.source_pages[0] if study.source_pages else 10**9,
            normalize_key_part(study.modality),
            normalize_key_part(study.body_part),
        ),
    )


def write_imaging_outputs(result: ImagingRunResult, output_dir: Path) -> tuple[Path, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    json_path = output_dir / f"{result.case_id}_imaging_report.json"
    markdown_path = output_dir / f"{result.case_id}_imaging_report.md"

    with json_path.open("w", encoding="utf-8") as handle:
        json.dump(result.to_dict(), handle, indent=2)

    with markdown_path.open("w", encoding="utf-8") as handle:
        handle.write(f"# Imaging Report: {result.case_id}\n\n")
        handle.write(f"- Accident Date: {result.accident_date}\n")
        handle.write(f"- Provider: {result.provider_kind}\n")
        handle.write(f"- Model: {result.model_name}\n")
        handle.write(f"- PDF: {result.pdf_path}\n")
        handle.write(f"- Candidate Pages: {', '.join(str(page) for page in result.candidate_pages) or 'None'}\n")
        handle.write(f"- Scan Windows: {', '.join(f'{window[0]}-{window[-1]}' for window in result.scanned_windows) or 'None'}\n")
        handle.write(f"- Source PDFs: {len(result.source_documents)}\n\n")

        if result.source_documents:
            handle.write("## Source PDFs\n\n")
            for source in result.source_documents:
                label = source.intake_label or source.file_name
                details = []
                if source.document_date:
                    details.append(f"date {source.document_date}")
                if source.document_type:
                    details.append(source.document_type)
                if source.provider_hint:
                    details.append(source.provider_hint)
                detail_text = f" | {' | '.join(details)}" if details else ""
                handle.write(
                    f"- {label}{detail_text} | combined pages {source.combined_page_start}-{source.combined_page_end} | {source.page_count} page(s) | saved at {source.file_path}\n"
                )
            handle.write("\n")

        if result.notes:
            handle.write("## Notes\n\n")
            for note in result.notes:
                handle.write(f"- {note}\n")
            handle.write("\n")

        if not result.studies:
            handle.write("## Studies\n\nNo imaging studies were extracted.\n")
            return json_path, markdown_path

        handle.write("## Studies\n\n")
        for index, study in enumerate(result.studies, start=1):
            pages = ", ".join(str(page) for page in study.source_pages) or "Unknown"
            body_part = f" - {study.body_part}" if study.body_part else ""
            handle.write(f"### Study {index}: {study.modality}{body_part}\n\n")
            handle.write(f"- Study Date: {study.study_date or 'Unknown'}\n")
            handle.write(f"- Source Pages: {pages}\n")
            handle.write(f"- Impression: {study.impression or 'None'}\n")
            handle.write(f"- Mechanism: {study.mechanism or 'None'}\n\n")
            if not study.findings:
                handle.write("No structured findings extracted.\n\n")
                continue
            for finding in study.findings:
                finding_pages = ", ".join(str(page) for page in finding.source_pages) or pages
                confidence = (
                    f"{finding.confidence:.2f}" if finding.confidence is not None else "Unknown"
                )
                handle.write(f"- {finding.finding_name or 'Unnamed finding'}\n")
                handle.write(f"  Classification: {finding.classification}\n")
                handle.write(f"  Pages: {finding_pages}\n")
                handle.write(f"  Confidence: {confidence}\n")
                handle.write(f"  Quote: {finding.evidence_quote or 'None'}\n")
                handle.write(f"  Why This Supports The Label: {finding.reasoning or 'None'}\n")
                handle.write(f"  Defense Reading: {finding.defense_interpretation or 'None'}\n\n")

    return json_path, markdown_path


def run_imaging_pipeline(
    config: AppConfig,
    provider: AiProvider,
    pages: list[PageText] | None = None,
    *,
    source_documents: list[SourceDocument] | None = None,
    pre_notes: list[str] | None = None,
) -> ImagingRunResult:
    notes = list(pre_notes or [])
    if pages is None:
        load_result = load_pdf_pages_with_notes(config.pdf_path, ocr_mode=config.inputs.ocr_mode)
        loaded_pages = load_result.pages
        notes.extend(load_result.notes)
    else:
        loaded_pages = pages
    notes.append(f"Loaded {len(loaded_pages)} page(s) from {config.pdf_path}.")

    candidate_details = analyze_candidate_pages(loaded_pages)
    candidate_pages = [page_number for page_number, _score, _hits in candidate_details]
    if candidate_details:
        notes.append(f"Identified {len(candidate_pages)} imaging candidate page(s).")
        for page_number, score, hits in candidate_details[:8]:
            notes.append(f"Page {page_number}: signal score {score} ({', '.join(hits)})")
    elif len(loaded_pages) <= 20:
        candidate_pages = [page.page_number for page in loaded_pages if page.text.strip()]
        notes.append(
            "No pages met the imaging threshold. Falling back to scanning all non-empty pages because the PDF has 20 or fewer pages."
        )
    else:
        notes.append("No candidate imaging pages were found from the signal scan.")

    windows = build_scan_windows(
        candidate_pages=candidate_pages,
        total_pages=len(loaded_pages),
        page_padding=config.imaging.page_padding,
        max_window_size=config.imaging.chunk_size,
    )
    if windows:
        notes.append(
            f"Prepared {len(windows)} scan window(s): {', '.join(f'{window[0]}-{window[-1]}' for window in windows)}"
        )

    studies: list[ImagingStudy] = []
    page_map = {page.page_number: page for page in loaded_pages}
    for window in windows:
        prompt_pages = [page_map[number] for number in window if number in page_map]
        try:
            payload = provider.chat_json(
                IMAGING_SYSTEM_PROMPT,
                build_imaging_user_prompt(config, prompt_pages),
            )
        except Exception as exc:
            notes.append(f"Window {window[0]}-{window[-1]} failed: {exc}")
            continue

        window_studies = normalize_studies(payload, fallback_pages=window)
        studies.extend(window_studies)
        notes.append(f"Window {window[0]}-{window[-1]} returned {len(window_studies)} study candidate(s).")

    unique_studies = sort_studies(merge_studies(studies))
    if studies:
        notes.append(f"Merged {len(studies)} raw study candidate(s) into {len(unique_studies)} unique study record(s).")
    if not unique_studies:
        notes.append("No imaging studies were extracted from the scanned windows.")

    result = ImagingRunResult(
        case_id=config.case.case_id,
        accident_date=config.case.accident_date,
        provider_kind=provider.settings.kind,
        model_name=provider.settings.model,
        pdf_path=str(config.pdf_path),
        generated_at=datetime.now(timezone.utc).isoformat(),
        candidate_pages=candidate_pages,
        scanned_windows=windows,
        studies=unique_studies,
        source_documents=list(source_documents or []),
        notes=notes,
    )

    json_path, markdown_path = write_imaging_outputs(result, config.output_dir)
    result.notes.extend(
        [
            f"JSON report written to {json_path}",
            f"Markdown report written to {markdown_path}",
        ]
    )
    return result




