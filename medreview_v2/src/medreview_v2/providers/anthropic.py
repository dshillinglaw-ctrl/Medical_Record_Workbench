from __future__ import annotations

import os
from typing import Any

from .base import AiProvider
from .http_client import post_json
from .utils import coerce_text_content, parse_json_text


class AnthropicProvider(AiProvider):
    def _api_key(self) -> tuple[str, str | None]:
        env_name = self.settings.api_key_env or "ANTHROPIC_API_KEY"
        return env_name, os.environ.get(env_name)

    def _headers(self) -> dict[str, str]:
        env_name, api_key = self._api_key()
        if not api_key:
            raise RuntimeError(f"Missing API key in environment variable {env_name}")
        return {
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
        }

    def healthcheck(self) -> dict[str, Any]:
        env_name, api_key = self._api_key()
        return {
            "ok": bool(api_key),
            "kind": self.settings.kind,
            "base_url": self.settings.base_url,
            "model": self.settings.model,
            "api_key_env": env_name,
            "message": "API key found." if api_key else f"Missing API key in {env_name}",
        }

    def _chat(self, system_prompt: str, user_prompt: str, expect_json: bool) -> str:
        payload: dict[str, Any] = {
            "model": self.settings.model,
            "system": system_prompt,
            "messages": [{"role": "user", "content": user_prompt}],
            "max_tokens": self.settings.options.get("max_tokens", 2500),
            "temperature": self.settings.options.get("temperature", 0.1),
        }
        if expect_json:
            payload["system"] = system_prompt + "\n\nReturn valid JSON only."

        response = post_json(
            f"{self.settings.base_url.rstrip('/')}/v1/messages",
            payload,
            headers=self._headers(),
            timeout_seconds=self.settings.timeout_seconds,
        )
        content = response.get("content", [])
        return coerce_text_content(content)

    def chat_json(self, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        return parse_json_text(self._chat(system_prompt, user_prompt, expect_json=True))

    def chat_text(self, system_prompt: str, user_prompt: str) -> str:
        return self._chat(system_prompt, user_prompt, expect_json=False)
