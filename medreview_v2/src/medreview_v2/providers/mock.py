from __future__ import annotations

from typing import Any

from .base import AiProvider


class MockProvider(AiProvider):
    def __init__(
        self,
        settings,
        canned_json: dict[str, Any] | None = None,
        canned_text: str | None = None,
        canned_chronology_json: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(settings)
        default_imaging_json = {
            "studies": [
                {
                    "study_date": "2023-07-10",
                    "modality": "MRI",
                    "body_part": "Cervical Spine",
                    "impression": "Small central disc protrusion at C5-6 with annular fissure.",
                    "mechanism": "A rear-end collision can produce sudden flexion-extension forces on the cervical spine.",
                    "source_pages": [2],
                    "findings": [
                        {
                            "finding_name": "Disc protrusion at C5-6",
                            "classification": "ACUTE",
                            "evidence_quote": "Small central disc protrusion at C5-6 with annular fissure",
                            "reasoning": "The report describes a focal protrusion and fissure that may be consistent with recent trauma, depending on the full clinical timeline.",
                            "defense_interpretation": "Defense would argue a single report cannot exclude pre-existing degeneration without prior imaging for comparison.",
                            "source_pages": [2],
                            "confidence": 0.73,
                        }
                    ],
                }
            ]
        }
        default_chronology_json = {
            "encounters": [
                {
                    "encounter_date": "2023-07-12",
                    "provider": "Mock Orthopedics",
                    "specialty": "Orthopedics",
                    "encounter_type": "Initial evaluation",
                    "body_parts": ["cervical spine"],
                    "symptoms": ["neck pain"],
                    "diagnoses": ["cervical strain"],
                    "treatments": ["ordered MRI", "started physical therapy"],
                    "medications": ["Medrol Dosepak"],
                    "work_status": "No lifting over 10 pounds",
                    "accident_timing": "POST_ACCIDENT",
                    "causation_assessment": "LIKELY_RELATED",
                    "significance": "First specialty evaluation after the collision with escalation to imaging and therapy.",
                    "evidence_quote": "Ordered MRI and started physical therapy",
                    "source_pages": [3],
                }
            ]
        }
        if canned_json and "encounters" in canned_json and canned_chronology_json is None:
            self._canned_chronology_json = canned_json
            self._canned_imaging_json = default_imaging_json
        elif canned_json and "studies" in canned_json:
            self._canned_imaging_json = canned_json
            self._canned_chronology_json = canned_chronology_json or default_chronology_json
        else:
            self._canned_imaging_json = default_imaging_json
            self._canned_chronology_json = canned_chronology_json or default_chronology_json
        self._canned_text = canned_text or "Mock provider response."

    def healthcheck(self) -> dict[str, Any]:
        return {
            "ok": True,
            "kind": self.settings.kind,
            "model": self.settings.model,
            "message": "Mock provider is ready.",
            "models": [self.settings.model],
        }

    def list_models(self) -> list[str]:
        return [self.settings.model]

    def chat_json(self, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        prompt_text = f"{system_prompt}\n{user_prompt}".lower()
        if 'extract every distinct medical encounter' in prompt_text or 'encounters' in prompt_text:
            return self._canned_chronology_json
        return self._canned_imaging_json

    def chat_text(self, system_prompt: str, user_prompt: str) -> str:
        return self._canned_text

