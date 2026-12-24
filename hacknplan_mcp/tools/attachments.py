"""Tools for files that are attached to tasks and design elements."""

from __future__ import annotations

import binascii

from hacknplan_mcp.changes import ChangeSet
from hacknplan_mcp.errors import ApiError, InvalidInputError, UnreadableFileError
from hacknplan_mcp.file_reader import Image, read_image, read_text
from hacknplan_mcp.items import id_of_item, item_label, item_path, read_item
from hacknplan_mcp.matching import find_match
from hacknplan_mcp.permissions import area_of_part
from hacknplan_mcp.project import Project
from hacknplan_mcp.rendering import author_and_date
from hacknplan_mcp.schema import integer, string
from hacknplan_mcp.text import format_size, join_parts, text_page
from hacknplan_mcp.tools.inputs import TARGET_INPUTS, find_target
from hacknplan_mcp.tools.registry import Tool
from hacknplan_mcp.undo import restore_value, undoes

MAX_ATTACHMENTS = 200
MAX_FILE_SIZE = 25 * 1024 * 1024


@Tool(
    title="Open an attachment",
    areas=("tasks.attachments", "design_model.attachments"),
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
    kind, item = find_target(project, task, design_element, "attachments")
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
        return text_page(title, text, start)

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


@Tool(
    title="Choose a card picture",
    access="write",
    areas=("tasks.tasks",),
    inputs={
        "task": integer("Task number"),
        "attachment": string("Name or id of an attached image, '' for no picture"),
    },
    required=("task",),
)
def set_card_picture(project: Project, task: int, attachment: str = "") -> str:
    """Show an attached image on the card of a task, or take the picture off."""
    project.settings.require_read("tasks.attachments")
    item = read_item(project, "task", task)
    attachments = read_attachments(project, "task", task)
    old_id = _card_picture_of(attachments)
    new_id = None
    if attachment.strip():
        images = [
            (entry["attachmentId"], entry["file"]["name"])
            for entry in attachments
            if entry["file"].get("isImage")
        ]
        new_id = find_match("attached image", images, attachment)
    if new_id == old_id:
        return f"The card of {item_label('task', item)} looks like this already."
    with ChangeSet(project) as change:
        _change_card_picture(project, task, old_id, new_id)
        note = "card picture chosen" if new_id else "card picture taken off"
        undo_step = {"card_picture": task, "old": old_id, "new": new_id}
        change.record_note("task", item, note, undo_step)
    return change.report(f"{item_label('task', item)}: {note}")


def _card_picture_of(attachments: list[dict]) -> int | None:
    """Return the id of the attachment that is shown on the card."""
    for attachment in attachments:
        if attachment.get("isCardPicture"):
            return attachment["attachmentId"]
    return None


def _change_card_picture(
    project: Project, task_id: int, old_id: int | None, new_id: int | None
) -> None:
    """Choose another picture. The same request chooses one and takes it off again."""
    path = item_path(project, "task", task_id, "attachments")
    project.api.put(f"{path}/{new_id or old_id}", None)
    if _card_picture_of(read_attachments(project, "task", task_id)) != new_id:
        raise ApiError("Hack'n'Plan didn't change the card picture.")


@undoes("card_picture")
def _restore_card_picture(project: Project, step: dict, text: str) -> str:
    """Show the old picture again."""
    task_id = step["card_picture"]
    current_id = _card_picture_of(read_attachments(project, "task", task_id))
    return restore_value(
        current_id,
        step,
        lambda old_id: _change_card_picture(project, task_id, current_id, old_id),
        text,
    )


def describe_attachments(project: Project, kind: str, item_id: int) -> list[str]:
    """List the attached files, unless config.ini hides them."""
    if not project.settings.can_read(area_of_part(kind, "attachments")):
        return []
    lines = []
    for attachment in read_attachments(project, kind, item_id):
        details = join_parts(
            f"id {attachment['attachmentId']}",
            format_size(_announced_size(attachment["file"])),
            author_and_date(attachment),
            "card picture" if attachment.get("isCardPicture") else "",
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
