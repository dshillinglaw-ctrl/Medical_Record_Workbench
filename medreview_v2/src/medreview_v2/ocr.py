from __future__ import annotations

from pathlib import Path
import shutil
import subprocess
import tempfile


COMMON_TESSERACT_PATHS = [
    Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe"),
    Path(r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe"),
    Path.home() / r"AppData\Local\Programs\Tesseract-OCR\tesseract.exe",
]


def find_tesseract_executable() -> Path | None:
    on_path = shutil.which("tesseract")
    if on_path:
        return Path(on_path)

    for candidate in COMMON_TESSERACT_PATHS:
        if candidate.exists():
            return candidate
    return None


def tesseract_available() -> bool:
    return find_tesseract_executable() is not None


def ocr_image_bytes(
    image_bytes: bytes,
    image_name: str,
    *,
    language: str = "eng",
    timeout_seconds: int = 120,
) -> str:
    executable = find_tesseract_executable()
    if not executable:
        raise RuntimeError("Tesseract OCR is not installed or was not found on this machine.")

    suffix = Path(image_name).suffix.lower() or ".png"
    with tempfile.TemporaryDirectory() as tmp_dir:
        image_path = Path(tmp_dir) / f"page_image{suffix}"
        image_path.write_bytes(image_bytes)
        command = [
            str(executable),
            str(image_path),
            "stdout",
            "-l",
            language,
            "--psm",
            "6",
        ]
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            check=False,
        )
        if result.returncode != 0:
            stderr = result.stderr.strip() or result.stdout.strip() or "Unknown OCR error"
            raise RuntimeError(stderr)
        return result.stdout.strip()


__all__ = ["find_tesseract_executable", "ocr_image_bytes", "tesseract_available"]
