"""Turns attached files into something the AI can read: a text or an image."""

from __future__ import annotations

import codecs
import os
import sys
from collections import namedtuple

from hacknplan_mcp.errors import UnreadableFileError

Image = namedtuple("Image", "data mime_type")

CONVERSION_TIMEOUT = 60  # seconds
EXIT_PILLOW_MISSING = 3  # see image_scaler.py
EXIT_UNREADABLE = 2  # see office_text.py
PACKAGE_FOLDER = os.path.dirname(os.path.abspath(__file__))
IMAGE_SCALER = os.path.join(PACKAGE_FOLDER, "image_scaler.py")

UNICODE_MARKS = {
    codecs.BOM_UTF8: "utf-8-sig",
    codecs.BOM_UTF16_LE: "utf-16",
    codecs.BOM_UTF16_BE: "utf-16",
}
# Bytes that never appear in a text: all control characters except tabs, line breaks,
# form feeds and the one that starts colors in log files
BINARY_BYTES = bytes(set(range(32)) - {9, 10, 12, 13, 27})
BLOCK_SIZE = 64 * 1024  # bytes


def read_text(data: bytes) -> str | None:
    """Return the text of a file, or None if it's something else."""
    if data.startswith(b"%PDF"):
        return _read_pdf(data)
    if data.startswith(b"PK\x03\x04"):
        return _read_office_file(data)

    for mark, encoding in UNICODE_MARKS.items():
        if data.startswith(mark):
            return data.decode(encoding, "replace")
    if _is_binary(data):
        return None
    try:
        return data.decode()
    except UnicodeDecodeError:
        return data.decode("cp1252", "replace")  # what older Windows programs write


def _is_binary(data: bytes) -> bool:
    """Return whether a file has bytes that never appear in a text.

    Images and other binary files have one right at the beginning. So it's enough to
    look at the first block, instead of copying the whole file.
    """
    for start in range(0, len(data), BLOCK_SIZE):
        block = data[start : start + BLOCK_SIZE]
        if len(block.translate(None, BINARY_BYTES)) < len(block):
            return True
    return False


def read_image(data: bytes, max_bytes: int) -> Image:
    """Return an image in a type and size that the AI can see."""
    mime_type = _image_type(data)
    if mime_type and len(data) <= max_bytes:
        return Image(data, mime_type)

    command = [sys.executable, "-I", IMAGE_SCALER, str(max_bytes)]
    exit_code, scaled_image = _run_program(command, data)
    if exit_code == 0:
        return Image(scaled_image, "image/jpeg")
    if exit_code != EXIT_PILLOW_MISSING:
        raise UnreadableFileError("This type of file can't be opened here.")
    if mime_type:
        raise UnreadableFileError(
            "To show an image of this size, the server needs Pillow: "
            "sudo apt install python3-pil"
        )
    raise UnreadableFileError(
        "This type of file can't be opened here. If it's an unusual image type like "
        "TGA or PSD, install Pillow on the server: sudo apt install python3-pil"
    )


def _image_type(data: bytes) -> str | None:
    """Recognize the image types that the AI knows by their first bytes."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def _read_pdf(data: bytes) -> str:
    """Return the text of a PDF file."""
    try:
        exit_code, text = _run_program(["pdftotext", "-enc", "UTF-8", "-", "-"], data)
    except FileNotFoundError:
        raise UnreadableFileError(
            "To open PDF files, the server needs pdftotext: "
            "sudo apt install poppler-utils"
        ) from None
    if exit_code != 0:
        raise UnreadableFileError("This PDF is damaged or protected with a password.")
    if not text.strip():
        raise UnreadableFileError("This PDF contains no text, only images.")
    return text.decode("utf-8", "replace")


def _read_office_file(data: bytes) -> str:
    """Let a program with limits of its own read an Office document."""
    command = [sys.executable, "-E", "-s", "-S", "-m", "hacknplan_mcp.office_text"]
    exit_code, output = _run_program(command, data, os.path.dirname(PACKAGE_FOLDER))
    text = output.decode("utf-8", "replace")
    if exit_code == EXIT_UNREADABLE:
        raise UnreadableFileError(text)
    if exit_code != 0:
        raise UnreadableFileError("This document can't be opened here.")
    return text


def _run_program(
    command: list[str], data: bytes, folder: str | None = None
) -> tuple[int, bytes]:
    """Let another program convert a file. Return its exit code and its output."""
    import subprocess  # loaded late because most sessions never open an attachment

    try:
        result = subprocess.run(
            command,
            input=data,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=CONVERSION_TIMEOUT,
            cwd=folder,
            check=False,
        )
    except subprocess.TimeoutExpired:
        raise UnreadableFileError("It took too long to open this file.") from None
    return result.returncode, result.stdout
