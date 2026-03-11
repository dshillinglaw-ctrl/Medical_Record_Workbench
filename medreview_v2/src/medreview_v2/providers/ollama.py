from __future__ import annotations

from typing import Any

from .base import AiProvider
from .http_client import get_json, post_json
from .utils import parse_json_text


class OllamaProvider(AiProvider):
    def _chat(self, system_prompt: str, user_prompt: str, expect_json: bool) -> str:
        base_url = self.settings.base_url.rstrip("/")
        payload: dict[str, Any] = {
            "model": self.settings.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "stream": False,
            "options": self.settings.options,
        }
        if expect_json:
            payload["format"] = "json"

        response = post_json(
            f"{base_url}/api/chat",
            payload,
            timeout_seconds=self.settings.timeout_seconds,
        )
        return str(response.get("message", {}).get("content", ""))

    def list_models(self) -> list[str]:
        base_url = self.settings.base_url.rstrip("/")
        response = get_json(
            f"{base_url}/api/tags",
            timeout_seconds=min(self.settings.timeout_seconds, 30),
        )
        models = response.get("models", [])
        names = [str(item.get("name", "")).strip() for item in models if isinstance(item, dict)]
        return sorted(name for name in names if name)

    def healthcheck(self) -> dict[str, Any]:
        try:
            models = self.list_models()
        except Exception as exc:
            return {
                "ok": False,
                "kind": self.settings.kind,
                "base_url": self.settings.base_url,
                "model": self.settings.model,
                "message": str(exc),
                "models": [],
            }

        return {
            "ok": True,
            "kind": self.settings.kind,
            "base_url": self.settings.base_url,
            "model": self.settings.model,
            "model_available": self.settings.model in models,
            "model_count": len(models),
            "models": models,
        }

    def chat_json(self, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        return parse_json_text(self._chat(system_prompt, user_prompt, expect_json=True))

    def chat_text(self, system_prompt: str, user_prompt: str) -> str:
        return self._chat(system_prompt, user_prompt, expect_json=False)
