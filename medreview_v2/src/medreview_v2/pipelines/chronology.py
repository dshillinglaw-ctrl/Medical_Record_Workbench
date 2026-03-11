from __future__ import annotations

import csv
from datetime import date, datetime, timezone
import json
from pathlib import Path
import re

from ..config import AppConfig
from ..models import ChronologyEncounter, ChronologyRunResult, ChronologySummary, PageText, PrePostComparison, SourceDocument
from ..pdf_text import load_pdf_pages_with_notes
from ..prompts.chronology import CHRONOLOGY_SYSTEM_PROMPT, build_chronology_recovery_user_prompt, build_chronology_user_prompt
from ..providers.base import AiProvider
from ..word_doc import write_simple_docx_from_markdown


VALID_TIMING = {"PRE_ACCIDENT", "POST_ACCIDENT", "SAME_DAY", "DATE_UNCLEAR"}
VALID_CAUSATION = {"LIKELY_RELATED", "LIKELY_PREEXISTING", "AGGRAVATION_POSSIBLE", "UNCLEAR"}
ESCALATION_PATTERNS = [
    (re.compile(r"\binjection\b|\bepidural\b|\bnerve block\b|\bablat", re.IGNORECASE), "Injection or interventional pain treatment documented."),
    (re.compile(r"\bsurgery\b|\boperative\b|\barthroscop\b|\bfusion\b|\bdiscectomy\b|\blaminectomy\b", re.IGNORECASE), "Surgical treatment or surgical planning documented."),
    (re.compile(r"\bphysical therap|\bpt\b|\bchiropractic\b|\btherapy\b", re.IGNORECASE), "Conservative therapy documented."),
]
COMPARISON_ESCALATION_PATTERNS = [
    (re.compile(r"\bmri\b|\bct\b|\bx-?ray\b|\bultrasound\b|\bemg\b", re.IGNORECASE), "new imaging"),
    (re.compile(r"\binjection\b|\bepidural\b|\bnerve block\b|\bablat", re.IGNORECASE), "injections or interventional treatment"),
    (re.compile(r"\bsurgery\b|\boperative\b|\barthroscop\b|\bfusion\b|\bdiscectomy\b|\blaminectomy\b", re.IGNORECASE), "surgical planning or surgery"),
    (re.compile(r"\bphysical therap|\bpt\b|\bchiropractic\b|\btherapy\b", re.IGNORECASE), "conservative therapy"),
]
BODY_PART_ALIASES = {
    "neck": "cervical spine",
    "c spine": "cervical spine",
    "cspine": "cervical spine",
    "cervical": "cervical spine",
    "t spine": "thoracic spine",
    "tspine": "thoracic spine",
    "thoracic": "thoracic spine",
    "thoracic back": "thoracic spine",
    "mid thoracic": "thoracic spine",
    "mid thoracic spine": "thoracic spine",
    "upper thoracic": "thoracic spine",
    "upper thoracic spine": "thoracic spine",
    "mid back": "thoracic spine",
    "upper back": "thoracic spine",
    "low back": "lumbar spine",
    "lower back": "lumbar spine",
    "lumbar": "lumbar spine",
}
DATE_SIGNAL_PATTERN = re.compile(r"\b(?:0?[1-9]|1[0-2])[/-](?:0?[1-9]|[12][0-9]|3[01])[/-](?:19|20)?\d{2}\b")
CLINICAL_STRUCTURE_PATTERN = re.compile(
    r"\b(chief complaint|history of present illness|hpi|physical exam|assessment|plan|ros|encounter sign-off|impression|clinical history|service dept|provider)\b",
    re.IGNORECASE,
)
CLINICAL_CONTENT_PATTERN = re.compile(
    r"\b(pain|sprain|strain|contusion|fracture|tender|spasm|therapy|mri|ct|x-?ray|referral|ordered|prescribed|medication|thoracic|cervical|lumbar|neck|back|shoulder|knee|hip|arm|leg|head)\b",
    re.IGNORECASE,
)
CLINICAL_VISIT_PATTERN = re.compile(
    r"\b(office visit|follow[- ]?up|consult|consultation|evaluation|progress note|therapy note|daily note|procedure note|discharge summary|emergency department|er visit|referral|medication management|physical therapy|chiropractic)\b",
    re.IGNORECASE,
)
CLINICAL_ORDER_PATTERN = re.compile(
    r"\b(order(?:ed)?|referral|recommend(?:ed)?|plan|prescribed|refill|return to clinic|follow up|injection|procedure|surgery|mri|ct|x-?ray|ultrasound)\b",
    re.IGNORECASE,
)
ADMIN_PAGE_PATTERN = re.compile(
    r"\b(invoice|billing|charges|payment|account number|claim number|claim #|policy number|subscriber|member id|remit|remittance|balance due|statement date|amount due|insurance|fax cover|coversheet|authorization|hipaa|acknowledg(?:e|ment)|release of information|roi|schedule|appointment reminder|demographics|financial responsibility|cms-1500|explanation of benefits|eob)\b",
    re.IGNORECASE,
)
ENCOUNTER_START_PATTERN = re.compile(
    r"\b(app date/time|appointment date|date of service|visit date|encounter date|service date|chief complaint|history of present illness|hpi|subjective|reason for visit|progress note|office visit|follow[- ]?up|initial evaluation|consultation|discharge summary|emergency department)\b",
    re.IGNORECASE,
)
ENCOUNTER_END_PATTERN = re.compile(
    r"\b(encounter sign-off|signed by|electronically signed|discharge instructions|follow up as needed|return to clinic|plan of care completed)\b",
    re.IGNORECASE,
)


def normalize_key_part(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", value.lower()).strip()


def canonical_body_part(value: str) -> str:
    normalized = normalize_key_part(value)
    return BODY_PART_ALIASES.get(normalized, normalized)


def pretty_body_part(value: str) -> str:
    normalized = normalize_key_part(value)
    return " ".join(part.capitalize() for part in normalized.split()) or "Body Part"


def format_display_date(value: str) -> str:
    try:
        return date.fromisoformat(value).strftime("%m-%d-%Y")
    except ValueError:
        return value


def normalize_provider_group(value: str) -> str:
    cleaned = re.split(r"\s(?:/|-)\s|\(", value, maxsplit=1)[0]
    return normalize_key_part(cleaned)


def merge_descriptor_text(current: str, candidate: str) -> str:
    items: list[str] = []
    seen: set[str] = set()
    for raw_value in (current, candidate):
        for item in re.split(r"\s*/\s*|\s*;\s*", raw_value.strip()):
            text = item.strip()
            normalized = normalize_key_part(text)
            if not normalized or normalized in seen:
                continue
            seen.add(normalized)
            items.append(text)
    return " / ".join(items)


def choose_preferred_text(current: str, candidate: str) -> str:
    current = current.strip()
    candidate = candidate.strip()
    if len(candidate) > len(current):
        return candidate
    return current


def normalize_string_list(value) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        parts = re.split(r"\s*[;,]\s*", value)
        return [item.strip() for item in parts if item.strip()]
    if isinstance(value, list):
        result: list[str] = []
        for item in value:
            text = str(item).strip()
            if text:
                result.append(text)
        return result
    return [str(value).strip()] if str(value).strip() else []


def merge_string_lists(left: list[str], right: list[str]) -> list[str]:
    merged: list[str] = []
    seen: set[str] = set()
    for item in left + right:
        normalized = normalize_key_part(item)
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        merged.append(item)
    return merged


def normalize_page_list(raw_pages, fallback_pages: list[int]) -> list[int]:
    source = raw_pages if raw_pages else fallback_pages
    result: list[int] = []
    for page in source:
        try:
            result.append(int(page))
        except (TypeError, ValueError):
            continue
    return sorted(set(result))


def infer_accident_timing(encounter_date: str, accident_date: str) -> str:
    try:
        encounter = date.fromisoformat(encounter_date)
        accident = date.fromisoformat(accident_date)
    except ValueError:
        return "DATE_UNCLEAR"
    if encounter < accident:
        return "PRE_ACCIDENT"
    if encounter == accident:
        return "SAME_DAY"
    return "POST_ACCIDENT"


def normalize_encounter(raw: dict, fallback_pages: list[int], accident_date: str) -> ChronologyEncounter:
    encounter_date = str(raw.get("encounter_date", raw.get("date", ""))).strip()
    accident_timing = str(raw.get("accident_timing", raw.get("timing", "DATE_UNCLEAR"))).strip().upper() or "DATE_UNCLEAR"
    if accident_timing not in VALID_TIMING:
        accident_timing = infer_accident_timing(encounter_date, accident_date)

    causation = str(raw.get("causation_assessment", raw.get("causation", "UNCLEAR"))).strip().upper() or "UNCLEAR"
    if causation not in VALID_CAUSATION:
        causation = "UNCLEAR"

    return ChronologyEncounter(
        encounter_date=encounter_date,
        provider=str(raw.get("provider", "")).strip(),
        specialty=str(raw.get("specialty", "")).strip(),
        encounter_type=str(raw.get("encounter_type", raw.get("visit_type", ""))).strip(),
        body_parts=normalize_string_list(raw.get("body_parts")),
        symptoms=normalize_string_list(raw.get("symptoms", raw.get("complaints"))),
        diagnoses=normalize_string_list(raw.get("diagnoses", raw.get("diagnosis"))),
        treatments=normalize_string_list(raw.get("treatments", raw.get("treatment"))),
        medications=normalize_string_list(raw.get("medications")),
        work_status=str(raw.get("work_status", "")).strip(),
        accident_timing=accident_timing,
        causation_assessment=causation,
        significance=str(raw.get("significance", raw.get("analysis", ""))).strip(),
        evidence_quote=str(raw.get("evidence_quote", raw.get("quote", ""))).strip(),
        source_pages=normalize_page_list(raw.get("source_pages"), fallback_pages),
    )


def normalize_encounters(payload: dict, fallback_pages: list[int], accident_date: str) -> list[ChronologyEncounter]:
    raw_encounters = payload.get("encounters", payload.get("timeline", []))
    if isinstance(raw_encounters, dict):
        raw_encounters = [raw_encounters]
    if not isinstance(raw_encounters, list):
        return []
    return [normalize_encounter(item, fallback_pages, accident_date) for item in raw_encounters if isinstance(item, dict)]


def encounter_key(encounter: ChronologyEncounter) -> str:
    date_key = normalize_key_part(encounter.encounter_date)
    provider_group = normalize_provider_group(encounter.provider)
    if date_key and provider_group:
        return f"{date_key}|{provider_group}"
    return "|".join(
        [
            date_key,
            normalize_key_part(encounter.provider),
            normalize_key_part(encounter.encounter_type),
            normalize_key_part(encounter.evidence_quote)[:120],
        ]
    )


def merge_page_numbers(left: list[int], right: list[int]) -> list[int]:
    return sorted(set(left).union(right))


def merge_encounters(encounters: list[ChronologyEncounter]) -> list[ChronologyEncounter]:
    merged: dict[str, ChronologyEncounter] = {}
    ordered_keys: list[str] = []
    for encounter in encounters:
        key = encounter_key(encounter)
        if key not in merged:
            merged[key] = ChronologyEncounter(
                encounter_date=encounter.encounter_date,
                provider=encounter.provider,
                specialty=encounter.specialty,
                encounter_type=encounter.encounter_type,
                body_parts=list(encounter.body_parts),
                symptoms=list(encounter.symptoms),
                diagnoses=list(encounter.diagnoses),
                treatments=list(encounter.treatments),
                medications=list(encounter.medications),
                work_status=encounter.work_status,
                accident_timing=encounter.accident_timing,
                causation_assessment=encounter.causation_assessment,
                significance=encounter.significance,
                evidence_quote=encounter.evidence_quote,
                source_pages=list(encounter.source_pages),
            )
            ordered_keys.append(key)
            continue

        existing = merged[key]
        existing.provider = choose_preferred_text(existing.provider, encounter.provider)
        existing.specialty = merge_descriptor_text(existing.specialty, encounter.specialty)
        existing.encounter_type = merge_descriptor_text(existing.encounter_type, encounter.encounter_type)
        existing.body_parts = merge_string_lists(existing.body_parts, encounter.body_parts)
        existing.symptoms = merge_string_lists(existing.symptoms, encounter.symptoms)
        existing.diagnoses = merge_string_lists(existing.diagnoses, encounter.diagnoses)
        existing.treatments = merge_string_lists(existing.treatments, encounter.treatments)
        existing.medications = merge_string_lists(existing.medications, encounter.medications)
        existing.work_status = choose_preferred_text(existing.work_status, encounter.work_status)
        if existing.accident_timing == "DATE_UNCLEAR" and encounter.accident_timing != "DATE_UNCLEAR":
            existing.accident_timing = encounter.accident_timing
        if existing.causation_assessment == "UNCLEAR" and encounter.causation_assessment != "UNCLEAR":
            existing.causation_assessment = encounter.causation_assessment
        existing.significance = choose_preferred_text(existing.significance, encounter.significance)
        existing.evidence_quote = choose_preferred_text(existing.evidence_quote, encounter.evidence_quote)
        existing.source_pages = merge_page_numbers(existing.source_pages, encounter.source_pages)

    return [merged[key] for key in ordered_keys]


def parse_encounter_date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError:
        return date.max


def sort_encounters(encounters: list[ChronologyEncounter]) -> list[ChronologyEncounter]:
    return sorted(
        encounters,
        key=lambda encounter: (
            parse_encounter_date(encounter.encounter_date),
            encounter.source_pages[0] if encounter.source_pages else 10**9,
            normalize_key_part(encounter.provider),
            normalize_key_part(encounter.encounter_type),
        ),
    )


def score_page_for_chronology(text: str) -> tuple[int, list[str]]:
    normalized = " ".join(text.split())
    if len(normalized) < 40:
        return 0, []

    score = 0
    hits: list[str] = []
    hit_set: set[str] = set()

    def add_hit(label: str) -> None:
        if label not in hit_set:
            hit_set.add(label)
            hits.append(label)

    if DATE_SIGNAL_PATTERN.search(normalized):
        score += 1
        add_hit("date")
    if CLINICAL_STRUCTURE_PATTERN.search(normalized):
        score += 2
        add_hit("clinical-structure")
    if CLINICAL_CONTENT_PATTERN.search(normalized):
        score += 2
        add_hit("clinical-content")
    if CLINICAL_VISIT_PATTERN.search(normalized):
        score += 2
        add_hit("visit-language")
    if CLINICAL_ORDER_PATTERN.search(normalized):
        score += 1
        add_hit("plan-language")
    if ENCOUNTER_START_PATTERN.search(normalized):
        score += 1
        add_hit("encounter-start")

    admin_hits = len(ADMIN_PAGE_PATTERN.findall(normalized))
    if admin_hits:
        score -= min(4, admin_hits + 1)
        add_hit("admin-language")

    if {"date", "clinical-content"}.issubset(hit_set):
        score += 1
        add_hit("dated-clinical")
    if {"clinical-structure", "visit-language"}.issubset(hit_set):
        score += 1
        add_hit("structured-visit")

    return max(score, 0), hits


def analyze_chronology_pages(pages: list[PageText]) -> list[tuple[int, int, list[str]]]:
    scored_pages: list[tuple[int, int, list[str]]] = []
    for page in pages:
        score, hits = score_page_for_chronology(page.text)
        scored_pages.append((page.page_number, score, hits))
    return scored_pages


def _has_text_page(page_number: int, page_map: dict[int, PageText]) -> bool:
    return page_number in page_map and bool(page_map[page_number].text.strip())


def select_chronology_candidate_pages(
    pages: list[PageText],
) -> tuple[list[int], list[tuple[int, int, list[str]]], list[int]]:
    populated_pages = [page for page in pages if page.text.strip()]
    page_map = {page.page_number: page for page in populated_pages}
    analysis = analyze_chronology_pages(populated_pages)
    if not analysis:
        return [], [], []

    retained: set[int] = set()
    strong_pages: list[int] = []
    for page_number, score, hits in analysis:
        hit_set = set(hits)
        if score >= 2:
            retained.add(page_number)
        if score >= 4 or "dated-clinical" in hit_set or {"clinical-structure", "clinical-content"}.issubset(hit_set):
            strong_pages.append(page_number)

    if not retained:
        retained = {page_number for page_number, _score, _hits in analysis}
        return sorted(retained), analysis, []

    analyzed_numbers = [page_number for page_number, _score, _hits in analysis]
    for left, right in zip(analyzed_numbers, analyzed_numbers[1:]):
        if left in retained and right in retained and 1 < right - left <= 2:
            for page_number in range(left + 1, right):
                if _has_text_page(page_number, page_map):
                    retained.add(page_number)

    analysis_map = {page_number: (score, hits) for page_number, score, hits in analysis}
    for page_number in strong_pages:
        for neighbor in (page_number - 1, page_number + 1):
            if not _has_text_page(neighbor, page_map):
                continue
            neighbor_score, neighbor_hits = analysis_map.get(neighbor, (0, []))
            if neighbor_score >= 1 or "admin-language" not in neighbor_hits:
                retained.add(neighbor)

    skipped = [page_number for page_number in analyzed_numbers if page_number not in retained]
    return sorted(retained), analysis, skipped


def _extract_primary_date_signal(text: str) -> str:
    match = DATE_SIGNAL_PATTERN.search(text)
    if not match:
        return ""
    return re.sub(r"\s+", "", match.group(0).lower())


def _extract_header_signature(text: str) -> str:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return ""
    top_lines: list[str] = []
    for line in lines[:4]:
        if DATE_SIGNAL_PATTERN.search(line):
            continue
        top_lines.append(line)
    if not top_lines:
        top_lines = lines[:2]
    return normalize_key_part(" ".join(top_lines)[:160])


def encounter_start_score(text: str) -> int:
    window = text[:800]
    score = 0
    if ENCOUNTER_START_PATTERN.search(window):
        score += 2
    if CLINICAL_STRUCTURE_PATTERN.search(window):
        score += 1
    if DATE_SIGNAL_PATTERN.search(window):
        score += 1
    if CLINICAL_VISIT_PATTERN.search(window):
        score += 1
    return score


def has_encounter_end_signal(text: str) -> bool:
    return bool(ENCOUNTER_END_PATTERN.search(text))


def build_encounter_clusters(candidate_pages: list[PageText]) -> list[list[int]]:
    ordered_pages = [page for page in candidate_pages if page.text.strip()]
    if not ordered_pages:
        return []

    clusters: list[list[int]] = []
    current_cluster = [ordered_pages[0].page_number]
    cluster_date = _extract_primary_date_signal(ordered_pages[0].text)
    cluster_header = _extract_header_signature(ordered_pages[0].text)
    previous_page = ordered_pages[0]
    previous_had_end_signal = has_encounter_end_signal(previous_page.text)

    for page in ordered_pages[1:]:
        current_date = _extract_primary_date_signal(page.text)
        current_header = _extract_header_signature(page.text)
        start_score = encounter_start_score(page.text)
        different_date = bool(current_date and cluster_date and current_date != cluster_date)
        different_header = bool(current_header and cluster_header and current_header != cluster_header)

        start_new_cluster = False
        if page.page_number > previous_page.page_number + 1:
            start_new_cluster = True
        elif start_score >= 4 and different_date:
            start_new_cluster = True
        elif start_score >= 5 and different_header and previous_had_end_signal:
            start_new_cluster = True
        elif start_score >= 5 and different_header and len(current_cluster) >= 2:
            start_new_cluster = True

        if start_new_cluster:
            clusters.append(current_cluster)
            current_cluster = [page.page_number]
            cluster_date = current_date
            cluster_header = current_header
        else:
            current_cluster.append(page.page_number)
            if current_date and not cluster_date:
                cluster_date = current_date
            if current_header and not cluster_header:
                cluster_header = current_header

        previous_page = page
        previous_had_end_signal = has_encounter_end_signal(page.text)

    clusters.append(current_cluster)
    return clusters


def build_chronology_chunks_from_clusters(
    clusters: list[list[int]],
    chunk_size: int,
    overlap: int,
) -> list[list[int]]:
    if not clusters:
        return []

    chunks: list[list[int]] = []
    current_chunk: list[int] = []
    for cluster in clusters:
        if len(cluster) >= chunk_size:
            if current_chunk:
                chunks.append(current_chunk)
                current_chunk = []
            chunks.extend(build_page_chunks(cluster, chunk_size=chunk_size, overlap=overlap))
            continue

        if current_chunk and len(current_chunk) + len(cluster) > chunk_size:
            chunks.append(current_chunk)
            current_chunk = list(cluster)
            continue

        current_chunk.extend(cluster)

    if current_chunk:
        chunks.append(current_chunk)
    return chunks


def build_page_chunks(page_numbers: list[int], chunk_size: int, overlap: int) -> list[list[int]]:
    if not page_numbers:
        return []
    step = max(1, chunk_size - overlap)
    chunks: list[list[int]] = []
    for start in range(0, len(page_numbers), step):
        chunk = page_numbers[start : start + chunk_size]
        if chunk:
            chunks.append(chunk)
        if start + chunk_size >= len(page_numbers):
            break
    return chunks


def chunk_has_recovery_signal(pages: list[PageText]) -> bool:
    text = " ".join(page.text for page in pages if page.text.strip())
    if len(text.strip()) < 200:
        return False
    has_structure = bool(CLINICAL_STRUCTURE_PATTERN.search(text))
    has_content = bool(CLINICAL_CONTENT_PATTERN.search(text))
    has_anchor = bool(DATE_SIGNAL_PATTERN.search(text) or "encounter sign-off" in text.lower() or "clinical history" in text.lower())
    return has_structure and has_content and has_anchor


def build_recovery_page_chunks(page_numbers: list[int]) -> list[list[int]]:
    if not page_numbers:
        return []
    if len(page_numbers) <= 3:
        return [page_numbers]
    recovery_chunk_size = min(4, max(3, (len(page_numbers) + 1) // 2))
    recovery_overlap = max(1, recovery_chunk_size - 2)
    return build_page_chunks(page_numbers, chunk_size=recovery_chunk_size, overlap=recovery_overlap)


def extract_chunk_encounters(
    provider: AiProvider,
    config: AppConfig,
    prompt_pages: list[PageText],
    fallback_pages: list[int],
    *,
    recovery: bool = False,
) -> list[ChronologyEncounter]:
    prompt_builder = build_chronology_recovery_user_prompt if recovery else build_chronology_user_prompt
    payload = provider.chat_json(
        CHRONOLOGY_SYSTEM_PROMPT,
        prompt_builder(config, prompt_pages),
    )
    return normalize_encounters(payload, fallback_pages=fallback_pages, accident_date=config.case.accident_date)


def _collect_terms(encounters: list[ChronologyEncounter], attribute_name: str, limit: int = 4) -> list[str]:
    values: list[str] = []
    seen: set[str] = set()
    for encounter in encounters:
        raw_value = getattr(encounter, attribute_name)
        items = raw_value if isinstance(raw_value, list) else [raw_value]
        for item in items:
            normalized = normalize_key_part(str(item))
            if not normalized or normalized in seen:
                continue
            seen.add(normalized)
            values.append(str(item).strip())
            if len(values) >= limit:
                return values
    return values


def _describe_encounter_set(encounters: list[ChronologyEncounter], empty_message: str) -> str:
    if not encounters:
        return empty_message

    sorted_items = sort_encounters(encounters)
    valid_dates = [item.encounter_date for item in sorted_items if item.encounter_date]
    providers = _collect_terms(sorted_items, "provider", limit=3)
    symptoms = _collect_terms(sorted_items, "symptoms", limit=4)
    diagnoses = _collect_terms(sorted_items, "diagnoses", limit=4)
    treatments = _collect_terms(sorted_items, "treatments", limit=4)

    fragments: list[str] = []
    if valid_dates:
        if len(valid_dates) == 1:
            fragments.append(f"Date: {format_display_date(valid_dates[0])}")
        else:
            fragments.append(f"Dates: {format_display_date(valid_dates[0])} to {format_display_date(valid_dates[-1])}")
    if providers:
        fragments.append(f"Providers: {', '.join(providers)}")
    if symptoms:
        fragments.append(f"Symptoms: {', '.join(symptoms)}")
    if diagnoses:
        fragments.append(f"Diagnoses: {', '.join(diagnoses)}")
    if treatments:
        fragments.append(f"Treatments: {', '.join(treatments)}")
    return ". ".join(fragments) + "."


def _difference_terms(post_terms: list[str], pre_terms: list[str]) -> list[str]:
    pre_keys = {normalize_key_part(item) for item in pre_terms}
    return [item for item in post_terms if normalize_key_part(item) not in pre_keys]


def _collect_escalations(pre_encounters: list[ChronologyEncounter], post_encounters: list[ChronologyEncounter]) -> list[str]:
    pre_text = " ".join(
        " ".join([encounter.encounter_type, *encounter.treatments, *encounter.diagnoses, encounter.significance])
        for encounter in pre_encounters
    )
    post_text = " ".join(
        " ".join([encounter.encounter_type, *encounter.treatments, *encounter.diagnoses, encounter.significance])
        for encounter in post_encounters
    )

    escalation_hits: list[str] = []
    for pattern, label in COMPARISON_ESCALATION_PATTERNS:
        if pattern.search(post_text) and not pattern.search(pre_text) and label not in escalation_hits:
            escalation_hits.append(label)
    return escalation_hits


def _build_change_summary(
    body_part: str,
    pre_encounters: list[ChronologyEncounter],
    post_encounters: list[ChronologyEncounter],
) -> tuple[str, list[str], list[str], list[str], list[str]]:
    pre_symptoms = _collect_terms(pre_encounters, "symptoms", limit=8)
    post_symptoms = _collect_terms(post_encounters, "symptoms", limit=8)
    pre_diagnoses = _collect_terms(pre_encounters, "diagnoses", limit=8)
    post_diagnoses = _collect_terms(post_encounters, "diagnoses", limit=8)
    pre_treatments = _collect_terms(pre_encounters, "treatments", limit=8)
    post_treatments = _collect_terms(post_encounters, "treatments", limit=8)

    new_symptoms = _difference_terms(post_symptoms, pre_symptoms)
    new_diagnoses = _difference_terms(post_diagnoses, pre_diagnoses)
    new_treatments = _difference_terms(post_treatments, pre_treatments)
    escalation_hits = _collect_escalations(pre_encounters, post_encounters)

    fragments: list[str] = []
    if pre_encounters and post_encounters:
        if new_symptoms:
            fragments.append(f"Post-accident records add symptoms such as {', '.join(new_symptoms[:3])}.")
        if new_diagnoses:
            fragments.append(f"Post-accident records add diagnoses or impressions such as {', '.join(new_diagnoses[:3])}.")
        if new_treatments:
            fragments.append(f"Post-accident care adds treatment steps such as {', '.join(new_treatments[:3])}.")
        if escalation_hits:
            fragments.append(f"Treatment appears to escalate after the accident through {', '.join(escalation_hits)}.")
        if not fragments:
            fragments.append(f"The same {body_part.lower()} appears before and after the accident without a clear change captured in the extracted encounters.")
    elif post_encounters:
        fragments.append(f"No pre-accident treatment for {body_part.lower()} was extracted, so the post-accident record reads as a newly documented complaint in this dataset.")
    else:
        fragments.append(f"This body part appears only in the pre-accident records extracted so far.")

    return " ".join(fragments), new_symptoms, new_diagnoses, new_treatments, escalation_hits


def _comparison_label(
    pre_encounters: list[ChronologyEncounter],
    post_encounters: list[ChronologyEncounter],
    new_symptoms: list[str],
    new_diagnoses: list[str],
    new_treatments: list[str],
    escalation_hits: list[str],
) -> str:
    if pre_encounters and post_encounters:
        post_causation = {item.causation_assessment for item in post_encounters}
        if "AGGRAVATION_POSSIBLE" in post_causation or new_symptoms or new_diagnoses or new_treatments or escalation_hits:
            return "POSSIBLE_AGGRAVATION"
        if "LIKELY_PREEXISTING" in post_causation:
            return "PREEXISTING_PATTERN_CONTINUES"
        return "PRE_AND_POST_COMPLAINTS"
    if post_encounters:
        return "POST_ACCIDENT_ONLY"
    return "PRE_ACCIDENT_BASELINE_ONLY"


def _build_aggravation_argument(
    body_part: str,
    label: str,
    pre_summary: str,
    post_summary: str,
    change_summary: str,
) -> str:
    if label == "POSSIBLE_AGGRAVATION":
        return (
            f"Pre-accident records already document {body_part.lower()}, but the post-accident record shows a potentially worse or more active presentation. "
            f"Baseline: {pre_summary} Post-accident: {post_summary} Change noted: {change_summary}"
        )
    if label == "POST_ACCIDENT_ONLY":
        return (
            f"No pre-accident {body_part.lower()} treatment was extracted in this record set, so the documented post-accident course reads like a newly documented complaint. "
            f"Post-accident: {post_summary}"
        )
    if label == "PREEXISTING_PATTERN_CONTINUES":
        return (
            f"The records show the same {body_part.lower()} before and after the accident, but the current extraction does not show a strong objective change on its own. "
            f"Baseline: {pre_summary} Post-accident: {post_summary}"
        )
    return (
        f"The records show {body_part.lower()} on both sides of the accident date, which gives you a baseline for comparison even if the extracted change is limited. "
        f"Baseline: {pre_summary} Post-accident: {post_summary}"
    )


def _build_defense_counterpoint(body_part: str, label: str, pre_encounters: list[ChronologyEncounter]) -> str:
    if label == "POST_ACCIDENT_ONLY":
        return (
            f"Defense may argue that the absence of pre-accident {body_part.lower()} treatment in this dataset does not prove the body part was symptom-free before the crash."
        )
    if pre_encounters:
        return (
            f"Defense will argue the {body_part.lower()} was already symptomatic or under treatment before the accident, and that the post-accident records reflect continuation of a preexisting condition rather than accident-related worsening."
        )
    return (
        f"Defense may argue the extracted record is too limited to draw a firm before-and-after conclusion for {body_part.lower()}."
    )


def build_pre_post_comparisons(encounters: list[ChronologyEncounter]) -> list[PrePostComparison]:
    groups: dict[str, dict[str, object]] = {}
    for encounter in encounters:
        for original_body_part in encounter.body_parts or []:
            key = canonical_body_part(original_body_part)
            if not key:
                continue
            group = groups.setdefault(
                key,
                {
                    "display": pretty_body_part(key),
                    "pre": [],
                    "post": [],
                },
            )
            if encounter.accident_timing == "PRE_ACCIDENT":
                pre_items = group["pre"]
                assert isinstance(pre_items, list)
                pre_items.append(encounter)
            elif encounter.accident_timing in {"POST_ACCIDENT", "SAME_DAY"}:
                post_items = group["post"]
                assert isinstance(post_items, list)
                post_items.append(encounter)

    comparisons: list[PrePostComparison] = []
    for key, payload in sorted(groups.items(), key=lambda item: item[0]):
        body_part = str(payload["display"])
        pre_encounters = sort_encounters(list(payload["pre"]))
        post_encounters = sort_encounters(list(payload["post"]))
        if not pre_encounters and not post_encounters:
            continue

        pre_summary = _describe_encounter_set(pre_encounters, f"No pre-accident {body_part.lower()} encounters were extracted.")
        post_summary = _describe_encounter_set(post_encounters, f"No post-accident {body_part.lower()} encounters were extracted.")
        change_summary, new_symptoms, new_diagnoses, new_treatments, escalation_hits = _build_change_summary(
            body_part,
            pre_encounters,
            post_encounters,
        )
        label = _comparison_label(pre_encounters, post_encounters, new_symptoms, new_diagnoses, new_treatments, escalation_hits)
        comparisons.append(
            PrePostComparison(
                body_part=body_part,
                comparison_label=label,
                pre_accident_summary=pre_summary,
                post_accident_summary=post_summary,
                change_summary=change_summary,
                aggravation_argument=_build_aggravation_argument(body_part, label, pre_summary, post_summary, change_summary),
                defense_counterpoint=_build_defense_counterpoint(body_part, label, pre_encounters),
                pre_accident_pages=sorted({page for encounter in pre_encounters for page in encounter.source_pages}),
                post_accident_pages=sorted({page for encounter in post_encounters for page in encounter.source_pages}),
            )
        )
    return comparisons


def summarize_encounters(
    encounters: list[ChronologyEncounter],
    accident_date: str,
    comparisons: list[PrePostComparison] | None = None,
) -> ChronologySummary:
    del accident_date
    providers = [encounter.provider for encounter in encounters if encounter.provider.strip()]
    pre_accident = [encounter for encounter in encounters if encounter.accident_timing == "PRE_ACCIDENT"]
    post_accident = [encounter for encounter in encounters if encounter.accident_timing in {"POST_ACCIDENT", "SAME_DAY"}]
    date_unclear = [encounter for encounter in encounters if encounter.accident_timing == "DATE_UNCLEAR"]

    body_parts = merge_string_lists([], [item for encounter in encounters for item in encounter.body_parts])

    escalation_flags: list[str] = []
    for encounter in encounters:
        haystack = " ".join(
            [encounter.encounter_type, *encounter.treatments, *encounter.diagnoses, encounter.significance]
        )
        for pattern, message in ESCALATION_PATTERNS:
            if pattern.search(haystack) and message not in escalation_flags:
                escalation_flags.append(message)

    post_dates = [parse_encounter_date(encounter.encounter_date) for encounter in post_accident if encounter.encounter_date]
    post_dates = [value for value in post_dates if value != date.max]
    gap_alerts: list[str] = []
    for left, right in zip(post_dates, post_dates[1:]):
        delta = (right - left).days
        if delta >= 45:
            gap_alerts.append(
                f"Gap of {delta} days between documented encounters on "
                f"{left.strftime('%m-%d-%Y')} and {right.strftime('%m-%d-%Y')}."
            )

    comparisons = comparisons or []
    aggravation_candidates = [item for item in comparisons if item.comparison_label == "POSSIBLE_AGGRAVATION"]
    new_post_accident = [item for item in comparisons if item.comparison_label == "POST_ACCIDENT_ONLY"]

    return ChronologySummary(
        encounter_count=len(encounters),
        provider_count=len({normalize_key_part(provider) for provider in providers}),
        pre_accident_count=len(pre_accident),
        post_accident_count=len(post_accident),
        date_unclear_count=len(date_unclear),
        first_post_accident_date=post_dates[0].isoformat() if post_dates else "",
        last_post_accident_date=post_dates[-1].isoformat() if post_dates else "",
        body_parts=body_parts,
        escalation_flags=escalation_flags,
        gap_alerts=gap_alerts,
        comparison_count=len(comparisons),
        aggravation_candidate_count=len(aggravation_candidates),
        new_post_accident_body_part_count=len(new_post_accident),
    )


def write_chronology_outputs(result: ChronologyRunResult, output_dir: Path) -> tuple[Path, Path, Path, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    json_path = output_dir / f"{result.case_id}_chronology_report.json"
    markdown_path = output_dir / f"{result.case_id}_chronology_report.md"
    csv_path = output_dir / f"{result.case_id}_chronology_report.csv"
    docx_path = output_dir / f"{result.case_id}_chronology_report.docx"

    with json_path.open("w", encoding="utf-8") as handle:
        json.dump(result.to_dict(), handle, indent=2)

    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            [
                "Encounter Date",
                "Provider",
                "Specialty",
                "Encounter Type",
                "Body Parts",
                "Symptoms",
                "Diagnoses",
                "Treatments",
                "Medications",
                "Work Status",
                "Accident Timing",
                "Causation Assessment",
                "Pages",
                "Significance",
                "Evidence Quote",
            ]
        )
        for encounter in result.encounters:
            writer.writerow(
                [
                    format_display_date(encounter.encounter_date),
                    encounter.provider,
                    encounter.specialty,
                    encounter.encounter_type,
                    "; ".join(encounter.body_parts),
                    "; ".join(encounter.symptoms),
                    "; ".join(encounter.diagnoses),
                    "; ".join(encounter.treatments),
                    "; ".join(encounter.medications),
                    encounter.work_status,
                    encounter.accident_timing,
                    encounter.causation_assessment,
                    ", ".join(str(page) for page in encounter.source_pages),
                    encounter.significance,
                    encounter.evidence_quote,
                ]
            )

    with markdown_path.open("w", encoding="utf-8") as handle:
        handle.write(f"# Chronology Report: {result.case_id}\n\n")
        handle.write(f"- Accident Date: {format_display_date(result.accident_date)}\n")
        handle.write(f"- Provider: {result.provider_kind}\n")
        handle.write(f"- Model: {result.model_name}\n")
        handle.write(f"- PDF: {result.pdf_path}\n")
        handle.write(f"- Chunks: {', '.join(f'{chunk[0]}-{chunk[-1]}' for chunk in result.scanned_chunks) or 'None'}\n")
        handle.write(f"- Source PDFs: {len(result.source_documents)}\n\n")

        if result.source_documents:
            handle.write("## Source PDFs\n\n")
            for source in result.source_documents:
                label = source.intake_label or source.file_name
                details = []
                if source.document_date:
                    details.append(f"date {format_display_date(source.document_date)}")
                if source.document_type:
                    details.append(source.document_type)
                if source.provider_hint:
                    details.append(source.provider_hint)
                detail_text = f" | {' | '.join(details)}" if details else ""
                handle.write(
                    f"- {label}{detail_text} | combined pages {source.combined_page_start}-{source.combined_page_end} | {source.page_count} page(s) | saved at {source.file_path}\n"
                )
            handle.write("\n")

        handle.write("## Summary\n\n")
        handle.write(f"- Encounter Count: {result.summary.encounter_count}\n")
        handle.write(f"- Provider Count: {result.summary.provider_count}\n")
        handle.write(f"- Pre-Accident Entries: {result.summary.pre_accident_count}\n")
        handle.write(f"- Post-Accident Entries: {result.summary.post_accident_count}\n")
        handle.write(f"- Date-Unclear Entries: {result.summary.date_unclear_count}\n")
        handle.write(f"- First Post-Accident Date: {format_display_date(result.summary.first_post_accident_date) or 'Unknown'}\n")
        handle.write(f"- Last Post-Accident Date: {format_display_date(result.summary.last_post_accident_date) or 'Unknown'}\n")
        handle.write(f"- Body Parts: {', '.join(result.summary.body_parts) or 'None'}\n")
        handle.write(f"- Escalation Flags: {'; '.join(result.summary.escalation_flags) or 'None'}\n")
        handle.write(f"- Gap Alerts: {'; '.join(result.summary.gap_alerts) or 'None'}\n")
        handle.write(f"- Pre/Post Comparisons: {result.summary.comparison_count}\n")
        handle.write(f"- Aggravation Candidates: {result.summary.aggravation_candidate_count}\n")
        handle.write(f"- Post-Accident-Only Body Parts: {result.summary.new_post_accident_body_part_count}\n\n")

        if result.notes:
            handle.write("## Notes\n\n")
            for note in result.notes:
                handle.write(f"- {note}\n")
            handle.write("\n")

        handle.write("## Pre/Post Comparison\n\n")
        if not result.comparisons:
            handle.write("No pre/post comparison items were generated.\n\n")
        for index, comparison in enumerate(result.comparisons, start=1):
            pre_pages = ", ".join(str(page) for page in comparison.pre_accident_pages) or "None"
            post_pages = ", ".join(str(page) for page in comparison.post_accident_pages) or "None"
            handle.write(f"### Comparison {index}: {comparison.body_part}\n\n")
            handle.write(f"- Label: {comparison.comparison_label}\n")
            handle.write(f"- Pre-Accident Pages: {pre_pages}\n")
            handle.write(f"- Post-Accident Pages: {post_pages}\n")
            handle.write(f"- Pre-Accident Summary: {comparison.pre_accident_summary}\n")
            handle.write(f"- Post-Accident Summary: {comparison.post_accident_summary}\n")
            handle.write(f"- Change Summary: {comparison.change_summary}\n")
            handle.write(f"- Attorney View: {comparison.aggravation_argument}\n")
            handle.write(f"- Defense View: {comparison.defense_counterpoint}\n\n")

        handle.write("## Encounters\n\n")
        if not result.encounters:
            handle.write("No encounters were extracted.\n")
        for index, encounter in enumerate(result.encounters, start=1):
            pages = ", ".join(str(page) for page in encounter.source_pages) or "Unknown"
            handle.write(f"### Encounter {index}: {format_display_date(encounter.encounter_date) or 'Unknown Date'} - {encounter.provider or 'Unknown Provider'}\n\n")
            handle.write(f"- Specialty: {encounter.specialty or 'Unknown'}\n")
            handle.write(f"- Encounter Type: {encounter.encounter_type or 'Unknown'}\n")
            handle.write(f"- Pages: {pages}\n")
            handle.write(f"- Accident Timing: {encounter.accident_timing}\n")
            handle.write(f"- Causation Assessment: {encounter.causation_assessment}\n")
            handle.write(f"- Body Parts: {', '.join(encounter.body_parts) or 'None'}\n")
            handle.write(f"- Symptoms: {', '.join(encounter.symptoms) or 'None'}\n")
            handle.write(f"- Diagnoses: {', '.join(encounter.diagnoses) or 'None'}\n")
            handle.write(f"- Treatments: {', '.join(encounter.treatments) or 'None'}\n")
            handle.write(f"- Medications: {', '.join(encounter.medications) or 'None'}\n")
            handle.write(f"- Work Status: {encounter.work_status or 'None'}\n")
            handle.write(f"- Significance: {encounter.significance or 'None'}\n")
            handle.write(f"- Quote: {encounter.evidence_quote or 'None'}\n\n")

    write_simple_docx_from_markdown(markdown_path.read_text(encoding="utf-8"), docx_path)
    return json_path, markdown_path, csv_path, docx_path


def run_chronology_pipeline(
    config: AppConfig,
    provider: AiProvider,
    pages: list[PageText] | None = None,
    *,
    source_documents: list[SourceDocument] | None = None,
    pre_notes: list[str] | None = None,
) -> ChronologyRunResult:
    notes = list(pre_notes or [])
    if pages is None:
        load_result = load_pdf_pages_with_notes(config.pdf_path, ocr_mode=config.inputs.ocr_mode)
        loaded_pages = load_result.pages
        notes.extend(load_result.notes)
    else:
        loaded_pages = pages

    notes.append(f"Loaded {len(loaded_pages)} page(s) from {config.pdf_path}.")
    populated_pages = [page.page_number for page in loaded_pages if page.text.strip()]
    if not populated_pages:
        notes.append("No text-bearing pages were detected in the PDF.")
    else:
        notes.append(f"Detected text on {len(populated_pages)} page(s).")

    candidate_page_numbers, _page_analysis, skipped_page_numbers = select_chronology_candidate_pages(loaded_pages)
    if populated_pages:
        notes.append(
            f"Chronology triage kept {len(candidate_page_numbers)} of {len(populated_pages)} text-bearing page(s) as clinical candidates."
        )
        if skipped_page_numbers:
            skipped_display = ", ".join(str(page_number) for page_number in skipped_page_numbers[:12])
            if len(skipped_page_numbers) > 12:
                skipped_display = f"{skipped_display}, +{len(skipped_page_numbers) - 12} more"
            notes.append(f"Chronology triage skipped likely low-value pages: {skipped_display}.")

    page_map = {page.page_number: page for page in loaded_pages}
    candidate_pages = [page_map[number] for number in candidate_page_numbers if number in page_map]
    if not candidate_pages and populated_pages:
        candidate_page_numbers = list(populated_pages)
        candidate_pages = [page_map[number] for number in candidate_page_numbers if number in page_map]
        notes.append("Chronology triage did not isolate clinical pages, so the pipeline fell back to all text-bearing pages.")

    encounter_clusters = build_encounter_clusters(candidate_pages)
    if encounter_clusters:
        cluster_ranges = ", ".join(
            f"{cluster[0]}-{cluster[-1]}" if len(cluster) > 1 else str(cluster[0])
            for cluster in encounter_clusters[:12]
        )
        if len(encounter_clusters) > 12:
            cluster_ranges = f"{cluster_ranges}, +{len(encounter_clusters) - 12} more"
        notes.append(f"Detected {len(encounter_clusters)} encounter-style cluster(s): {cluster_ranges}")

    page_chunks = build_chronology_chunks_from_clusters(
        encounter_clusters,
        chunk_size=config.chronology.chunk_size,
        overlap=config.chronology.page_overlap,
    )
    if not page_chunks and candidate_page_numbers:
        page_chunks = build_page_chunks(
            candidate_page_numbers,
            chunk_size=config.chronology.chunk_size,
            overlap=config.chronology.page_overlap,
        )
        notes.append("Encounter clustering did not produce chronology chunks, so the pipeline fell back to page chunking.")
    if page_chunks:
        chunk_ranges = ", ".join(
            f"{chunk[0]}-{chunk[-1]}" if len(chunk) > 1 else str(chunk[0])
            for chunk in page_chunks[:12]
        )
        if len(page_chunks) > 12:
            chunk_ranges = f"{chunk_ranges}, +{len(page_chunks) - 12} more"
        notes.append(f"Prepared {len(page_chunks)} chronology chunk(s): {chunk_ranges}")

    encounters: list[ChronologyEncounter] = []
    for chunk in page_chunks:
        prompt_pages = [page_map[number] for number in chunk if number in page_map]
        try:
            chunk_encounters = extract_chunk_encounters(
                provider,
                config,
                prompt_pages,
                fallback_pages=chunk,
            )
        except Exception as exc:
            notes.append(f"Chunk {chunk[0]}-{chunk[-1]} failed: {exc}")
            continue

        encounters.extend(chunk_encounters)
        notes.append(f"Chunk {chunk[0]}-{chunk[-1]} returned {len(chunk_encounters)} encounter candidate(s).")
        if chunk_encounters or not chunk_has_recovery_signal(prompt_pages):
            continue

        recovery_chunks = build_recovery_page_chunks(chunk)
        notes.append(
            f"Chunk {chunk[0]}-{chunk[-1]} triggered recovery pass across {len(recovery_chunks)} focused window(s)."
        )
        recovered_encounters: list[ChronologyEncounter] = []
        for recovery_chunk in recovery_chunks:
            recovery_pages = [page_map[number] for number in recovery_chunk if number in page_map]
            try:
                recovery_chunk_encounters = extract_chunk_encounters(
                    provider,
                    config,
                    recovery_pages,
                    fallback_pages=recovery_chunk,
                    recovery=True,
                )
            except Exception as exc:
                notes.append(f"Recovery window {recovery_chunk[0]}-{recovery_chunk[-1]} failed: {exc}")
                continue

            recovered_encounters.extend(recovery_chunk_encounters)
            notes.append(
                f"Recovery window {recovery_chunk[0]}-{recovery_chunk[-1]} returned {len(recovery_chunk_encounters)} encounter candidate(s)."
            )

        if recovered_encounters:
            encounters.extend(recovered_encounters)
            notes.append(
                f"Recovery pass for chunk {chunk[0]}-{chunk[-1]} recovered {len(recovered_encounters)} encounter candidate(s)."
            )
        else:
            notes.append(f"Recovery pass for chunk {chunk[0]}-{chunk[-1]} did not recover additional encounters.")

    unique_encounters = sort_encounters(merge_encounters(encounters))
    if encounters:
        notes.append(
            f"Merged {len(encounters)} raw encounter candidate(s) into {len(unique_encounters)} unique chronology item(s)."
        )
    if not unique_encounters:
        notes.append("No chronology encounters were extracted from the scanned chunks.")

    comparisons = build_pre_post_comparisons(unique_encounters)
    if comparisons:
        notes.append(f"Built {len(comparisons)} pre/post comparison item(s).")
    else:
        notes.append("No pre/post comparison items were generated from the extracted encounters.")

    summary = summarize_encounters(unique_encounters, config.case.accident_date, comparisons=comparisons)
    result = ChronologyRunResult(
        case_id=config.case.case_id,
        accident_date=config.case.accident_date,
        provider_kind=provider.settings.kind,
        model_name=provider.settings.model,
        pdf_path=str(config.pdf_path),
        generated_at=datetime.now(timezone.utc).isoformat(),
        scanned_chunks=page_chunks,
        encounters=unique_encounters,
        summary=summary,
        comparisons=comparisons,
        source_documents=list(source_documents or []),
        notes=notes,
    )

    json_path, markdown_path, csv_path, docx_path = write_chronology_outputs(result, config.output_dir)
    result.notes.extend(
        [
            f"JSON report written to {json_path}",
            f"Markdown report written to {markdown_path}",
            f"CSV report written to {csv_path}",
            f"Word report written to {docx_path}",
        ]
    )
    return result























