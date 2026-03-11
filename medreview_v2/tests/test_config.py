from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from medreview_v2.config import (
    AppConfig,
    apply_provider_overrides,
    build_template_config,
    provider_settings_from_preset,
)


class ConfigTests(unittest.TestCase):
    def test_template_builds_for_local_qwen_preset(self) -> None:
        config = build_template_config(provider_preset="home_qwen27", case_id="smith_case")
        self.assertEqual(config.case.case_id, "smith_case")
        self.assertEqual(config.provider.kind, "ollama")
        self.assertEqual(config.provider.model, "qwen3.5:27b")
        self.assertEqual(config.imaging.chunk_size, 6)
        self.assertEqual(config.chronology.chunk_size, 8)
        self.assertEqual(config.inputs.ocr_mode, "auto")

    def test_preset_alias_resolves_to_installed_moe_model(self) -> None:
        settings = provider_settings_from_preset("home_qwen32_a3b")
        self.assertEqual(settings.model, "qwen3.5:35b-a3b")

    def test_apply_provider_overrides_can_swap_model(self) -> None:
        config = build_template_config(provider_preset="home_qwen27")
        updated, notes = apply_provider_overrides(config, provider_preset="home_llama70", model="llama3.3:latest")
        self.assertEqual(updated.provider.kind, "ollama")
        self.assertEqual(updated.provider.model, "llama3.3:latest")
        self.assertTrue(notes)

    def test_load_resolves_relative_pdf_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            config_path = root / "case.json"
            pdf_path = root / "records" / "medical_record.pdf"
            pdf_path.parent.mkdir(parents=True, exist_ok=True)
            pdf_path.write_bytes(b"%PDF-1.4\n")

            data = build_template_config(provider_preset="mock").to_dict()
            data["inputs"]["pdf_path"] = "./records/medical_record.pdf"
            data["inputs"]["ocr_mode"] = "auto"
            with config_path.open("w", encoding="utf-8") as handle:
                json.dump(data, handle)

            loaded = AppConfig.load(config_path)
            self.assertEqual(loaded.pdf_path, pdf_path.resolve())
            self.assertEqual(loaded.inputs.ocr_mode, "auto")


if __name__ == "__main__":
    unittest.main()

