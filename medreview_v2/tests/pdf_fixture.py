from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw


def _escape_pdf_text(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def write_text_pdf(path: str | Path, pages: list[list[str]]) -> Path:
    output_path = Path(path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    if not pages:
        pages = [["Blank page"]]

    page_object_numbers = [3 + index for index in range(len(pages))]
    font_object_number = 3 + len(pages)
    content_object_numbers = [font_object_number + 1 + index for index in range(len(pages))]

    objects: dict[int, bytes] = {}
    objects[1] = b"<< /Type /Catalog /Pages 2 0 R >>"

    kids = " ".join(f"{number} 0 R" for number in page_object_numbers)
    objects[2] = f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>".encode("utf-8")

    for index, lines in enumerate(pages):
        page_object_number = page_object_numbers[index]
        content_object_number = content_object_numbers[index]
        objects[page_object_number] = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 {font_object_number} 0 R >> >> "
            f"/Contents {content_object_number} 0 R >>"
        ).encode("utf-8")

    objects[font_object_number] = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"

    for index, lines in enumerate(pages):
        text_lines = ["BT", "/F1 12 Tf", "72 720 Td"]
        for line_index, line in enumerate(lines):
            escaped = _escape_pdf_text(line)
            if line_index > 0:
                text_lines.append("0 -16 Td")
            text_lines.append(f"({escaped}) Tj")
        text_lines.append("ET")
        stream = "\n".join(text_lines).encode("utf-8")
        content_object_number = content_object_numbers[index]
        objects[content_object_number] = (
            f"<< /Length {len(stream)} >>\nstream\n".encode("utf-8")
            + stream
            + b"\nendstream"
        )

    chunks: list[bytes] = [b"%PDF-1.4\n"]
    offsets = {0: 0}
    for object_number in range(1, max(objects) + 1):
        offsets[object_number] = sum(len(chunk) for chunk in chunks)
        chunks.append(f"{object_number} 0 obj\n".encode("utf-8"))
        chunks.append(objects[object_number])
        chunks.append(b"\nendobj\n")

    xref_offset = sum(len(chunk) for chunk in chunks)
    chunks.append(f"xref\n0 {max(objects) + 1}\n".encode("utf-8"))
    chunks.append(b"0000000000 65535 f \n")
    for object_number in range(1, max(objects) + 1):
        chunks.append(f"{offsets[object_number]:010d} 00000 n \n".encode("utf-8"))
    chunks.append(
        f"trailer\n<< /Size {max(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_offset}\n%%EOF\n".encode(
            "utf-8"
        )
    )

    output_path.write_bytes(b"".join(chunks))
    return output_path


def write_image_pdf(path: str | Path, lines: list[str]) -> Path:
    output_path = Path(path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    image = Image.new("RGB", (1200, 1600), color="white")
    draw = ImageDraw.Draw(image)
    y = 80
    for line in lines or ["Blank image PDF"]:
        draw.text((80, y), line, fill="black")
        y += 48

    image.save(output_path, "PDF", resolution=150.0)
    return output_path
