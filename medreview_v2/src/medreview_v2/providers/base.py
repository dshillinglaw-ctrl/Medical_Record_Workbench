from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from ..config import ProviderSettings


class AiProvider(ABC):
    def __init__(self, settings: ProviderSettings) -> None:
        self.settings = settings

    @property
    def label(self) -> str:
        return f"{self.settings.kind}:{self.settings.model}"

    def healthcheck(self) -> dict[str, Any]:
        return {
            "ok": True,
            "kind": self.settings.kind,
            "model": self.settings.model,
            "message": "No live healthcheck implemented for this provider.",
        }

    def list_models(self) -> list[str]:
        return []

    @abstractmethod
    def chat_json(self, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    def chat_text(self, system_prompt: str, user_prompt: str) -> str:
        raise NotImplementedError
