"""Builds small Office documents for the tests, harmless ones and harmful ones."""

from __future__ import annotations

import io
import zipfile

RELATIONS = (
    '<Relationships><Relationship Id="1" Target="worksheets/a.xml"/></Relationships>'
)
WORKBOOK = '<workbook xmlns="m" xmlns:r="r"><sheets>{}</sheets></workbook>'
SHEET_ENTRY = '<sheet name="Weapons" r:id="1"/>'


def zip_archive(files: dict[str, str | bytes]) -> bytes:
    """Pack files into a zip archive."""
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return output.getvalue()


def word(content: str, before: str = "", encoding: str = "utf-8") -> bytes:
    """Build a Word document. 'before' ends up in front of the first element."""
    xml = f'<?xml version="1.0" encoding="{encoding}"?>{before}'
    xml += f'<w:document xmlns:w="w"><w:body>{content}</w:body></w:document>'
    return zip_archive({"word/document.xml": xml.encode(encoding)})


def excel(rows: str, texts: str = "", sheets: str = SHEET_ENTRY) -> bytes:
    """Build an Excel workbook."""
    return zip_archive(
        {
            "xl/workbook.xml": WORKBOOK.format(sheets),
            "xl/_rels/workbook.xml.rels": RELATIONS,
            "xl/sharedStrings.xml": f'<sst xmlns="m">{texts}</sst>',
            "xl/worksheets/a.xml": (
                f'<worksheet xmlns="m"><sheetData>{rows}</sheetData></worksheet>'
            ),
        }
    )


def paragraph(text: str) -> str:
    """Build a paragraph for a Word document."""
    return f"<w:p><w:r><w:t>{text}</w:t></w:r></w:p>"
