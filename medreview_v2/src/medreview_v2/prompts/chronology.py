from __future__ import annotations

from ..config import AppConfig
from ..models import PageText


CHRONOLOGY_SYSTEM_PROMPT = """You are a medical chronology extraction engine for plaintiff-side legal review.
Return valid JSON only.

Extract medical encounters and treatment events conservatively. Every item must be grounded in the provided pages.
Do not invent dates, providers, diagnoses, treatment details, or causation conclusions.
If a field is not supported by the text, use an empty string or an empty list.
Use page citations and exact supporting quotes.

You are helping build a treatment chronology, not writing advocacy copy.
Keep the factual extraction separate from the causation assessment.
"""


def _join_page_blocks(pages: list[PageText]) -> str:
    page_blocks = []
    for page in pages:
        page_blocks.append(f"[PAGE {page.page_number}]\n{page.text.strip()}")
    return "\n\n".join(page_blocks)


def build_chronology_user_prompt(config: AppConfig, pages: list[PageText]) -> str:
    joined_pages = _join_page_blocks(pages)
    return f"""
ACCIDENT DATE: {config.case.accident_date}
CLIENT NAME: {config.case.client_name or 'Unknown'}
JURISDICTION: {config.case.jurisdiction or 'Unknown'}

TASK:
Extract every distinct medical encounter, treatment visit, imaging appointment, procedure, referral event, or therapy session shown on these pages.

For each encounter, return:
- encounter_date: YYYY-MM-DD if explicit, otherwise ""
- provider: facility or treating provider name
- specialty: PT, chiropractic, orthopedics, pain management, ER, PCP, radiology, surgery, etc.
- encounter_type: evaluation, follow-up, physical therapy, imaging, injection, surgery, ER visit, consultation, procedure, discharge, referral, medication management, etc.
- body_parts: list of body parts actually discussed
- symptoms: list of complaints or symptoms
- diagnoses: list of diagnoses or impressions
- treatments: list of treatments, therapy, orders, referrals, or plan items
- medications: list of medications started, continued, or discussed
- work_status: return-to-work or restrictions language if present
- accident_timing: PRE_ACCIDENT, POST_ACCIDENT, SAME_DAY, or DATE_UNCLEAR
- causation_assessment: LIKELY_RELATED, LIKELY_PREEXISTING, AGGRAVATION_POSSIBLE, or UNCLEAR
- significance: 1-3 sentences explaining why this encounter matters in the treatment course
- evidence_quote: short exact quote that supports the extraction
- source_pages: list of page numbers

RULES:
- One row per distinct encounter when the pages allow you to separate them.
- If the pages only summarize prior treatment history without enough detail to split into separate visits, you may return one historical encounter for that prior course of treatment.
- Do not classify something as LIKELY_RELATED solely because it happened after the accident.
- Degenerative history, prior similar complaints, prior treatment, prior surgery, and chronic disease language usually favor LIKELY_PREEXISTING or AGGRAVATION_POSSIBLE.
- New imaging, new referrals, injections, surgery recommendations, and clear escalation in treatment should be captured as separate encounters when they are explicit.
- Keep page citations accurate.

Return JSON with this shape:
{{
  "encounters": [
    {{
      "encounter_date": "2025-09-20",
      "provider": "Example Orthopedics",
      "specialty": "Orthopedics",
      "encounter_type": "Initial evaluation",
      "body_parts": ["cervical spine", "left shoulder"],
      "symptoms": ["neck pain", "left shoulder pain"],
      "diagnoses": ["cervical strain"],
      "treatments": ["ordered MRI", "started physical therapy"],
      "medications": ["Medrol Dosepak"],
      "work_status": "No lifting over 10 pounds",
      "accident_timing": "POST_ACCIDENT",
      "causation_assessment": "LIKELY_RELATED",
      "significance": "This is the first specialty evaluation after the crash and it documents ongoing neck pain with escalation to imaging.",
      "evidence_quote": "Ordered MRI of the cervical spine and began physical therapy",
      "source_pages": [12, 13]
    }}
  ]
}}

PAGES:
{joined_pages}
""".strip()


def build_chronology_recovery_user_prompt(config: AppConfig, pages: list[PageText]) -> str:
    joined_pages = _join_page_blocks(pages)
    return f"""
ACCIDENT DATE: {config.case.accident_date}
CLIENT NAME: {config.case.client_name or 'Unknown'}
JURISDICTION: {config.case.jurisdiction or 'Unknown'}

RECOVERY PASS:
A prior extraction attempt returned no encounters, but these pages appear to contain clinical record content.
Re-read carefully and recover any missed office visit, ER visit, therapy visit, imaging event, referral, medication-management event, or historical treatment encounter that is actually supported by the pages.
Do not skip pre-accident visits, chronic complaints, or imaging orders just because later records discuss post-accident care.
If the pages truly do not support a distinct encounter, return an empty encounters list.

TASK:
Extract every distinct medical encounter, treatment visit, imaging appointment, procedure, referral event, or therapy session shown on these pages.

For each encounter, return:
- encounter_date: YYYY-MM-DD if explicit, otherwise ""
- provider: facility or treating provider name
- specialty: PT, chiropractic, orthopedics, pain management, ER, PCP, radiology, surgery, etc.
- encounter_type: evaluation, follow-up, physical therapy, imaging, injection, surgery, ER visit, consultation, procedure, discharge, referral, medication management, etc.
- body_parts: list of body parts actually discussed
- symptoms: list of complaints or symptoms
- diagnoses: list of diagnoses or impressions
- treatments: list of treatments, therapy, orders, referrals, or plan items
- medications: list of medications started, continued, or discussed
- work_status: return-to-work or restrictions language if present
- accident_timing: PRE_ACCIDENT, POST_ACCIDENT, SAME_DAY, or DATE_UNCLEAR
- causation_assessment: LIKELY_RELATED, LIKELY_PREEXISTING, AGGRAVATION_POSSIBLE, or UNCLEAR
- significance: 1-3 sentences explaining why this encounter matters in the treatment course
- evidence_quote: short exact quote that supports the extraction
- source_pages: list of page numbers

Return JSON with this shape:
{{
  "encounters": [
    {{
      "encounter_date": "2025-09-20",
      "provider": "Example Orthopedics",
      "specialty": "Orthopedics",
      "encounter_type": "Initial evaluation",
      "body_parts": ["cervical spine", "left shoulder"],
      "symptoms": ["neck pain", "left shoulder pain"],
      "diagnoses": ["cervical strain"],
      "treatments": ["ordered MRI", "started physical therapy"],
      "medications": ["Medrol Dosepak"],
      "work_status": "No lifting over 10 pounds",
      "accident_timing": "POST_ACCIDENT",
      "causation_assessment": "LIKELY_RELATED",
      "significance": "This is the first specialty evaluation after the crash and it documents ongoing neck pain with escalation to imaging.",
      "evidence_quote": "Ordered MRI of the cervical spine and began physical therapy",
      "source_pages": [12, 13]
    }}
  ]
}}

PAGES:
{joined_pages}
""".strip()
