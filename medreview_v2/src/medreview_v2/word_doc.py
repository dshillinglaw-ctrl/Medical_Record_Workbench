from __future__ import annotations

from html import escape
from pathlib import Path
import zipfile


CONTENT_TYPES_XML = """<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>
<Types xmlns=\"http://schemas.openxmlformats.org/package/2006/content-types\">
  <Default Extension=\"rels\" ContentType=\"application/vnd.openxmlformats-package.relationships+xml\"/>
  <Default Extension=\"xml\" ContentType=\"application/xml\"/>
  <Override PartName=\"/word/document.xml\" ContentType=\"application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml\"/>
</Types>
"""

RELS_XML = """<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>
<Relationships xmlns=\"http://schemas.openxmlformats.org/package/2006/relationships\">
  <Relationship Id=\"rId1\" Type=\"http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument\" Target=\"word/document.xml\"/>
</Relationships>
"""


def _paragraph_xml(text: str) -> str:
    if not text:
        return "<w:p/>"
    escaped = escape(text)
    preserve = " xml:space=\"preserve\"" if text != text.strip() or "  " in text else ""
    return f"<w:p><w:r><w:t{preserve}>{escaped}</w:t></w:r></w:p>"


def _document_xml(paragraphs: list[str]) -> str:
    body = "".join(_paragraph_xml(item) for item in paragraphs)
    return f"""<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>
<w:document xmlns:w=\"http://schemas.openxmlformats.org/wordprocessingml/2006/main\">
  <w:body>
    {body}
    <w:sectPr>
      <w:pgSz w:w=\"12240\" w:h=\"15840\"/>
      <w:pgMar w:top=\"1440\" w:right=\"1440\" w:bottom=\"1440\" w:left=\"1440\" w:header=\"720\" w:footer=\"720\" w:gutter=\"0\"/>
    </w:sectPr>
  </w:body>
</w:document>
"""


def markdown_to_paragraphs(markdown_text: str) -> list[str]:
    paragraphs: list[str] = []
    for raw_line in markdown_text.splitlines():
        line = raw_line.rstrip()
        if line.startswith("### "):
            paragraphs.append(line[4:])
        elif line.startswith("## "):
            paragraphs.append(line[3:])
        elif line.startswith("# "):
            paragraphs.append(line[2:])
        elif line.startswith("- "):
            paragraphs.append(line[2:])
        else:
            paragraphs.append(line)
    return paragraphs


def write_simple_docx_from_markdown(markdown_text: str, output_path: str | Path) -> Path:
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    document_xml = _document_xml(markdown_to_paragraphs(markdown_text))
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", CONTENT_TYPES_XML)
        archive.writestr("_rels/.rels", RELS_XML)
        archive.writestr("word/document.xml", document_xml)
    return path


__all__ = ["markdown_to_paragraphs", "write_simple_docx_from_markdown"]
