"""The tool that attaches new files to tasks and design elements.

It's only offered if config.ini has 'attachments = write' in one of its groups. The
content always comes from the AI. There is no way to name a file or an internet address
that the server should read, because then somebody could trick the AI into passing on
what isn't public.
"""

from __future__ import annotations

import binascii
import re

from hacknplan_mcp.changes import ChangeSet
from hacknplan_mcp.errors import InvalidInputError
from hacknplan_mcp.items import id_of_item, item_label, item_path
from hacknplan_mcp.permissions import area_of_part
from hacknplan_mcp.project import Project
from hacknplan_mcp.schema import string
from hacknplan_mcp.text import format_size
from hacknplan_mcp.tools.attachments import read_attachments
from hacknplan_mcp.tools.inputs import TARGET_INPUTS, find_target
from hacknplan_mcp.tools.registry import Tool

# Everything else is refused. Programs and web pages (html, svg) are missing on purpose,
# because they could do harm to the people who open them
TEXT_TYPES = {
    "txt": "text/plain",
    "md": "text/markdown",
    "csv": "text/csv",
    "json": "application/json",
    "yaml": "application/yaml",
}
BINARY_TYPES = {
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "gif": "image/gif",
    "webp": "image/webp",
    "pdf": "application/pdf",
    "wav": "audio/wav",
    "mp3": "audio/mpeg",
    "ogg": "audio/ogg",
}
MAX_NAME_LENGTH = 100
# Neither folders nor what has a meaning in the headers of a request
FORBIDDEN_IN_NAMES = re.compile(r'[\x00-\x1f\x7f/\\:*?"<>|]')


@Tool(
    title="Attach a file",
    access="write",
    areas=("tasks.attachments", "design_model.attachments"),
    inputs={
        **TARGET_INPUTS,
        "name": string("File name with its ending, like 'notes.md'"),
        "text": string("Content of a text file"),
        "base64": string("Content of an image, PDF or sound, up to about 700 KB"),
    },
    required=("name",),
    only_adds=True,
)
def upload_attachment(
    project: Project,
    name: str,
    task: int | None = None,
    design_element: str | None = None,
    **content: str,
) -> str:
    """Attach a new file to a task or a design element.

    Give its content either as 'text' or as 'base64'.
    """
    kind, item = find_target(project, task, design_element, "attachments")
    project.settings.require_write(area_of_part(kind, "attachments"))
    name, file_type = _checked_name(name)
    data = _read_content(file_type, **content)

    item_id = id_of_item(kind, item)
    path = item_path(project, kind, item_id, "attachments")
    old_ids = {e["attachmentId"] for e in read_attachments(project, kind, item_id)}
    with ChangeSet(project) as change:
        project.api.upload(path, name, file_type, data)
        undo_steps = []
        attachments = read_attachments(project, kind, item_id)
        added = [e for e in attachments if e["attachmentId"] not in old_ids]
        if len(added) == 1:  # otherwise somebody else has attached one just now
            # If the name is taken in this project, Hack'n'Plan adds a number to it
            name = added[0]["file"]["name"]
            address = f"{path}/{added[0]['attachmentId']}"
            undo_steps = [{"call": "DELETE", "path": address}]
        text = f"Attached {name} ({format_size(len(data))}) to {item_label(kind, item)}"
        change.record(f"{kind} {item_id}", text, *undo_steps)
    return change.report(text)


def _checked_name(name: str) -> tuple[str, str]:
    """Return the file name and the type of the file, or refuse it."""
    name = name.strip()
    if FORBIDDEN_IN_NAMES.search(name) or len(name) > MAX_NAME_LENGTH:
        raise InvalidInputError(f"'{name}' can't be used as a file name.")
    stem, _, ending = name.rpartition(".")
    file_types = {**TEXT_TYPES, **BINARY_TYPES}
    if not stem or ending.lower() not in file_types:
        raise InvalidInputError(
            f"The name must end with one of these: {', '.join(file_types)}."
        )
    return name, file_types[ending.lower()]


def _read_content(file_type: str, text: str = "", base64: str = "") -> bytes:
    """Return the content of the new file."""
    if bool(text) == bool(base64):
        raise InvalidInputError("Give the content as 'text' or as 'base64'.")
    if text and file_type not in TEXT_TYPES.values():
        raise InvalidInputError("This type of file needs its content as 'base64'.")
    if text:
        return text.encode()
    encoded = "".join(base64.split())
    if not re.fullmatch(r"[A-Za-z0-9+/]+={0,2}", encoded):
        raise InvalidInputError("'base64' contains something that isn't base64.")
    try:
        return binascii.a2b_base64(encoded)
    except binascii.Error:
        raise InvalidInputError("'base64' is incomplete.") from None
