# MedReview V2

This is a new, separate scaffold for a replacement medical-record review system. It is designed to replace the current one-off scripts with one shared project that can:

- run against local Ollama models
- target your home GPU over Tailscale
- switch to API providers later without rewriting the pipelines
- keep page citations and structured outputs front and center
- launch a local browser GUI for drag-and-drop PDF review
- run optional OCR fallback when a PDF is scanned instead of text-searchable

## What is in this scaffold now

- a config-driven case file
- provider abstraction for `ollama`, `openai_compatible`, `anthropic`, and `mock`
- preset-based switching between your preferred home models and the two API paths
- a page-aware PDF loader with `off`, `auto`, and `force` OCR modes
- an imaging analysis pipeline with structured JSON and Markdown outputs
- a chronology and treatment-review pipeline with JSON, Markdown, CSV, and pre/post comparison outputs
- provider healthcheck and preset listing commands
- a local browser GUI with multi-file drag-and-drop upload, folder intake, accident-date entry, workflow tabs, and model selection
- a small test suite using the mock provider plus generated PDF fixtures

## Layout

- `example_case.ollama.json`: example config for local or Tailscale Ollama
- `example_case.openai.json`: example config for OpenAI-compatible API use later
- `example_case.anthropic.json`: example config for Anthropic API use later
- `src/medreview_v2/config.py`: case config plus provider presets
- `src/medreview_v2/pdf_text.py`: PDF text loader with OCR-aware fallback logic
- `src/medreview_v2/ocr.py`: optional Tesseract OCR integration
- `src/medreview_v2/providers/`: model backends
- `src/medreview_v2/pipelines/imaging.py`: imaging-first workflow
- `src/medreview_v2/pipelines/chronology.py`: chronology and treatment-review workflow
- `src/medreview_v2/gui.py`: local browser GUI server
- `src/medreview_v2/web/`: GUI HTML, CSS, and JavaScript
- `src/medreview_v2/cli.py`: command-line entry point
- `tests/`: smoke tests for the scaffold

## Provider choices

Run this to see the preset names:

```powershell
$env:PYTHONPATH = (Resolve-Path '.\src')
& "C:\Program Files\NVIDIA Corporation\ChatRTX\env_nvd_rag\Scripts\python.exe" -m medreview_v2.cli list-presets
```

The recommended preset names are:

- `home_qwen27`: local Ollama using `qwen3.5:27b`
- `home_qwen32_a3b`: alias for your installed MoE tag `qwen3.5:35b-a3b`
- `home_llama70`: local Ollama using `llama3.3:latest`
- `openai_gpt41`: OpenAI-compatible API using `gpt-4.1`
- `anthropic_sonnet`: Anthropic API using `claude-sonnet-4-0`

## GUI quick start

The GUI is a local browser app. It keeps the same private local workflow, but gives you:

- a drag-and-drop PDF area that accepts one or more PDFs and lets you keep appending files to the current case bundle
- an accident-date field
- tabs for `Imaging Review` and `Chronology Review`
- a drop-down menu for your model presets
- an OCR mode selector: `Off`, `Auto`, or `Force OCR`
- an optional model override field
- one-click runs with inline results and saved reports
- automatic bundling, date-based ordering, and labeling of multiple source PDFs with source-file tracking
- a live status panel with elapsed time and a rough ETA while the job runs

Start it with:

```powershell
Set-Location "C:\Users\dan\OneDrive\Desktop\Map-ReduceProject\medreview_v2"
$env:PYTHONPATH = (Resolve-Path '.\src')
& "C:\Program Files\NVIDIA Corporation\ChatRTX\env_nvd_rag\Scripts\python.exe" -m medreview_v2.cli gui
```

If you want to start the server without opening a browser automatically:

```powershell
$env:PYTHONPATH = (Resolve-Path '.\src')
& "C:\Program Files\NVIDIA Corporation\ChatRTX\env_nvd_rag\Scripts\python.exe" -m medreview_v2.cli gui --no-browser
```

The GUI stores uploaded PDFs in `gui_runs/`, merges multiple source PDFs into one combined case bundle when needed, and writes reports into `outputs/`.

You can also start it without PowerShell by double-clicking either `Launch_MedReview_GUI.bat` or `Launch_MedReview_GUI.vbs` in the project folder. The `.vbs` launcher starts it without leaving a terminal window open.

Privacy note: the GUI itself runs on `127.0.0.1` on your current machine. If you choose one of the `home_*` presets, your records go only to your home Ollama server over Tailscale. They only leave your machines if you intentionally choose an API preset.

## OCR notes

- `off`: use embedded PDF text only
- `auto`: OCR only pages that look image-only or low-text
- `force`: keep embedded text and also append OCR text when available
- OCR fallback currently uses an external Tesseract executable if one is installed on the machine
- If Tesseract is not installed, the loader records a note and continues with embedded PDF text instead of failing

## CLI quick start

1. Open a PowerShell window in `medreview_v2`.
2. Edit a config file and point `inputs.pdf_path` at the client's medical-record PDF.
3. Set `inputs.ocr_mode` to `off`, `auto`, or `force` depending on the record.
4. Use the ChatRTX virtual-environment Python that already has `pypdf` installed.
5. Check provider connectivity.
6. Run either the imaging or chronology pipeline.

Example provider check:

```powershell
$env:PYTHONPATH = (Resolve-Path '.\src')
& "C:\Program Files\NVIDIA Corporation\ChatRTX\env_nvd_rag\Scripts\python.exe" -m medreview_v2.cli check-provider --config .\example_case.ollama.json
```

Example imaging run:

```powershell
$env:PYTHONPATH = (Resolve-Path '.\src')
& "C:\Program Files\NVIDIA Corporation\ChatRTX\env_nvd_rag\Scripts\python.exe" -m medreview_v2.cli imaging --config .\example_case.ollama.json
```

Example chronology run:

```powershell
$env:PYTHONPATH = (Resolve-Path '.\src')
& "C:\Program Files\NVIDIA Corporation\ChatRTX\env_nvd_rag\Scripts\python.exe" -m medreview_v2.cli chronology --config .\example_case.ollama.json
```

Example imaging or chronology run using another model without editing the config:

```powershell
$env:PYTHONPATH = (Resolve-Path '.\src')
& "C:\Program Files\NVIDIA Corporation\ChatRTX\env_nvd_rag\Scripts\python.exe" -m medreview_v2.cli imaging --config .\example_case.ollama.json --provider-preset home_qwen32_a3b

& "C:\Program Files\NVIDIA Corporation\ChatRTX\env_nvd_rag\Scripts\python.exe" -m medreview_v2.cli chronology --config .\example_case.ollama.json --provider-preset home_llama70
```

Example API run later:

```powershell
$env:PYTHONPATH = (Resolve-Path '.\src')
& "C:\Program Files\NVIDIA Corporation\ChatRTX\env_nvd_rag\Scripts\python.exe" -m medreview_v2.cli imaging --config .\example_case.ollama.json --provider-preset openai_gpt41

& "C:\Program Files\NVIDIA Corporation\ChatRTX\env_nvd_rag\Scripts\python.exe" -m medreview_v2.cli chronology --config .\example_case.ollama.json --provider-preset anthropic_sonnet
```

## Output shape

The imaging pipeline writes:

- `<case_id>_imaging_report.json`
- `<case_id>_imaging_report.md`

The chronology pipeline writes:

- `<case_id>_chronology_report.json`
- `<case_id>_chronology_report.md`
- `<case_id>_chronology_report.csv`

## Verification

This scaffold was smoke-tested with:

```powershell
$env:PYTHONPATH = (Resolve-Path '.\src')
& "C:\Program Files\NVIDIA Corporation\ChatRTX\env_nvd_rag\Scripts\python.exe" -m unittest discover -s tests -t .
```

## Next build steps

- add saved case profiles so the GUI can reopen frequent matters quickly
- add provider/date/body-part filters inside the chronology view
- add cited attorney Q&A over the indexed case
- add a packaging step so this can be launched like a regular desktop app






