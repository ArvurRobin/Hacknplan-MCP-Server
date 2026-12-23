"""Changes the subtasks of a task. This is the part of update_tasks for subtasks."""

from __future__ import annotations

from collections import namedtuple

from hacknplan_mcp.changes import ChangeSet
from hacknplan_mcp.errors import ApiError, InvalidInputError
from hacknplan_mcp.items import item_label, item_path
from hacknplan_mcp.matching import find_match
from hacknplan_mcp.ordering import Position, SortableList, complete_order
from hacknplan_mcp.project import Project
from hacknplan_mcp.schema import array, record, string
from hacknplan_mcp.undo import restore_value, undoes

SUBTASK_INPUTS = {
    "add_subtasks": array(string()),
    "check_subtasks": array(string("Title or id")),
    "uncheck_subtasks": array(string("Title or id")),
    "rename_subtasks": array(
        record(
            {"subtask": string("Title or id"), "title": string("New title")},
            required=("subtask", "title"),
        )
    ),
    "delete_subtasks": array(string("Title or id")),
    "order_subtasks": array(string("Title or id"), "From the top, the others follow"),
}

# A new title for a subtask, or a new state
Edit = namedtuple("Edit", "subtask_id field value")


class SubtaskList(SortableList):
    """The subtasks of one task, as Hack'n'Plan has them."""

    def __init__(self, project: Project, path: str) -> None:
        """Remember where the list is: '/projects/1/workitems/17/subtasks'."""
        self._api = project.api
        self.path = path

    def read(self) -> list[dict]:
        """Return the subtasks in the order in which people see them."""
        subtasks = self._api.get_list(self.path)
        return sorted(subtasks, key=lambda subtask: subtask.get("index") or 0)

    def read_positions(self) -> list[Position]:
        """Return the ids of all subtasks with their indexes."""
        return [
            Position(subtask["subTaskId"], subtask.get("index") or 0)
            for subtask in self.read()
        ]

    def change(self, subtask_id: int, field: str, value: object) -> None:
        """Change the title, the state or the index of a subtask."""
        self._api.patch(f"{self.path}/{subtask_id}", {field: value})

    def move(self, subtask_id: int, index: int) -> None:
        """Give a subtask a new index."""
        self.change(subtask_id, "index", index)

    def add(self, title: str) -> dict:
        """Create a subtask at the end of the list and return it.

        The answer of Hack'n'Plan looks different from what the API reference says, so
        the new subtask is the one that wasn't in the list before.
        """
        old_ids = {subtask["subTaskId"] for subtask in self._api.get_list(self.path)}
        self._api.post(self.path, title)
        for subtask in self._api.get_list(self.path):
            if subtask["subTaskId"] not in old_ids:
                return subtask
        raise ApiError(f"Hack'n'Plan didn't create the subtask '{title}'.")


class SubtaskChanges:
    """Everything that should happen to the subtasks of one task.

    All names are looked up at the beginning, so that a typo is noticed before anything
    has changed.
    """

    def __init__(self, project: Project, task: dict, request: dict) -> None:
        """Look up the subtasks that the request mentions."""
        self._api = project.api
        self._item = f"task {task['workItemId']}"
        self._label = item_label("task", task)
        self._list = subtasks_of(project, task["workItemId"])

        self._subtasks: dict[int, dict] = {}
        if any(request.get(name) for name in SUBTASK_INPUTS):
            self._subtasks = {entry["subTaskId"]: entry for entry in self._list.read()}
        deletions = [self._find(name) for name in request.get("delete_subtasks", [])]
        self._deletions = list(dict.fromkeys(deletions))  # without duplicates
        self._edits = self._plan_edits(request)
        self._new_titles = request.get("add_subtasks", [])
        if not all(title.strip() for title in self._new_titles):
            raise InvalidInputError("A subtask needs a title.")
        self._order = self._plan_order(request.get("order_subtasks", []))

    def apply(self, change: ChangeSet) -> list[str]:
        """Change the subtasks and return in words what is different now."""
        notes = []
        for edit in self._edits:
            notes += self._edit(change, edit)
        for subtask_id in self._deletions:
            notes.append(self._delete(change, subtask_id))
        new_ids = []
        for title in self._new_titles:
            new_ids.append(self._add(change, title))
            notes.append(f"subtask '{title}' added")
        if self._order:
            notes += self._reorder(change, new_ids)
        return notes

    def _find(self, wanted: str) -> int:
        """Find a subtask by its title or id."""
        titles = [(key, subtask["title"]) for key, subtask in self._subtasks.items()]
        return find_match("subtask", titles, wanted)

    def _plan_edits(self, request: dict) -> list[Edit]:
        """Look up which subtasks are renamed, checked or unchecked."""
        edits = [
            Edit(self._find(rename["subtask"]), "title", rename["title"])
            for rename in request.get("rename_subtasks", [])
        ]
        states = {"check_subtasks": True, "uncheck_subtasks": False}
        edits += [
            Edit(self._find(name), "isCompleted", is_done)
            for input_name, is_done in states.items()
            for name in request.get(input_name, [])
        ]
        # There is no point in changing a subtask that gets deleted anyway
        return [edit for edit in edits if edit.subtask_id not in self._deletions]

    def _plan_order(self, wanted: list[str]) -> list[int]:
        """Look up the new order by the titles that the subtasks will have by then.

        New subtasks have no id yet. Until then they are counted: -1, -2 and so on.
        """
        titles = {key: subtask["title"] for key, subtask in self._subtasks.items()}
        for subtask_id in self._deletions:
            del titles[subtask_id]
        for edit in self._edits:
            if edit.field == "title":
                titles[edit.subtask_id] = edit.value
        for count, title in enumerate(self._new_titles, start=1):
            titles[-count] = title
        ids = [find_match("subtask", list(titles.items()), name) for name in wanted]
        return list(dict.fromkeys(ids))

    def _edit(self, change: ChangeSet, edit: Edit) -> list[str]:
        """Rename, check or uncheck a subtask."""
        subtask = self._subtasks[edit.subtask_id]
        old_value = subtask[edit.field]
        if old_value == edit.value:
            return []
        if edit.field == "title":
            note = f"subtask '{old_value}' renamed to '{edit.value}'"
        else:
            note = f"subtask '{subtask['title']}' "
            note += "checked" if edit.value else "unchecked"

        self._list.change(edit.subtask_id, edit.field, edit.value)
        undo_step = {
            "subtask": f"{self._list.path}/{edit.subtask_id}",
            "field": edit.field,
            "old": old_value,
            "new": edit.value,
        }
        change.record(self._item, f"{self._label}: {note}", undo_step)
        subtask[edit.field] = edit.value
        return [note]

    def _delete(self, change: ChangeSet, subtask_id: int) -> str:
        """Delete a subtask, but remember everything about it."""
        position = list(self._subtasks).index(subtask_id)
        subtask = self._subtasks.pop(subtask_id)
        note = f"subtask '{subtask['title']}' deleted"
        self._api.delete(f"{self._list.path}/{subtask_id}")
        undo_step = {
            "deleted_subtask": self._list.path,
            "title": subtask["title"],
            "is_done": subtask["isCompleted"],
            "position": position,
        }
        change.record(self._item, f"{self._label}: {note}", undo_step)
        return note

    def _add(self, change: ChangeSet, title: str) -> int:
        """Add a subtask at the end and return its id."""
        subtask = self._list.add(title)
        subtask_id = subtask["subTaskId"]
        change.record(
            self._item,
            f"{self._label}: subtask '{title}' added",
            {"call": "DELETE", "path": f"{self._list.path}/{subtask_id}"},
        )
        self._subtasks[subtask_id] = subtask
        return subtask_id

    def _reorder(self, change: ChangeSet, new_ids: list[int]) -> list[str]:
        """Bring the subtasks into the new order."""
        old_order = list(self._subtasks)
        # -1 stands for the first new subtask, -2 for the second (see _plan_order)
        real_ids = {-count: new_id for count, new_id in enumerate(new_ids, start=1)}
        wanted = [real_ids.get(entry_id, entry_id) for entry_id in self._order]
        new_order = complete_order(wanted, old_order)
        if new_order == old_order:
            return []
        self._list.reorder(new_order)
        change.record(
            self._item,
            f"{self._label}: subtasks reordered",
            {"subtask_order": self._list.path, "old": old_order, "new": new_order},
        )
        return ["subtasks reordered"]


def subtasks_of(project: Project, task_id: int) -> SubtaskList:
    """Return the list with the subtasks of a task."""
    return SubtaskList(project, f"{item_path(project, 'task', task_id)}/subtasks")


@undoes("subtask")
def _restore_subtask(project: Project, step: dict, text: str) -> str:
    """Put the old title or state of a subtask back."""
    path, field = step["subtask"], step["field"]
    list_path, _, subtask_id = path.rpartition("/")
    for subtask in project.api.get_list(list_path):
        if subtask["subTaskId"] == int(subtask_id):
            return restore_value(
                subtask[field],
                step,
                lambda old_value: project.api.patch(path, {field: old_value}),
                text,
            )
    return f"The subtask doesn't exist any more: {text}"


@undoes("deleted_subtask")
def _recreate_subtask(project: Project, step: dict, text: str) -> str:
    """Create a deleted subtask again and put it in its old place."""
    subtasks = SubtaskList(project, step["deleted_subtask"])
    order = [position.entry_id for position in subtasks.read_positions()]
    subtask_id = subtasks.add(step["title"])["subTaskId"]
    if step["is_done"]:
        subtasks.change(subtask_id, "isCompleted", True)
    order.insert(step["position"], subtask_id)
    subtasks.reorder(order)
    return f"Taken back: {text}"


@undoes("subtask_order")
def _restore_subtask_order(project: Project, step: dict, text: str) -> str:
    """Go back to the old order, unless somebody has changed it since."""
    subtasks = SubtaskList(project, step["subtask_order"])
    return subtasks.restore_order(step, text)
