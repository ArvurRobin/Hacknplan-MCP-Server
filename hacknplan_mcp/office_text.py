"""Reads the text of Word, Excel, PowerPoint and OpenDocument files.

All of them are zip archives with XML files inside. The XML is read bit by bit and
forgotten immediately, so that a large document doesn't need much memory.

A document can be made to use up all memory or to keep the reader busy forever. That's
why this is a small program of its own. It limits its own memory, and file_reader.py
stops it if it takes too long:

    python3 -m hacknplan_mcp.office_text < document.docx > document.txt
"""

from __future__ import annotations

import io
import re
import resource
import sys
import zipfile
import zlib
from collections.abc import Iterable, Iterator
from xml.etree import ElementTree
from xml.parsers import expat

from hacknplan_mcp.errors import UnreadableFileError
from hacknplan_mcp.text import format_size

# Only for type checkers. Importing 'typing' would cost memory at every start.
TYPE_CHECKING = False
if TYPE_CHECKING:
    from typing import IO

MAX_MEMORY = 150 * 1024 * 1024  # together with the server it must fit into MemoryMax
MAX_UNPACKED_SIZE = 100 * 1024 * 1024
MAX_TEXT_LENGTH = 1_000_000
MAX_LISTED_FILES = 200
MAX_COLUMNS = 16_384  # the limit of Excel itself, column XFD
CHUNK_SIZE = 16 * 1024

EXIT_UNREADABLE = 2  # the output is an explanation instead of the text

# Names of XML elements in all of the formats, without their namespaces
PARAGRAPHS = ("p", "h")
ROWS = ("tr", "table-row")
CELLS = ("tc", "table-cell")
# After these elements have been read, nobody needs them any more
FORGOTTEN = (*PARAGRAPHS, "si", "row")

# What Python raises for damaged files, depending on where the damage is
DAMAGE = (
    zipfile.BadZipFile,
    zlib.error,
    ElementTree.ParseError,
    expat.ExpatError,
    EOFError,
    LookupError,
    OSError,
    RuntimeError,
    ValueError,
)


def read_office_file(data: bytes) -> str:
    """Return the text of a document, or the list of files if it's an ordinary zip."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            return _join_lines(_read_lines(archive))
    except DAMAGE:
        raise UnreadableFileError(
            "This file is damaged or protected with a password."
        ) from None


def _read_lines(archive: zipfile.ZipFile) -> Iterator[str]:
    """Find out what kind of document it is and read it line by line."""
    names = archive.namelist()
    if "word/document.xml" in names:
        yield from _read_document(archive, "word/document.xml")
    elif "xl/workbook.xml" in names:
        yield from _read_workbook(archive)
    elif "ppt/presentation.xml" in names:
        yield from _read_presentation(archive)
    elif "content.xml" in names:  # LibreOffice and other OpenDocument programs
        yield from _read_document(archive, "content.xml")
    else:
        yield f"A zip archive with {len(names)} files:"
        for entry in archive.infolist()[:MAX_LISTED_FILES]:
            yield f"- {entry.filename} ({format_size(entry.file_size)})"


def _read_document(archive: zipfile.ZipFile, name: str) -> Iterator[str]:
    """Return the text by paragraphs. The cells of a table row share a line."""
    cells: list[str] | None = None  # only used while reading a table row
    for event, tag, element in _read_xml(archive, name):
        if event == "start" and tag in ROWS:
            cells = []
        elif event == "start" and tag in CELLS and cells is not None:
            cells.append("")
        elif event == "end" and tag in PARAGRAPHS:
            text = "".join(element.itertext()).strip()
            if cells:
                cells[-1] = f"{cells[-1]} {text}".strip()
            elif text:
                yield text
        elif event == "end" and tag in ROWS and cells is not None:
            yield from _join_cells(cells)
            cells = None


def _read_presentation(archive: zipfile.ZipFile) -> Iterator[str]:
    """Return the text of all slides in the order of their file names."""
    numbered_slides = []
    for name in archive.namelist():
        match = re.match(r"ppt/slides/slide(\d+)\.xml", name)
        if match:
            numbered_slides.append((int(match[1]), name))
    numbered_slides.sort(key=lambda slide: slide[0])
    for position, (_, name) in enumerate(numbered_slides, start=1):
        yield f"--- Slide {position} ---"
        yield from _read_document(archive, name)


def _read_workbook(archive: zipfile.ZipFile) -> Iterator[str]:
    """Return the cells of all sheets, one row per line."""
    texts = _read_shared_texts(archive)
    sheet_files = _read_sheet_files(archive)
    yield "(Dates are numbers in Excel files: the days since 1899-12-30.)"
    for event, tag, sheet in _read_xml(archive, "xl/workbook.xml"):
        if event == "end" and tag == "sheet":
            yield f"--- Sheet {sheet.get('name')} ---"
            link_id = next(
                value for name, value in sheet.attrib.items() if name.endswith("}id")
            )
            yield from _read_sheet(archive, sheet_files[link_id], texts)


def _read_shared_texts(archive: zipfile.ZipFile) -> list[str]:
    """Return the list in which Excel keeps the texts of all cells."""
    name = "xl/sharedStrings.xml"
    if name not in archive.namelist():
        return []
    return [
        "".join(element.itertext())
        for event, tag, element in _read_xml(archive, name)
        if event == "end" and tag == "si"
    ]


def _read_sheet_files(archive: zipfile.ZipFile) -> dict[str | None, str]:
    """Return where the sheets are stored in the archive, by the id of their link."""
    files = {}
    for event, _, link in _read_xml(archive, "xl/_rels/workbook.xml.rels"):
        if event == "end":
            target = link.get("Target") or ""
            is_absolute = target.startswith("/")
            path = target.lstrip("/") if is_absolute else f"xl/{target}"
            files[link.get("Id")] = path
    return files


def _read_sheet(archive: zipfile.ZipFile, name: str, texts: list[str]) -> Iterator[str]:
    """Return the rows of one sheet. Excel leaves out empty cells, this adds them."""
    for event, tag, row in _read_xml(archive, name):
        if event != "end" or tag != "row":
            continue
        cells: list[str] = []
        for cell in row:
            column = _column_number(cell.get("r") or "")
            if column > MAX_COLUMNS:
                raise ValueError("Excel has no such column.")
            cells += [""] * (column - len(cells) - 1)
            cells.append(_read_cell(cell, texts))
        yield from _join_cells(cells)


def _read_cell(cell: ElementTree.Element, texts: list[str]) -> str:
    """Return what a cell shows. Most texts are stored in a list of their own."""
    if cell.get("t") == "inlineStr":
        return "".join(cell.itertext())
    value = next((part.text or "" for part in cell if part.tag.endswith("}v")), "")
    if cell.get("t") != "s" or not value:
        return value
    number = int(value)
    return texts[number] if 0 <= number < len(texts) else ""


def _join_cells(cells: list[str]) -> Iterator[str]:
    """Return a table row as one line, unless it's empty."""
    if any(cells):
        yield " | ".join(cells).rstrip(" |")


def _column_number(reference: str) -> int:
    """Translate the column of a cell like 'C7' into its number, or return 0."""
    number = 0
    for letter in re.findall(r"^[A-Z]*", reference)[0]:
        number = number * 26 + ord(letter) - ord("A") + 1
    return number


def _read_xml(
    archive: zipfile.ZipFile, name: str
) -> Iterator[tuple[str, str, ElementTree.Element]]:
    """Read an XML file bit by bit. Return event, name without namespace and element."""
    if archive.getinfo(name).file_size > MAX_UNPACKED_SIZE:
        raise UnreadableFileError("This document is too large to be opened here.")
    with archive.open(name) as xml_file:
        _reject_doctype(xml_file)
    parents: list[ElementTree.Element] = []
    with archive.open(name) as xml_file:
        for event, element in ElementTree.iterparse(xml_file, ("start", "end")):
            tag = element.tag.rpartition("}")[2]
            if event == "start":
                yield event, tag, element
                parents.append(element)
                continue
            parents.pop()
            yield event, tag, element
            if tag in FORGOTTEN and parents:
                parents[-1].remove(element)


def _reject_doctype(xml_file: IO[bytes]) -> None:
    """Stop if an XML file has a DOCTYPE.

    Only there can a file define abbreviations that grow to gigabytes when they are
    written out ("billion laughs"). Office programs never write one. The XML parser has
    to look for it: searching for the word would miss other encodings such as UTF-16.
    """
    has_content = False

    def found_doctype(*_details: object) -> None:
        raise UnreadableFileError(
            "This document can't be opened here, because it contains a DOCTYPE. "
            "Harmless documents don't have one."
        )

    def found_content(*_details: object) -> None:
        nonlocal has_content
        has_content = True

    parser = expat.ParserCreate()
    parser.StartDoctypeDeclHandler = found_doctype
    parser.StartElementHandler = found_content
    while not has_content:
        chunk = xml_file.read(CHUNK_SIZE)
        parser.Parse(chunk, not chunk)
        if not chunk:
            return


def _join_lines(lines: Iterable[str]) -> str:
    """Join the lines, but stop at the point where nobody would read on anyway."""
    collected = []
    length = 0
    for line in lines:
        collected.append(line[: MAX_TEXT_LENGTH - length])
        length += len(line) + 1
        if length > MAX_TEXT_LENGTH:
            collected.append("[The rest of this document was left out.]")
            break
    return "\n".join(collected)


def main() -> int:
    """Read a document from the input and write its text to the output."""
    resource.setrlimit(resource.RLIMIT_DATA, (MAX_MEMORY, MAX_MEMORY))
    exit_code = 0
    try:
        text = read_office_file(sys.stdin.buffer.read())
    except UnreadableFileError as error:
        text, exit_code = str(error), EXIT_UNREADABLE
    except MemoryError:
        text = "This document is too large to be opened here."
        exit_code = EXIT_UNREADABLE
    sys.stdout.buffer.write(text.encode("utf-8", "replace"))
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
