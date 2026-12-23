"""Tools for files that are attached to tasks and design elements. They only read."""

from __future__ import annotations

import binascii

from hacknplan_mcp.errors import ApiError, InvalidInputError, UnreadableFileError
from hacknplan_mcp.file_reader import Image, read_image, read_text
from hacknplan_mcp.items import ITEM_KINDS, id_of_item, item_label, item_path
from hacknplan_mcp.matching import find_match
from hacknplan_mcp.project import Project
from hacknplan_mcp.rendering import author_and_date
from hacknplan_mcp.schema import integer, string
from hacknplan_mcp.text import format_size, join_parts
from hacknplan_mcp.tools.inputs import TARGET_INPUTS, find_target
from hacknplan_mcp.tools.registry import Tool

MAX_ATTACHMENTS = 200
MAX_FILE_SIZE = 25 * 1024 * 1024
MAX_TEXT_LENGTH = 50_000  # characters per call


@Tool(
    title="Open an attachment",
    areas=("attachments",),
    inputs={
        **TARGET_INPUTS,
        "attachment": string("Name or id. Not needed if there is only one"),
        "start": integer("Continue a long text at this character"),
    },
)
def read_attachment(
    project: Project,
    task: int | None = None,
    design_element: str | None = None,
    attachment: str | None = None,
    start: int = 0,
) -> str | list[dict]:
    """Open a file that is attached to a task or a design element.

    Shows images and the text of documents: text files, PDF, Word, Excel, PowerPoint and
    OpenDocument. get_tasks and get_design_model list what is attached.
    """
    kind, item = find_target(project, task, design_element)
    project.settings.require_read(ITEM_KINDS[kind].area)
    file = _find_file(project, kind, item, attachment)
    size = _announced_size(file)
    if size > MAX_FILE_SIZE:
        raise UnreadableFileError(
            f"{file['name']} is too large to be opened here ({format_size(size)})."
        )

    data = project.api.download(file["url"], MAX_FILE_SIZE)
    title = f"{file['name']} ({format_size(len(data))})"
    text = read_text(data)
    if text is not None:
        return _text_page(title, text, start)

    image, note = _open_image(project, file, data)
    return [
        {"type": "text", "text": join_parts(title, note, separator=": ")},
        {
            "type": "image",
            "data": binascii.b2a_base64(image.data, newline=False).decode(),
            "mimeType": image.mime_type,
        },
    ]


def read_attachments(project: Project, kind: str, item_id: int) -> list[dict]:
    """Return what is attached to an item, without the contents."""
    path = item_path(project, kind, item_id, "attachments")
    return list(project.api.iterate_list(path, MAX_ATTACHMENTS))


def describe_attachments(project: Project, kind: str, item_id: int) -> list[str]:
    """List the attached files, unless config.ini hides them."""
    if not project.settings.can_read("attachments"):
        return []
    lines = []
    for attachment in read_attachments(project, kind, item_id):
        details = join_parts(
            f"id {attachment['attachmentId']}",
            format_size(_announced_size(attachment["file"])),
            author_and_date(attachment),
            separator=", ",
        )
        lines.append(f"- {attachment['file']['name']} ({details})")
    return lines


def _announced_size(file: dict) -> int:
    """Return the size of a file in bytes. Hack'n'Plan only gives it in whole KB."""
    return (file.get("size") or 0) * 1024


def _find_file(project: Project, kind: str, item: dict, wanted: str | None) -> dict:
    """Find an attached file by its name or id."""
    attachments = read_attachments(project, kind, id_of_item(kind, item))
    if not attachments:
        raise InvalidInputError(f"Nothing is attached to {item_label(kind, item)}.")
    files = {entry["attachmentId"]: entry["file"] for entry in attachments}
    names = [(attachment_id, file["name"]) for attachment_id, file in files.items()]
    if wanted is None and len(files) == 1:
        return attachments[0]["file"]
    if wanted is None:
        options = ", ".join(f"{name} (id {file_id})" for file_id, name in names)
        raise InvalidInputError(f"Which attachment? Available: {options}.")
    return files[find_match("attachment", names, wanted)]


def _text_page(title: str, text: str, start: int) -> str:
    """Return as much of a text as fits into one answer."""
    end = start + MAX_TEXT_LENGTH
    if len(text) <= MAX_TEXT_LENGTH:
        return f"{title}:\n{text}"
    page = f"{title}, characters {start} to {min(end, len(text))} of {len(text)}:\n"
    page += text[start:end]
    if end < len(text):
        page += f"\n[Continue with start={end}]"
    return page


def _open_image(project: Project, file: dict, data: bytes) -> tuple[Image, str]:
    """Return an image and a note about it.

    If the original can't be shown, the preview from Hack'n'Plan is better than nothing.
    """
    max_bytes = project.settings.largest_image_kb * 1024
    try:
        return read_image(data, max_bytes), ""
    except UnreadableFileError as error:
        if not file.get("thumbUrl"):
            raise
        try:
            preview = project.api.download(file["thumbUrl"], MAX_FILE_SIZE)
            return read_image(preview, max_bytes), f"only a small preview. {error}"
        except (ApiError, UnreadableFileError):
            raise error from None
