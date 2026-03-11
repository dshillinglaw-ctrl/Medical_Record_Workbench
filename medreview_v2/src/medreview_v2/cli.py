from __future__ import annotations

import argparse
import json
from pathlib import Path

from .config import (
    AppConfig,
    apply_provider_overrides,
    build_template_config,
    list_provider_presets,
)
from .gui import run_gui
from .pipelines.chronology import run_chronology_pipeline
from .pipelines.imaging import run_imaging_pipeline
from .providers.factory import build_provider


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="MedReview V2 command line interface")
    subparsers = parser.add_subparsers(dest="command", required=True)

    presets_parser = subparsers.add_parser("list-presets", help="List recommended provider/model presets")
    presets_parser.add_argument(
        "--json",
        action="store_true",
        help="Print presets as JSON instead of a plain-text list.",
    )

    init_parser = subparsers.add_parser("init-config", help="Write a starter case config")
    init_parser.add_argument("--output", required=True, help="Path to write the config JSON")
    init_parser.add_argument(
        "--provider-preset",
        default="home_qwen27",
        help="Recommended provider preset such as home_qwen27, home_qwen32_a3b, home_llama70, openai_gpt41, or anthropic_sonnet.",
    )
    init_parser.add_argument(
        "--provider-kind",
        choices=["ollama", "openai_compatible", "anthropic", "mock"],
        help="Manual provider kind to use if you are not using a preset.",
    )
    init_parser.add_argument("--case-id", default="new_case")
    init_parser.add_argument("--accident-date", default="2023-01-01")
    init_parser.add_argument("--pdf-path", default="../medical_record.pdf")

    provider_parser = subparsers.add_parser("check-provider", help="Check provider connectivity and model availability")
    provider_parser.add_argument("--config", required=True, help="Path to the case config JSON")
    provider_parser.add_argument(
        "--provider-preset",
        help="Temporarily override the config with a preset such as home_qwen27, home_qwen32_a3b, home_llama70, openai_gpt41, or anthropic_sonnet.",
    )
    provider_parser.add_argument(
        "--model",
        help="Temporarily override the model name after any preset is applied.",
    )

    imaging_parser = subparsers.add_parser("imaging", help="Run the imaging review pipeline")
    imaging_parser.add_argument("--config", required=True, help="Path to the case config JSON")
    imaging_parser.add_argument(
        "--provider-preset",
        help="Temporarily override the config with a preset such as home_qwen27, home_qwen32_a3b, home_llama70, openai_gpt41, or anthropic_sonnet.",
    )
    imaging_parser.add_argument(
        "--model",
        help="Temporarily override the model name after any preset is applied.",
    )
    imaging_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Use the mock provider instead of calling a live model.",
    )
    imaging_parser.add_argument(
        "--skip-preflight",
        action="store_true",
        help="Skip provider healthcheck before running the pipeline.",
    )

    chronology_parser = subparsers.add_parser("chronology", help="Run the chronology and treatment-review pipeline")
    chronology_parser.add_argument("--config", required=True, help="Path to the case config JSON")
    chronology_parser.add_argument(
        "--provider-preset",
        help="Temporarily override the config with a preset such as home_qwen27, home_qwen32_a3b, home_llama70, openai_gpt41, or anthropic_sonnet.",
    )
    chronology_parser.add_argument(
        "--model",
        help="Temporarily override the model name after any preset is applied.",
    )
    chronology_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Use the mock provider instead of calling a live model.",
    )
    chronology_parser.add_argument(
        "--skip-preflight",
        action="store_true",
        help="Skip provider healthcheck before running the pipeline.",
    )

    gui_parser = subparsers.add_parser("gui", help="Launch the local browser-based GUI")
    gui_parser.add_argument("--host", default="127.0.0.1", help="Host interface to bind. Default: 127.0.0.1")
    gui_parser.add_argument("--port", type=int, default=0, help="Port to bind. Default: 0 for an automatic port.")
    gui_parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Start the server without opening a browser window automatically.",
    )

    return parser


def command_list_presets(args: argparse.Namespace) -> int:
    presets = list_provider_presets()
    if args.json:
        print(json.dumps(presets, indent=2))
        return 0

    for preset in presets:
        aliases = f" | aliases: {', '.join(preset['aliases'])}" if preset["aliases"] else ""
        print(f"{preset['name']}: {preset['label']}")
        print(f"  kind={preset['kind']} model={preset['model']}{aliases}")
        print(f"  note={preset['note']}")
        if preset["api_key_env"]:
            print(f"  api_key_env={preset['api_key_env']}")
        print()
    return 0


def command_init_config(args: argparse.Namespace) -> int:
    config = build_template_config(
        provider_kind=args.provider_kind or "ollama",
        provider_preset=args.provider_preset,
        case_id=args.case_id,
        accident_date=args.accident_date,
        pdf_path=args.pdf_path,
    )
    output_path = Path(args.output).resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as handle:
        json.dump(config.to_dict(), handle, indent=2)
    print(f"Wrote starter config to {output_path}")
    print(f"Provider in config: {config.provider.kind}:{config.provider.model}")
    return 0


def _load_provider(args: argparse.Namespace) -> tuple[AppConfig, object]:
    config = AppConfig.load(args.config)
    config, override_notes = apply_provider_overrides(
        config,
        provider_preset=args.provider_preset,
        model=args.model,
    )
    for note in override_notes:
        print(note)
    provider = build_provider(config.provider, dry_run=getattr(args, "dry_run", False))
    return config, provider


def _preflight_provider(args: argparse.Namespace, provider, model_name: str) -> None:
    if getattr(args, "skip_preflight", False):
        return
    health = provider.healthcheck()
    print(json.dumps(health, indent=2))
    if not health.get("ok"):
        raise RuntimeError("Provider preflight failed. Fix connectivity or credentials before running the pipeline.")
    if health.get("models") and health.get("model_available") is False:
        raise RuntimeError(f"Configured model '{model_name}' is not available on the provider.")


def command_check_provider(args: argparse.Namespace) -> int:
    config, provider = _load_provider(args)
    health = provider.healthcheck()
    print(json.dumps(health, indent=2))
    return 0 if health.get("ok") else 1


def command_imaging(args: argparse.Namespace) -> int:
    config, provider = _load_provider(args)
    _preflight_provider(args, provider, config.provider.model)
    result = run_imaging_pipeline(config, provider)
    print(f"Processed case {result.case_id}")
    print(f"Candidate pages: {result.candidate_pages or 'None'}")
    for note in result.notes:
        print(note)
    return 0


def command_chronology(args: argparse.Namespace) -> int:
    config, provider = _load_provider(args)
    _preflight_provider(args, provider, config.provider.model)
    result = run_chronology_pipeline(config, provider)
    print(f"Processed case {result.case_id}")
    print(f"Encounter count: {len(result.encounters)}")
    for note in result.notes:
        print(note)
    return 0


def command_gui(args: argparse.Namespace) -> int:
    run_gui(host=args.host, port=args.port, open_browser=not args.no_browser)
    return 0


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()

    if args.command == "list-presets":
        return command_list_presets(args)
    if args.command == "init-config":
        return command_init_config(args)
    if args.command == "check-provider":
        return command_check_provider(args)
    if args.command == "imaging":
        return command_imaging(args)
    if args.command == "chronology":
        return command_chronology(args)
    if args.command == "gui":
        return command_gui(args)

    parser.error(f"Unknown command {args.command}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())

