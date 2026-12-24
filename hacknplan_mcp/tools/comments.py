"""Comments on tasks and design elements: writing, editing, deleting, listing."""

from __future__ import annotations

from hacknplan_mcp.changes import ChangeSet
from hacknplan_mcp.errors import InvalidInputError
from hacknplan_mcp.items import id_of_item, item_label, item_path
from hacknplan_mcp.permissions import area_of_part
from hacknplan_mcp.project import Project
from hacknplan_mcp.rendering import author_and_date, author_of, signed
from hacknplan_mcp.schema import integer, string
from hacknplan_mcp.tools.inputs import TARGET_INPUTS, find_target
from hacknplan_mcp.tools.registry import Tool
from hacknplan_mcp.undo import restore_value, undoes

MAX_COMMENT_LENGTH = 5000
MAX_COMMENTS = 500
SHOWN_COMMENTS = 30


@Tool(
    title="Write or edit a comment",
    access="write",
    areas=("tasks.comments", "design_model.comments"),
    inputs={
        **TARGET_INPUTS,
        "text": string("Markdown", max_length=MAX_COMMENT_LENGTH),
        "comment": integer("Id of an existing comment, to replace its text"),
    },
    required=("text",),
)
def save_comment(
    project: Project,
    text: str,
    task: int | None = None,
    design_element: str | None = None,
    comment: int | None = None,
) -> str:
    """Comment on a task or a design element, or replace the text of a comment.

    Only comments of the user that owns the API key can be edited.
    """
    kind, item = find_target(project, task, design_element, "comments")
    project.settings.require_write(area_of_part(kind, "comments"))
    label = item_label(kind, item)
    if comment is None:
        with ChangeSet(project) as change:
            comment_id = add_comment(change, kind, item, text)
        return change.report(f"Added comment {comment_id} to {label}")

    item_id = id_of_item(kind, item)
    path = item_path(project, kind, item_id, "comments", comment)
    old_text = _own_comment(project, kind, item, comment)["text"]
    if old_text == text:
        return f"Comment {comment} already has this text."
    with ChangeSet(project) as change:
        project.api.put(path, text)
        note = f"Changed comment {comment} on {label}"
        undo_step = {"comment": path, "old": old_text, "new": text}
        change.record(f"{kind} {item_id}", note, undo_step)
    return change.report(note)


def add_comment(change: ChangeSet, kind: str, item: dict, text: str) -> int:
    """Write a new comment and return its id."""
    project = change.project
    item_id = id_of_item(kind, item)
    path = item_path(project, kind, item_id, "comments")
    comment_id = project.api.post(path, text)["commentId"]
    change.record(
        f"{kind} {item_id}",
        f"Comment {comment_id} added to {item_label(kind, item)}",
        {"call": "DELETE", "path": f"{_deletion_path(path)}/{comment_id}"},
    )
    return comment_id


def delete_comment(
    project: Project, task: int | None, design_element: str | None, comment_id: int
) -> str:
    """Delete a comment. Taking that back writes its text again as a new comment."""
    kind, item = find_target(project, task, design_element, "comments")
    project.settings.require_delete(area_of_part(kind, "comments"))
    comment = _find_comment(project, kind, item, comment_id)
    if comment.get("workLog"):
        raise InvalidInputError(
            f"Comment {comment_id} belongs to logged time. Delete the time entry "
            f"{comment['workLog']['workLogId']} instead."
        )
    item_id = id_of_item(kind, item)
    path = item_path(project, kind, item_id, "comments")
    text = f"Deleted comment {comment_id} from {item_label(kind, item)}"
    undo_steps = [
        {"call": "POST", "path": path, "body": part} for part in repeat_comment(comment)
    ]
    with ChangeSet(project) as change:
        project.api.delete(f"{_deletion_path(path)}/{comment_id}")
        change.record(f"{kind} {item_id}", text, *undo_steps)
    return change.report(text)


def repeat_comment(comment: dict) -> list[str]:
    """Return the text for writing a deleted comment again.

    New comments always belong to the owner of the API key and get today's date. So the
    text mentions who wrote it and when. With that it can be too long for one comment.
    """
    text = signed(comment, comment["text"])
    return [
        text[start : start + MAX_COMMENT_LENGTH]
        for start in range(0, len(text), MAX_COMMENT_LENGTH)
    ]


def _deletion_path(comments_path: str) -> str:
    """Return the address for deleting. The API spells this one without an 's'."""
    return comments_path.replace("/designelements/", "/designelement/")


def read_comments(project: Project, kind: str, item_id: int) -> list[dict]:
    """Return all comments, the oldest one first."""
    path = item_path(project, kind, item_id, "comments")
    comments = project.api.iterate_list(path, MAX_COMMENTS)
    return sorted(comments, key=lambda comment: comment["creationDate"])


def describe_comments(project: Project, kind: str, item_id: int) -> list[str]:
    """List the latest comments with their ids, unless config.ini hides them."""
    if not project.settings.can_read(area_of_part(kind, "comments")):
        return []
    comments = read_comments(project, kind, item_id)
    if not project.settings.can_read("tasks.logged_time"):
        comments = [comment for comment in comments if not comment.get("workLog")]
    lines = [
        f"- {author_and_date(comment)}: {comment['text']} (id {comment['commentId']})"
        for comment in comments[-SHOWN_COMMENTS:]
    ]
    if len(comments) > SHOWN_COMMENTS:
        lines.insert(0, f"(the latest {SHOWN_COMMENTS} of {len(comments)})")
    return lines


def _find_comment(project: Project, kind: str, item: dict, comment_id: int) -> dict:
    """Return one comment of a task or design element."""
    for comment in read_comments(project, kind, id_of_item(kind, item)):
        if comment["commentId"] == comment_id:
            return comment
    raise InvalidInputError(f"{item_label(kind, item)} has no comment {comment_id}.")


def _own_comment(project: Project, kind: str, item: dict, comment_id: int) -> dict:
    """Return a comment that the user may edit."""
    comment = _find_comment(project, kind, item, comment_id)
    author = author_of(comment)
    if author.get("id") != project.current_user_id():
        raise InvalidInputError(
            f"Comment {comment_id} was written by {author.get('username')}, and "
            "Hack'n'Plan only lets the author change it."
        )
    return comment


@undoes("comment")
def _restore_comment(project: Project, step: dict, text: str) -> str:
    """Put the old text of a comment back."""
    list_path, _, comment_id = step["comment"].rpartition("/")
    for comment in project.api.iterate_list(list_path, MAX_COMMENTS):
        if comment["commentId"] == int(comment_id):
            return restore_value(
                comment["text"],
                step,
                lambda old_text: project.api.put(step["comment"], old_text),
                text,
            )
    return f"The comment doesn't exist any more: {text}"
