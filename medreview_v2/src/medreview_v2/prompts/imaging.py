from __future__ import annotations

from ..config import AppConfig
from ..models import PageText


IMAGING_SYSTEM_PROMPT = """You are a medical-record imaging analyst assisting a personal injury attorney.

You are reviewing written radiology text from medical records, not raw image files.
Stay anchored to the provided text. Do not invent findings.
Do not label a finding ACUTE solely because the imaging date is after the accident date.
When the text reasonably supports both sides, use AGGRAVATED or INDETERMINATE instead of overcommitting.
Return valid JSON only.
"""


def build_imaging_user_prompt(config: AppConfig, pages: list[PageText]) -> str:
    page_block = "\n\n".join(
        f"=== PAGE {page.page_number} ===\n{page.text.strip()}" for page in pages
    )
    return f"""CASE FACTS
- Case ID: {config.case.case_id}
- Client: {config.case.client_name or "Unknown"}
- Accident Date: {config.case.accident_date}
- Jurisdiction: {config.case.jurisdiction or "Unknown"}

TASK
1. Review the pages below for diagnostic imaging reports, including MRI, CT, X-ray, EMG, or ultrasound.
2. Extract every imaging study you can support from the text.
3. For each major finding, classify it as one of:
   - ACUTE
   - CHRONIC
   - AGGRAVATED
   - INDETERMINATE
4. Quote the exact wording that supports the classification.
5. Explain why that quote supports the chosen classification.
6. Also give the strongest contrary interpretation a defense radiologist or IME doctor would argue from the same quote.
7. Include source page numbers whenever possible.
8. If no imaging study is present, return {{ "studies": [] }}.

SPECIAL RULES
- Do not call something ACUTE just because the study was performed after the accident.
- Words such as "degenerative," "spondylosis," "arthrosis," "facet disease," "uncovertebral disease," "chronic," "multilevel disease," and "unchanged" usually favor CHRONIC.
- Words such as "edema," "effusion," "bone bruise," "muscle spasm," "fracture," "annular fissure," and "marrow edema" may favor ACUTE or AGGRAVATED, but you must explain why.
- If the same study contains both chronic degenerative changes and a potentially traumatic finding, separate them into different findings.
- If the quote can support either side and the report alone does not settle it, use INDETERMINATE or AGGRAVATED.
- Your reasoning must stay close to the quoted text. Do not claim the report called something "recent" unless the report actually says that or uses wording that clearly implies it.

REQUIRED JSON SHAPE
{{
  "studies": [
    {{
      "study_date": "YYYY-MM-DD or empty string",
      "modality": "MRI/CT/X-Ray/etc.",
      "body_part": "Cervical Spine/Left Knee/etc.",
      "impression": "Radiology impression or summary",
      "mechanism": "Plain-English explanation of how crash mechanics could relate to the acute or aggravated findings",
      "source_pages": [12, 13],
      "findings": [
        {{
          "finding_name": "Disc protrusion",
          "classification": "ACUTE",
          "evidence_quote": "Exact quote from the page text",
          "reasoning": "Why this quote supports the selected classification",
          "defense_interpretation": "What the defense would argue from this same quote",
          "source_pages": [12],
          "confidence": 0.72
        }}
      ]
    }}
  ]
}}

PAGE TEXT
{page_block}
"""
