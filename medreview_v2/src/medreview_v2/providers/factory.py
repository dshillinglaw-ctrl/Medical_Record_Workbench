from __future__ import annotations

from ..config import ProviderSettings
from .anthropic import AnthropicProvider
from .base import AiProvider
from .mock import MockProvider
from .ollama import OllamaProvider
from .openai_compatible import OpenAICompatibleProvider


def build_provider(settings: ProviderSettings, dry_run: bool = False) -> AiProvider:
    if dry_run or settings.kind == "mock":
        return MockProvider(settings)
    if settings.kind == "ollama":
        return OllamaProvider(settings)
    if settings.kind == "openai_compatible":
        return OpenAICompatibleProvider(settings)
    if settings.kind == "anthropic":
        return AnthropicProvider(settings)
    raise ValueError(f"Unsupported provider kind: {settings.kind}")
