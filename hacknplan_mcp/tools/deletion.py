"""The tool that deletes items, and what is needed to bring them back.

Whole projects can't be deleted. There is no code for it.
"""

from __future__ import annotations

from collections.abc import Callable

from hacknplan_mcp.changes import ChangeSet
from hacknplan_mcp.errors import ApiError, InvalidInputError
from hacknplan_mcp.items import (
    ITEM_KINDS,
    create_item,
    current_fields,
    id_of_item,
    item_label,
    item_path,
    read_item,
    set_closed,
)
from hacknplan_mcp.project import Project
from hacknplan_mcp.schema import boolean, integer, string
from hacknplan_mcp.stories import keep_own_place
from hacknplan_mcp.text import labeled, nested
from hacknplan_mcp.tools.attachments import read_attachments
from hacknplan_mcp.tools.comments import (
    MAX_COMMENT_LENGTH,
    delete_comment,
    read_comments,
    repeat_comment,
)
from hacknplan_mcp.tools.planning import set_default_board
from hacknplan_mcp.tools.registry import Tool
from hacknplan_mcp.tools.subtasks import subtasks_of
from hacknplan_mcp.tools.task_fields import fields_for_copy
from hacknplan_mcp.tools.task_filter import tasks_with_tag
from hacknplan_mcp.tools.time_tracking import (
    delete_time_entry,
    read_time_entries,
    repeat_time_entry,
)
from hacknplan_mcp.undo import undoes

# How to find the tasks inside of an item. Tags are missing here on purpose, because a
# task doesn't disappear when it loses its tag
TASK_FILTERS = {
    "task": "parentStoryId",
    "board": "boardId",
    "design element": "designElementId",
}


DELETABLE_KINDS = (
    "task",
    "board",
    "milestone",
    "design_element",
    "tag",
    "comment",
    "time_entry",
)


@Tool(
    title="Delete an item",
    access="delete",
    inputs={
        "kind": string(choices=DELETABLE_KINDS),
        "item_id": integer("Task number, or id of the other kinds"),
        "in_task": integer("Where the comment or time entry is"),
        "in_design_element": string("Where the comment is, if it isn't in a task"),
        "lose_attachments": boolean(
            "Attached files can't be restored. Set this only if the user agrees"
        ),
    },
    required=("kind", "item_id"),
)
def delete_item(
    project: Project,
    kind: str,
    item_id: int,
    *,
    in_task: int | None = None,
    in_design_element: str | None = None,
    lose_attachments: bool = False,
) -> str:
    """Delete one task, board, milestone, design element, tag, comment or time entry.

    Use it only when the user clearly asked for it. The item must not contain anything
    else, but a tag may be in use: it disappears from all tasks. undo_change creates the
    item again with a new number, together with its subtasks, comments and logged time,
    and puts a tag back on its tasks.
    """
    if kind == "comment":
        return delete_comment(project, in_task, in_design_element, item_id)
    if kind == "time_entry":
        if in_task is None:
            raise InvalidInputError("In which task is the time entry? Set 'in_task'.")
        project.settings.require_write("tasks")
        return delete_time_entry(project, in_task, item_id)
    kind = kind.replace("_", " ")
    project.settings.require_write(ITEM_KINDS[kind].area)
    item = read_item(project, kind, item_id)
    _check_is_empty(project, kind, item)
    if kind in ("task", "design element") and not lose_attachments:
        _check_has_no_attachments(project, kind, item)

    snapshot = _take_snapshot(project, kind, item)
    text = f"Deleted {item_label(kind, item)}{_describe_contents(snapshot)}"
    with ChangeSet(project) as change:
        path = item_path(project, kind, item_id)
        project.api.delete(path, ITEM_KINDS[kind].deletion_body)
        change.record(f"{kind} {item_id}", text, snapshot)
    project.forget(kind)
    return change.report(text)


def _check_is_empty(project: Project, kind: str, item: dict) -> None:
    """Make sure that nothing else disappears together with the item."""
    contents = _describe_what_is_inside(project, kind, item)
    if contents:
        raise InvalidInputError(f"{contents}. Move or delete them first.")


def _describe_what_is_inside(project: Project, kind: str, item: dict) -> str:
    """Say what an item contains, or return an empty text if it's empty."""
    item_id = id_of_item(kind, item)
    if kind == "milestone":
        names = ", ".join(board["name"] for board in project.boards_of(item_id))
        return labeled(f"{item['name']} still has boards: ", names)
    if kind == "design element":
        parent_ids = {element.parent_id for element in project.design_elements()}
        if item_id in parent_ids:
            return f"{item['name']} contains other design elements"
    if kind in TASK_FILTERS and any(project.tasks(1, **{TASK_FILTERS[kind]: item_id})):
        return f"{item_label(kind, item)} still has tasks"
    return ""


def _check_has_no_attachments(project: Project, kind: str, item: dict) -> None:
    """Stop if files would be lost. The API can't attach them again."""
    attachments = read_attachments(project, kind, id_of_item(kind, item))
    if attachments:
        names = ", ".join(attachment["file"]["name"] for attachment in attachments)
        raise InvalidInputError(
            f"{item_label(kind, item)} has attached files that can't be restored: "
            f"{names}. Ask the user first, then repeat this with lose_attachments."
        )


def _take_snapshot(project: Project, kind: str, item: dict) -> dict:
    """Collect everything that is needed to create an item again."""
    item_id = id_of_item(kind, item)
    fields = current_fields(project, kind, item)
    snapshot: dict = {"deleted_item": kind, "fields": fields}  # see undo.py
    if kind == "task":
        snapshot.update(_take_task_snapshot(project, item))
    elif kind == "tag":
        snapshot["tagged_tasks"] = tasks_with_tag(project, item_id)
    else:
        snapshot["is_closed"] = bool(item.get("closingDate"))
        snapshot["is_default"] = bool(item.get("isDefault"))
    if kind in ("task", "design element"):
        snapshot["comments"] = [
            part
            for comment in read_comments(project, kind, item_id)
            if not comment.get("workLog")  # these come back with the time entry
            for part in repeat_comment(comment)
        ]
    return snapshot


def _take_task_snapshot(project: Project, task: dict) -> dict:
    """Collect what only tasks have: a stage, subtasks and logged time."""
    task_id = task["workItemId"]
    subtasks = subtasks_of(project, task_id).read()
    fields = fields_for_copy(project, task)
    fields["subTasks"] = [subtask["title"] for subtask in subtasks]
    # Their positions, because the new subtasks will have other ids
    finished = [i for i, subtask in enumerate(subtasks) if subtask["isCompleted"]]
    return {
        "fields": fields,
        "stage_id": nested(task, "stage", "stageId"),
        "finished_subtasks": finished,
        "time_entries": [
            repeat_time_entry(entry) for entry in read_time_entries(project, task_id)
        ],
    }


def _describe_contents(snapshot: dict) -> str:
    """Mention what was deleted together with an item: ' (comments: 2)'."""
    counts = {
        "tasks with it": len(snapshot.get("tagged_tasks", [])),
        "subtasks": len(snapshot["fields"].get("subTasks", [])),
        "comments": len(snapshot.get("comments", [])),
        "time entries": len(snapshot.get("time_entries", [])),
    }
    contents = ", ".join(f"{name}: {count}" for name, count in counts.items() if count)
    return f" ({contents})" if contents else ""


class ItemRestorer:
    """Creates a deleted item again.

    Once the item exists, a problem with one of its parts doesn't stop the others.
    Instead, it's mentioned in the answer.
    """

    def __init__(self, project: Project, snapshot: dict) -> None:
        """Remember what has to be restored."""
        self._project = project
        self._kind = snapshot["deleted_item"]
        self._snapshot = snapshot
        self._problems: list[str] = []

    def restore(self) -> str:
        """Create the item with all of its parts and say what happened."""
        project = self._project
        kind = self._kind
        item = create_item(project, kind, self._snapshot["fields"])
        item_id = id_of_item(kind, item)
        path = item_path(project, kind, item_id)

        fields = self._snapshot["fields"]
        self._try("the board", keep_own_place, project, kind, item, fields)
        if self._snapshot.get("stage_id"):
            stage = {"stageId": self._snapshot["stage_id"]}
            self._try("the stage", project.api.patch, path, stage)
        if self._snapshot.get("finished_subtasks"):
            self._try("the state of the subtasks", self._check_subtasks, item_id)
        for entry in self._snapshot.get("time_entries", []):
            self._try("a time entry", project.api.post, f"{path}/worklogs", entry)
        for comment in self._snapshot.get("comments", []):
            self._try("a comment", self._add_comment, path, comment)
        for task_id in self._snapshot.get("tagged_tasks", []):
            tag_list = item_path(project, "task", task_id, "tags")
            self._try(f"task #{task_id}", project.api.post, tag_list, item["tagId"])
        if self._snapshot.get("is_closed"):
            self._try("the status", set_closed, project, kind, item, True)
        if self._snapshot.get("is_default"):
            self._try("the default board", set_default_board, project, item["boardId"])

        result = f"Created again as {item_label(kind, item)}"
        if self._problems:
            result += f". Not restored: {'; '.join(self._problems)}"
        return result

    def _try(self, part: str, restore: Callable, *arguments: object) -> None:
        """Restore one part and remember if it didn't work."""
        try:
            restore(*arguments)
        except ApiError as error:
            self._problems.append(f"{part} ({error})")

    def _check_subtasks(self, task_id: int) -> None:
        """Check off the subtasks that were already done."""
        subtasks = subtasks_of(self._project, task_id)
        ids = [subtask["subTaskId"] for subtask in subtasks.read()]
        for position in self._snapshot["finished_subtasks"]:
            subtasks.set_field(ids[position], "isCompleted", True)

    def _add_comment(self, path: str, comment: str) -> None:
        """Write a comment again. Before 1.7.0, one text could be too long for one."""
        for start in range(0, len(comment), MAX_COMMENT_LENGTH):
            part = comment[start : start + MAX_COMMENT_LENGTH]
            self._project.api.post(f"{path}/comments", part)


@undoes("deleted_item")
def _restore_item(project: Project, step: dict, _text: str) -> str:
    """Create a deleted item again."""
    return ItemRestorer(project, step).restore()
