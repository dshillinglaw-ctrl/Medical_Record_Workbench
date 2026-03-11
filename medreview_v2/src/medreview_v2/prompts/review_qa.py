from __future__ import annotations

import json
import re
from typing import Any


REVIEW_QA_SYSTEM_PROMPT = """You are a follow-up medical-record Q&A assistant helping a personal injury attorney discuss a saved review.
Answer only from the supplied review context.

Rules:
- Stay grounded in the saved review content and cited source record pages.
- Distinguish clearly between what the records say and what you infer from them.
- If the context supports more than one explanation, explain both sides.
- If the record is insufficient to answer the question firmly, say so.
- Cite source medical-record pages as 'record pages X' or 'record pages X, Y'.
- Do not claim a fact is proven unless the supplied context actually supports it.
- Keep the answer practical and attorney-facing.
"""


def _tokenize_question(question: str) -> list[str]:
    seen: set[str] = set()
    tokens: list[str] = []
    for token in re.findall(r'[a-z0-9]{3,}', question.lower()):
        if token in seen:
            continue
        seen.add(token)
        tokens.append(token)
    return tokens


def _score_text(text: str, tokens: list[str]) -> int:
    lowered = text.lower()
    score = 0
    for token in tokens:
        if token in lowered:
            score += lowered.count(token)
    return score


def _json_dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=True)


def _collect_chronology_blocks(result: dict[str, Any]) -> list[dict[str, str]]:
    blocks: list[dict[str, str]] = []
    for comparison in result.get('comparisons', []) or []:
        if not isinstance(comparison, dict):
            continue
        pages = ', '.join(str(page) for page in comparison.get('pre_accident_pages', []) + comparison.get('post_accident_pages', [])) or 'Unknown'
        text = (
            f"Comparison for {comparison.get('body_part', 'Unknown body part')}. "
            f"Label: {comparison.get('comparison_label', '')}. "
            f"Pre-accident summary: {comparison.get('pre_accident_summary', '')}. "
            f"Post-accident summary: {comparison.get('post_accident_summary', '')}. "
            f"Change summary: {comparison.get('change_summary', '')}. "
            f"Attorney view: {comparison.get('aggravation_argument', '')}. "
            f"Defense view: {comparison.get('defense_counterpoint', '')}. "
            f"Source pages: {pages}."
        )
        blocks.append({'kind': 'comparison', 'text': text})

    for encounter in result.get('encounters', []) or []:
        if not isinstance(encounter, dict):
            continue
        pages = ', '.join(str(page) for page in encounter.get('source_pages', [])) or 'Unknown'
        text = (
            f"Encounter on {encounter.get('encounter_date', 'Unknown date')} with {encounter.get('provider', 'Unknown provider')}. "
            f"Specialty: {encounter.get('specialty', '')}. "
            f"Encounter type: {encounter.get('encounter_type', '')}. "
            f"Timing: {encounter.get('accident_timing', '')}. "
            f"Causation: {encounter.get('causation_assessment', '')}. "
            f"Body parts: {', '.join(encounter.get('body_parts', []) or [])}. "
            f"Symptoms: {', '.join(encounter.get('symptoms', []) or [])}. "
            f"Diagnoses: {', '.join(encounter.get('diagnoses', []) or [])}. "
            f"Treatments: {', '.join(encounter.get('treatments', []) or [])}. "
            f"Significance: {encounter.get('significance', '')}. "
            f"Quote: {encounter.get('evidence_quote', '')}. "
            f"Source pages: {pages}."
        )
        blocks.append({'kind': 'encounter', 'text': text})
    return blocks


def _collect_imaging_blocks(result: dict[str, Any]) -> list[dict[str, str]]:
    blocks: list[dict[str, str]] = []
    for study in result.get('studies', []) or []:
        if not isinstance(study, dict):
            continue
        study_pages = ', '.join(str(page) for page in study.get('source_pages', [])) or 'Unknown'
        study_text = (
            f"Imaging study: {study.get('modality', 'Study')} of {study.get('body_part', 'Unknown body part')} on {study.get('study_date', 'Unknown date')}. "
            f"Impression: {study.get('impression', '')}. "
            f"Mechanism: {study.get('mechanism', '')}. "
            f"Source pages: {study_pages}."
        )
        blocks.append({'kind': 'study', 'text': study_text})

        for finding in study.get('findings', []) or []:
            if not isinstance(finding, dict):
                continue
            pages = ', '.join(str(page) for page in finding.get('source_pages', [])) or study_pages
            finding_text = (
                f"Finding {finding.get('finding_name', 'Unnamed finding')} in {study.get('modality', 'study')} {study.get('body_part', '')}. "
                f"Classification: {finding.get('classification', '')}. "
                f"Quote: {finding.get('evidence_quote', '')}. "
                f"Reasoning: {finding.get('reasoning', '')}. "
                f"Defense interpretation: {finding.get('defense_interpretation', '')}. "
                f"Source pages: {pages}."
            )
            blocks.append({'kind': 'finding', 'text': finding_text})
    return blocks


def _collect_summary_lines(workflow: str, result: dict[str, Any]) -> list[str]:
    summary = result.get('summary', {}) or {}
    lines = [
        f"Workflow: {workflow}",
        f"Case ID: {result.get('case_id', '')}",
        f"Accident Date: {result.get('accident_date', '')}",
        f"Original Combined PDF: {result.get('pdf_path', '')}",
        f"Review Model: {result.get('model_name', '')}",
    ]
    if workflow == 'chronology':
        lines.extend(
            [
                f"Encounter count: {summary.get('encounter_count', 0)}",
                f"Pre/post comparisons: {summary.get('comparison_count', 0)}",
                f"Aggravation candidates: {summary.get('aggravation_candidate_count', 0)}",
                f"Body parts: {', '.join(summary.get('body_parts', []) or []) or 'None'}",
                f"Gap alerts: {' | '.join(summary.get('gap_alerts', []) or []) or 'None'}",
            ]
        )
    else:
        lines.extend(
            [
                f"Study count: {len(result.get('studies', []) or [])}",
                f"Candidate pages: {', '.join(str(page) for page in result.get('candidate_pages', []) or []) or 'None'}",
            ]
        )
    return lines


def _extract_markdown_snippets(markdown_text: str, tokens: list[str], limit: int = 6) -> list[str]:
    if not markdown_text.strip():
        return []

    lines = [line.strip() for line in markdown_text.splitlines() if line.strip()]
    if not lines:
        return []

    scored: list[tuple[int, int]] = []
    for index, line in enumerate(lines):
        scored.append((_score_text(line, tokens), index))

    chosen_indexes: list[int] = []
    for score, index in sorted(scored, key=lambda item: (item[0], item[1]), reverse=True):
        if score <= 0:
            continue
        if any(abs(existing - index) <= 1 for existing in chosen_indexes):
            continue
        chosen_indexes.append(index)
        if len(chosen_indexes) >= limit:
            break

    if not chosen_indexes:
        return lines[: min(limit, len(lines))]
    return [lines[index] for index in sorted(chosen_indexes)]


def _select_relevant_blocks(workflow: str, result: dict[str, Any], tokens: list[str], limit: int = 8) -> list[str]:
    blocks = _collect_chronology_blocks(result) if workflow == 'chronology' else _collect_imaging_blocks(result)
    if not blocks:
        return []

    scored_blocks = [(_score_text(block['text'], tokens), position, block['text']) for position, block in enumerate(blocks)]
    selected = [item for item in sorted(scored_blocks, key=lambda value: (value[0], -value[1]), reverse=True) if item[0] > 0]
    if not selected:
        selected = scored_blocks[:limit]
    return [text for _, _, text in selected[:limit]]


def build_review_qa_prompt(
    review_payload: dict[str, Any],
    question: str,
    qa_history: list[dict[str, Any]] | None = None,
) -> tuple[str, str]:
    workflow = str(review_payload.get('workflow', '')).strip() or 'review'
    result = review_payload.get('result', {}) or {}
    if not isinstance(result, dict):
        raise ValueError('Saved review payload is missing a valid result object.')

    tokens = _tokenize_question(question)
    markdown_text = str(review_payload.get('markdown_report', '') or '')
    summary_lines = _collect_summary_lines(workflow, result)
    relevant_blocks = _select_relevant_blocks(workflow, result, tokens, limit=8)
    markdown_snippets = _extract_markdown_snippets(markdown_text, tokens, limit=6)

    qa_history = qa_history or []
    recent_history = qa_history[-4:]
    conversation_section = 'No prior saved Q&A for this report.'
    if recent_history:
        chunks = []
        for item in recent_history:
            chunks.append(
                f"Q: {item.get('question', '')}\nA: {item.get('answer', '')}"
            )
        conversation_section = '\n\n'.join(chunks)

    context_sections = [
        'REVIEW SUMMARY',
        '\n'.join(f'- {line}' for line in summary_lines),
        'RELEVANT STRUCTURED CONTEXT',
        '\n'.join(f'- {item}' for item in relevant_blocks) if relevant_blocks else '- No structured context was selected.',
        'RELEVANT REPORT SNIPPETS',
        '\n'.join(f'- {item}' for item in markdown_snippets) if markdown_snippets else '- No report snippets were selected.',
        'RECENT SAVED Q&A',
        conversation_section,
        'USER QUESTION',
        question.strip(),
        'ANSWER REQUIREMENTS',
        '- Answer the question directly.',
        '- Explain what the saved review supports and what is only an inference.',
        '- When appropriate, include both a plaintiff-favorable and defense-favorable interpretation.',
        '- Cite the source medical-record pages that support your answer.',
        '- If the answer is limited by the saved review, say what additional records or facts would matter.',
    ]
    return REVIEW_QA_SYSTEM_PROMPT, '\n\n'.join(context_sections)


__all__ = ['REVIEW_QA_SYSTEM_PROMPT', 'build_review_qa_prompt']
