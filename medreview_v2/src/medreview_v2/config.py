from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date
import json
from pathlib import Path
from typing import Any


DEFAULT_IMAGING_KEYWORDS = [
    "MRI",
    "CT",
    "X-RAY",
    "XRAY",
    "RADIOLOGY",
    "IMPRESSION",
    "EMG",
    "ULTRASOUND",
]

VALID_OCR_MODES = {"off", "auto", "force"}
LOCAL_OLLAMA_BASE_URL = "http://100.88.52.108:11434"

_PROVIDER_PRESET_DEFINITIONS: dict[str, dict[str, Any]] = {
    "home_qwen27": {
        "label": "Home Ollama - Qwen 3.5 27B",
        "note": "Balanced local option for regular imaging reviews.",
        "settings": {
            "kind": "ollama",
            "base_url": LOCAL_OLLAMA_BASE_URL,
            "model": "qwen3.5:27b",
            "timeout_seconds": 600,
            "options": {"temperature": 0.1, "num_ctx": 14000},
        },
    },
    "home_qwen_moe": {
        "label": "Home Ollama - Qwen 3.5 MoE",
        "note": "Uses the installed Ollama tag qwen3.5:35b-a3b, which appears to correspond to your Qwen 3.5 A3B model.",
        "settings": {
            "kind": "ollama",
            "base_url": LOCAL_OLLAMA_BASE_URL,
            "model": "qwen3.5:35b-a3b",
            "timeout_seconds": 750,
            "options": {"temperature": 0.1, "num_ctx": 16000},
        },
    },
    "home_llama70": {
        "label": "Home Ollama - Llama 3.3 70B",
        "note": "Slowest local option, but useful when you want a second opinion from the 70B model.",
        "settings": {
            "kind": "ollama",
            "base_url": LOCAL_OLLAMA_BASE_URL,
            "model": "llama3.3:latest",
            "timeout_seconds": 900,
            "options": {"temperature": 0.1, "num_ctx": 12000},
        },
    },
    "openai_gpt41": {
        "label": "OpenAI API - GPT-4.1",
        "note": "OpenAI-compatible API path for when you are ready to use the business/API workflow.",
        "settings": {
            "kind": "openai_compatible",
            "base_url": "https://api.openai.com",
            "model": "gpt-4.1",
            "api_key_env": "OPENAI_API_KEY",
            "timeout_seconds": 120,
            "options": {"temperature": 0.1, "max_tokens": 3000},
        },
    },
    "anthropic_sonnet": {
        "label": "Anthropic API - Claude Sonnet",
        "note": "Anthropic API path for when you want to compare results against Claude.",
        "settings": {
            "kind": "anthropic",
            "base_url": "https://api.anthropic.com",
            "model": "claude-sonnet-4-0",
            "api_key_env": "ANTHROPIC_API_KEY",
            "timeout_seconds": 120,
            "options": {"temperature": 0.1, "max_tokens": 3000},
        },
    },
    "mock": {
        "label": "Mock Provider",
        "note": "No live model call. Useful for tests and dry runs.",
        "settings": {
            "kind": "mock",
            "model": "mock-imaging-provider",
            "timeout_seconds": 30,
            "options": {},
        },
    },
}

_PROVIDER_PRESET_ALIASES = {
    "home_qwen32_a3b": "home_qwen_moe",
    "home_qwen35_a3b": "home_qwen_moe",
    "openai": "openai_gpt41",
    "anthropic": "anthropic_sonnet",
}


@dataclass
class CaseSettings:
    case_id: str
    accident_date: str
    client_name: str = ""
    jurisdiction: str = ""

    def validate(self) -> None:
        date.fromisoformat(self.accident_date)
        if not self.case_id.strip():
            raise ValueError("case.case_id is required")


@dataclass
class InputSettings:
    pdf_path: str
    ocr_mode: str = "auto"


@dataclass
class ProviderSettings:
    kind: str
    model: str
    base_url: str = ""
    api_key_env: str = ""
    timeout_seconds: int = 600
    options: dict[str, Any] = field(default_factory=dict)


@dataclass
class OutputSettings:
    directory: str = "./outputs"


@dataclass
class ImagingSettings:
    chunk_size: int = 6
    page_padding: int = 1
    keywords: list[str] = field(default_factory=lambda: list(DEFAULT_IMAGING_KEYWORDS))


@dataclass
class ChronologySettings:
    chunk_size: int = 8
    page_overlap: int = 1


@dataclass
class AppConfig:
    case: CaseSettings
    inputs: InputSettings
    provider: ProviderSettings
    outputs: OutputSettings = field(default_factory=OutputSettings)
    imaging: ImagingSettings = field(default_factory=ImagingSettings)
    chronology: ChronologySettings = field(default_factory=ChronologySettings)
    config_path: Path | None = field(default=None, repr=False, compare=False)

    @classmethod
    def from_dict(cls, data: dict[str, Any], config_path: Path | None = None) -> "AppConfig":
        config = cls(
            case=CaseSettings(**data["case"]),
            inputs=InputSettings(**data["inputs"]),
            provider=ProviderSettings(**data["provider"]),
            outputs=OutputSettings(**data.get("outputs", {})),
            imaging=ImagingSettings(**data.get("imaging", {})),
            chronology=ChronologySettings(**data.get("chronology", {})),
            config_path=config_path,
        )
        config.validate()
        return config

    @classmethod
    def load(cls, path: str | Path) -> "AppConfig":
        config_path = Path(path).resolve()
        with config_path.open("r", encoding="utf-8-sig") as handle:
            raw = json.load(handle)
        return cls.from_dict(raw, config_path=config_path)

    def validate(self) -> None:
        self.case.validate()
        if self.provider.kind not in {"ollama", "openai_compatible", "anthropic", "mock"}:
            raise ValueError(f"Unsupported provider kind: {self.provider.kind}")
        if not self.inputs.pdf_path:
            raise ValueError("inputs.pdf_path is required")
        if self.inputs.ocr_mode not in VALID_OCR_MODES:
            raise ValueError(f"inputs.ocr_mode must be one of {sorted(VALID_OCR_MODES)}")
        if self.imaging.chunk_size < 1:
            raise ValueError("imaging.chunk_size must be >= 1")
        if self.imaging.page_padding < 0:
            raise ValueError("imaging.page_padding must be >= 0")
        if self.chronology.chunk_size < 1:
            raise ValueError("chronology.chunk_size must be >= 1")
        if self.chronology.page_overlap < 0:
            raise ValueError("chronology.page_overlap must be >= 0")
        if self.chronology.page_overlap >= self.chronology.chunk_size:
            raise ValueError("chronology.page_overlap must be smaller than chronology.chunk_size")

    def resolve_path(self, raw_path: str) -> Path:
        path = Path(raw_path)
        if path.is_absolute():
            return path
        base = self.config_path.parent if self.config_path else Path.cwd()
        return (base / path).resolve()

    @property
    def pdf_path(self) -> Path:
        return self.resolve_path(self.inputs.pdf_path)

    @property
    def output_dir(self) -> Path:
        return self.resolve_path(self.outputs.directory)

    def to_dict(self) -> dict[str, Any]:
        return {
            "case": {
                "case_id": self.case.case_id,
                "client_name": self.case.client_name,
                "accident_date": self.case.accident_date,
                "jurisdiction": self.case.jurisdiction,
            },
            "inputs": {
                "pdf_path": self.inputs.pdf_path,
                "ocr_mode": self.inputs.ocr_mode,
            },
            "provider": {
                "kind": self.provider.kind,
                "model": self.provider.model,
                "base_url": self.provider.base_url,
                "api_key_env": self.provider.api_key_env,
                "timeout_seconds": self.provider.timeout_seconds,
                "options": self.provider.options,
            },
            "outputs": {
                "directory": self.outputs.directory,
            },
            "imaging": {
                "chunk_size": self.imaging.chunk_size,
                "page_padding": self.imaging.page_padding,
                "keywords": self.imaging.keywords,
            },
            "chronology": {
                "chunk_size": self.chronology.chunk_size,
                "page_overlap": self.chronology.page_overlap,
            },
        }


def resolve_provider_preset_name(name: str) -> str:
    normalized = name.strip()
    if normalized in _PROVIDER_PRESET_DEFINITIONS:
        return normalized
    if normalized in _PROVIDER_PRESET_ALIASES:
        return _PROVIDER_PRESET_ALIASES[normalized]
    raise ValueError(f"Unknown provider preset: {name}")


def list_provider_presets() -> list[dict[str, Any]]:
    presets: list[dict[str, Any]] = []
    for name, definition in _PROVIDER_PRESET_DEFINITIONS.items():
        settings = definition["settings"]
        aliases = sorted(alias for alias, target in _PROVIDER_PRESET_ALIASES.items() if target == name)
        presets.append(
            {
                "name": name,
                "aliases": aliases,
                "label": definition["label"],
                "note": definition["note"],
                "kind": settings["kind"],
                "model": settings["model"],
                "base_url": settings.get("base_url", ""),
                "api_key_env": settings.get("api_key_env", ""),
            }
        )
    return presets


def provider_settings_from_preset(name: str) -> ProviderSettings:
    resolved_name = resolve_provider_preset_name(name)
    definition = _PROVIDER_PRESET_DEFINITIONS[resolved_name]
    settings = dict(definition["settings"])
    settings["options"] = dict(settings.get("options", {}))
    return ProviderSettings(**settings)


def apply_provider_overrides(
    config: AppConfig,
    provider_preset: str | None = None,
    model: str | None = None,
) -> tuple[AppConfig, list[str]]:
    updated_config = config
    notes: list[str] = []

    if provider_preset:
        resolved_name = resolve_provider_preset_name(provider_preset)
        preset_settings = provider_settings_from_preset(resolved_name)
        updated_config = replace(updated_config, provider=preset_settings)
        preset_info = next(item for item in list_provider_presets() if item["name"] == resolved_name)
        if resolved_name != provider_preset:
            notes.append(
                f"Provider preset '{provider_preset}' resolved to '{resolved_name}' ({preset_info['model']})."
            )
        else:
            notes.append(f"Applied provider preset '{resolved_name}' ({preset_info['model']}).")

    if model:
        updated_config = replace(updated_config, provider=replace(updated_config.provider, model=model))
        notes.append(f"Overrode provider model to '{model}'.")

    return updated_config, notes


def build_template_config(
    provider_kind: str = "ollama",
    case_id: str = "new_case",
    accident_date: str = "2023-01-01",
    pdf_path: str = "../medical_record.pdf",
    provider_preset: str | None = None,
) -> AppConfig:
    provider_defaults: dict[str, Any]

    if provider_preset:
        provider = provider_settings_from_preset(provider_preset)
    else:
        if provider_kind == "ollama":
            provider_defaults = {
                "kind": "ollama",
                "base_url": LOCAL_OLLAMA_BASE_URL,
                "model": "qwen3.5:27b",
                "timeout_seconds": 600,
                "options": {"temperature": 0.1, "num_ctx": 14000},
            }
        elif provider_kind == "openai_compatible":
            provider_defaults = {
                "kind": "openai_compatible",
                "base_url": "https://api.openai.com",
                "model": "gpt-4.1",
                "api_key_env": "OPENAI_API_KEY",
                "timeout_seconds": 120,
                "options": {"temperature": 0.1, "max_tokens": 3000},
            }
        elif provider_kind == "anthropic":
            provider_defaults = {
                "kind": "anthropic",
                "base_url": "https://api.anthropic.com",
                "model": "claude-sonnet-4-0",
                "api_key_env": "ANTHROPIC_API_KEY",
                "timeout_seconds": 120,
                "options": {"temperature": 0.1, "max_tokens": 3000},
            }
        elif provider_kind == "mock":
            provider_defaults = {
                "kind": "mock",
                "model": "mock-imaging-provider",
                "timeout_seconds": 30,
                "options": {},
            }
        else:
            raise ValueError(f"Unsupported template provider kind: {provider_kind}")
        provider = ProviderSettings(**provider_defaults)

    return AppConfig(
        case=CaseSettings(case_id=case_id, accident_date=accident_date),
        inputs=InputSettings(pdf_path=pdf_path),
        provider=provider,
        outputs=OutputSettings(),
        imaging=ImagingSettings(),
        chronology=ChronologySettings(),
    )

