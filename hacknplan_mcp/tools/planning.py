"""Tools that create and change boards and milestones."""

from __future__ import annotations

from hacknplan_mcp.changes import ChangeSet
from hacknplan_mcp.errors import InvalidInputError
from hacknplan_mcp.items import ITEM_KINDS, item_label, read_item, set_closed
from hacknplan_mcp.project import Project
from hacknplan_mcp.rendering import is_closed_task
from hacknplan_mcp.schema import boolean, string
from hacknplan_mcp.text import normalize
from hacknplan_mcp.tools.details import DETAIL_INPUTS, translate_details
from hacknplan_mcp.tools.registry import tool
from hacknplan_mcp.tools.task_filter import MAX_SEARCHED_TASKS
from hacknplan_mcp.undo import restore_value, undoes

STATUS_INPUT = string(choices=("open", "closed"))


@tool(
    title="Create or change a board",
    access="write",
    areas=("boards",),
    inputs={
        "board": string("Existing board, name or id"),
        **DETAIL_INPUTS,
        "milestone": string(),
        "status": STATUS_INPUT,
        "default": boolean("Make it the project's default board, or stop that"),
    },
)
def save_board(
    project: Project,
    board: str = "",
    status: str | None = None,
    default: bool | None = None,
    **details: str,
) -> str:
    """Create a board, or change one if you name an existing 'board'.

    An empty text ('') empties a field. To be closed, a board must have no open tasks.
    """
    fields = translate_details("board", details)
    if "milestone" in details:
        milestone = details["milestone"].strip()
        fields["milestoneId"] = (
            project.id_of("milestone", milestone) if milestone else None
        )
    item = _find_item(project, "board", board, fields, status)
    with project.start_change() as change:
        item, notes = _save_item(change, "board", item, fields, status)
        if default is not None:
            notes += _set_default(change, item, default)
    return change.report(_describe_result("board", item, notes))


@tool(
    title="Create or change a milestone",
    access="write",
    areas=("milestones",),
    inputs={
        "milestone": string("Existing milestone, name or id"),
        **DETAIL_INPUTS,
        "status": STATUS_INPUT,
    },
)
def save_milestone(
    project: Project, milestone: str = "", status: str | None = None, **details: str
) -> str:
    """Create a milestone, or change one if you name an existing 'milestone'.

    An empty text ('') empties a field. To be closed, a milestone must have no open
    boards.
    """
    fields = translate_details("milestone", details)
    item = _find_item(project, "milestone", milestone, fields, status)
    with project.start_change() as change:
        item, notes = _save_item(change, "milestone", item, fields, status)
    return change.report(_describe_result("milestone", item, notes))


def _find_item(
    project: Project, kind: str, wanted: str, fields: dict, status: str | None
) -> dict | None:
    """Return the item that should change, or None if a new one should be created.

    This also checks everything that could go wrong, before anything has changed.
    """
    if wanted.strip():
        item = read_item(project, kind, project.id_of(kind, wanted))
        if status == "closed" and not item.get("closingDate"):
            _check_nothing_is_open(project, kind, item)
        return item
    if "name" not in fields:
        raise InvalidInputError(
            f"Give a 'name' to create a {kind}, or name an existing '{kind}'."
        )
    existing_names = [normalize(entry["name"]) for entry in project.entries(kind)]
    if normalize(fields["name"]) in existing_names:
        raise InvalidInputError(
            f"There is already a {kind} called '{fields['name']}'. "
            f"To change it, name it as '{kind}'."
        )
    return None


def _check_nothing_is_open(project: Project, kind: str, item: dict) -> None:
    """Make sure that no open tasks or boards get lost when their container closes."""
    item_id = item[ITEM_KINDS[kind].id_field]
    if kind == "board":
        tasks = project.tasks(MAX_SEARCHED_TASKS, boardId=item_id)
        open_items = [
            f"#{task['workItemId']}" for task in tasks if not is_closed_task(task)
        ]
    else:
        open_items = [
            board["name"]
            for board in project.entries("board")
            if board.get("milestoneId") == item_id and not board.get("closingDate")
        ]
    if open_items:
        contents = "tasks" if kind == "board" else "boards"
        raise InvalidInputError(
            f"{item['name']} still has open {contents}: {', '.join(open_items[:50])}. "
            "Close them or move them somewhere else first."
        )


def _save_item(
    change: ChangeSet, kind: str, item: dict | None, fields: dict, status: str | None
) -> tuple[dict, list[str]]:
    """Create or change a board or milestone. Return it and what is different now."""
    if item is None:
        item = change.create(kind, fields)
        notes = ["created"]
    else:
        notes = change.update(kind, item, fields)

    is_closed = bool(item.get("closingDate"))
    should_be_closed = status == "closed"
    if status is not None and should_be_closed != is_closed:
        set_closed(change.project, kind, item, should_be_closed)
        note = "closed" if should_be_closed else "reopened"
        item_id = item[ITEM_KINDS[kind].id_field]
        change.record(
            f"{kind} {item_id}",
            f"{note.capitalize()} {item_label(kind, item)}",
            {"closed": is_closed, "kind": kind, "id": item_id},
        )
        notes.append(note)
    return item, notes


def _set_default(change: ChangeSet, board: dict, should_be_default: bool) -> list[str]:
    """Make a board the default board, or stop that."""
    project = change.project
    board_id = board["boardId"]
    old_default_id = project.default_board_id()
    if should_be_default == (old_default_id == board_id):
        return []
    new_default_id = board_id if should_be_default else None
    set_default_board(project, new_default_id)
    note = "now the default board" if should_be_default else "not the default board"
    change.record(
        f"board {board_id}",
        f"{item_label('board', board)}: {note}",
        {"default_board": project.id, "old": old_default_id, "new": new_default_id},
    )
    return [note]


def set_default_board(project: Project, board_id: int | None) -> None:
    """Choose the default board of a project, or none."""
    path = f"{project.path}/boards/default"
    if board_id is None:
        project.api.delete(path)
    else:
        project.api.post(path, board_id)
    project.forget("board")


def _describe_result(kind: str, item: dict, notes: list[str]) -> str:
    """Say what happened to a board or milestone."""
    item_id = item[ITEM_KINDS[kind].id_field]
    changes = ", ".join(notes) or "nothing to change"
    return f"{kind.capitalize()} {item['name']} (id {item_id}): {changes}"


@undoes("closed")
def _restore_status(project: Project, step: dict, text: str) -> str:
    """Close a reopened board or milestone, or reopen a closed one."""
    kind = step["kind"]
    item = read_item(project, kind, step["id"])
    should_be_closed = step["closed"]
    if bool(item.get("closingDate")) == should_be_closed:
        return f"Was already taken back: {text}"
    if should_be_closed:
        _check_nothing_is_open(project, kind, item)
    set_closed(project, kind, item, should_be_closed)
    return f"Taken back: {text}"


@undoes("default_board")
def _restore_default_board(project: Project, step: dict, text: str) -> str:
    """Go back to the old default board."""
    project.forget("board")
    return restore_value(
        project.default_board_id(),
        step,
        lambda board_id: set_default_board(project, board_id),
        text,
    )
