"""The tool that deletes items. restoring.py brings them back.

Whole projects can't be deleted. There is no code for it.
"""

from __future__ import annotations

from hacknplan_mcp.changes import ChangeSet
from hacknplan_mcp.errors import InvalidInputError
from hacknplan_mcp.items import (
    ITEM_KINDS,
    current_fields,
    id_of_item,
    item_label,
    item_path,
    read_item,
)
from hacknplan_mcp.permissions import AREA_OF_KIND, area_of_part
from hacknplan_mcp.project import Project
from hacknplan_mcp.schema import boolean, integer, string
from hacknplan_mcp.text import labeled, nested
from hacknplan_mcp.tools.attachments import read_attachments
from hacknplan_mcp.tools.comments import delete_comment, read_comments, repeat_comment
from hacknplan_mcp.tools.planning import keep_default_board
from hacknplan_mcp.tools.registry import Tool
from hacknplan_mcp.tools.subtasks import subtasks_of
from hacknplan_mcp.tools.task_fields import fields_for_copy
from hacknplan_mcp.tools.task_filter import find_waiting_tasks, tasks_with_tag
from hacknplan_mcp.tools.time_tracking import (
    delete_time_entry,
    read_time_entries,
    repeat_time_entry,
)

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
    areas=(
        "tasks.tasks",
        "planning.boards",
        "planning.milestones",
        "design_model.design_elements",
        "tasks.tags",
        "tasks.comments",
        "design_model.comments",
        "tasks.logged_time",
    ),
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
        if (in_task is None) == (in_design_element is None):
            raise InvalidInputError(
                "Where is the comment? Set either 'in_task' or 'in_design_element'."
            )
        return delete_comment(project, in_task, in_design_element, item_id)
    if kind == "time_entry":
        if in_task is None:
            raise InvalidInputError("In which task is the time entry? Set 'in_task'.")
        project.settings.require_delete("tasks.logged_time")
        return delete_time_entry(project, in_task, item_id)
    kind = kind.replace("_", " ")
    project.settings.require_delete(AREA_OF_KIND[kind])
    item = read_item(project, kind, item_id)
    _check_is_empty(project, kind, item)
    files = _attached_files(project, kind, item)
    if files and not lose_attachments:
        if not project.settings.can_read(area_of_part(kind, "attachments")):
            files = [f"{len(files)} (config.ini hides their names)"]
        raise InvalidInputError(
            f"{item_label(kind, item)} has attached files that can't be restored: "
            f"{', '.join(files)}. Ask the user first, then repeat this with "
            "lose_attachments."
        )

    snapshot = {**_take_snapshot(project, kind, item), "lost_files": files}
    text = f"Deleted {item_label(kind, item)}{_describe_contents(snapshot)}"
    with ChangeSet(project) as change:
        with keep_default_board(project, is_needed=kind == "board"):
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
        board_ids = [board["boardId"] for board in project.boards_of(item_id)]
        names = ", ".join(project.name_of("board", key) for key in board_ids)
        return labeled(f"{item['name']} still has boards: ", names)
    if kind == "design element":
        parent_ids = {element.parent_id for element in project.design_elements()}
        if item_id in parent_ids:
            return f"{item['name']} contains other design elements"
    if kind in TASK_FILTERS and any(project.tasks(1, **{TASK_FILTERS[kind]: item_id})):
        return f"{item_label(kind, item)} still has tasks"
    return ""


def _attached_files(project: Project, kind: str, item: dict) -> list[str]:
    """Return the names of all attached files. They would be lost with the item."""
    if kind not in ("task", "design element"):
        return []
    attachments = read_attachments(project, kind, id_of_item(kind, item))
    return [attachment["file"]["name"] for attachment in attachments]


def _take_snapshot(project: Project, kind: str, item: dict) -> dict:
    """Collect everything that is needed to create an item again."""
    item_id = id_of_item(kind, item)
    fields = current_fields(project, kind, item)
    snapshot: dict = {"deleted_item": kind, "id": item_id, "fields": fields}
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
        "waiting_tasks": [
            waiting_task["workItemId"]
            for waiting_task in find_waiting_tasks(project, [task_id])[0][task_id]
        ],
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
