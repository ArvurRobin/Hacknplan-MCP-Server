"""Creates deleted items again when a deletion is taken back.

deletion.py has written down what is needed for that, before it deleted an item.
"""

from __future__ import annotations

from collections.abc import Callable

from hacknplan_mcp.errors import ApiError
from hacknplan_mcp.items import (
    create_item,
    id_of_item,
    item_label,
    item_path,
    set_closed,
)
from hacknplan_mcp.project import Project
from hacknplan_mcp.stories import keep_own_place
from hacknplan_mcp.tools.comments import MAX_COMMENT_LENGTH
from hacknplan_mcp.tools.planning import set_default_board
from hacknplan_mcp.tools.subtasks import subtasks_of
from hacknplan_mcp.undo import undoes

# Fields with the id of another item, and what kind of item that is
PLACES = {
    "boardId": "board",
    "milestoneId": "milestone",
    "designElementId": "design element",
}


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
        self._new_ids = project.undo_log.read_new_ids(project.id, snapshot)
        self._problems: list[str] = []

    def restore(self) -> str:
        """Create the item with all of its parts and say what happened."""
        project = self._project
        kind = self._kind
        snapshot = self._snapshot
        fields = self._current_fields()
        # Hack'n'Plan doesn't move a task that waits for others, so these come last
        dependency_ids = fields.pop("dependencyIds", None) or []
        item = create_item(project, kind, fields)
        item_id = id_of_item(kind, item)
        if "id" in snapshot:  # it's missing in the undo log of older versions
            old_item = f"{kind} {snapshot['id']}"
            project.undo_log.remember_new_id(project.id, old_item, item_id)

        self._try("the board", keep_own_place, project, kind, item, fields)
        if kind == "task":
            self._restore_parts_of_task(item_id, dependency_ids)
        for comment in snapshot.get("comments", []):
            path = item_path(project, kind, item_id, "comments")
            self._try("a comment", self._add_comment, path, comment)
        for old_id in snapshot.get("tagged_tasks", []):
            task_id = self._current_id("task", old_id)
            tag_list = item_path(project, "task", task_id, "tags")
            self._try(f"task #{task_id}", project.api.post, tag_list, item_id)
        if snapshot.get("is_closed"):
            self._try("the status", set_closed, project, kind, item, True)
        if snapshot.get("is_default"):
            self._try("the default board", set_default_board, project, item_id)
        if snapshot.get("lost_files"):
            self._problems.append(
                f"attached files ({', '.join(snapshot['lost_files'])})"
            )

        result = f"Created again as {item_label(kind, item)}"
        if self._problems:
            result += f". Not restored: {'; '.join(self._problems)}"
        return result

    def _restore_parts_of_task(self, task_id: int, dependency_ids: list[int]) -> None:
        """Restore what only tasks have: stage, subtasks, logged time, dependencies."""
        post = self._project.api.post
        path = item_path(self._project, "task", task_id)
        if self._snapshot.get("stage_id"):
            stage = {"stageId": self._snapshot["stage_id"]}
            self._try("the stage", self._project.api.patch, path, stage)
        if self._snapshot.get("finished_subtasks"):
            self._try("the state of the subtasks", self._check_subtasks, task_id)
        for entry in self._snapshot.get("time_entries", []):
            self._try("a time entry", post, f"{path}/worklogs", entry)
        for old_id in dependency_ids:
            required_id = self._current_id("task", old_id)
            part = f"the dependency on task #{required_id}"
            self._try(part, post, f"{path}/dependencies", required_id)
        for old_id in self._snapshot.get("waiting_tasks", []):
            waiting_id = self._current_id("task", old_id)
            part = f"the dependency of task #{waiting_id}"
            list_path = item_path(self._project, "task", waiting_id, "dependencies")
            self._try(part, post, list_path, task_id)

    def _current_fields(self) -> dict:
        """Return the fields of the item, with the ids that its places have now."""
        fields = dict(self._snapshot["fields"])
        for field, kind in {**PLACES, "parentId": self._kind}.items():
            if fields.get(field):
                fields[field] = self._current_id(kind, fields[field])
        return fields

    def _current_id(self, kind: str, item_id: int) -> int:
        """Return the id of an item that may have been deleted and created again.

        This can have happened several times, so the new ids are followed in order.
        """
        for old_item, new_id in self._new_ids:
            if old_item == f"{kind} {item_id}":
                item_id = new_id
        return item_id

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
            self._project.api.post(path, part)


@undoes("deleted_item")
def _restore_item(project: Project, step: dict, _text: str) -> str:
    """Create a deleted item again."""
    return ItemRestorer(project, step).restore()
