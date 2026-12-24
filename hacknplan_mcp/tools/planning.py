"""Tools that create and change boards and milestones."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from hacknplan_mcp.changes import ChangeSet
from hacknplan_mcp.errors import InvalidInputError
from hacknplan_mcp.items import id_of_item, item_label, read_item, set_closed
from hacknplan_mcp.project import Project
from hacknplan_mcp.schema import boolean, string
from hacknplan_mcp.text import summarize_changes
from hacknplan_mcp.tools.inputs import (
    DETAIL_INPUTS,
    check_name_is_free,
    translate_details,
)
from hacknplan_mcp.tools.leftovers import Leftovers, open_tasks_of
from hacknplan_mcp.tools.registry import Tool
from hacknplan_mcp.undo import restore_value, undoes

STATUS_INPUT = string(choices=("open", "closed"))


@Tool(
    title="Create or change a board",
    access="write",
    areas=("planning.boards",),
    inputs={
        "board": string("Existing board, name or id"),
        **DETAIL_INPUTS,
        "milestone": string(),
        "info": string("General info of the board, Markdown"),
        "status": STATUS_INPUT,
        "move_open_tasks_to": string("When closing: another board or 'backlog'"),
        "default": boolean("Make it the project's default board, or stop that"),
    },
)
def save_board(
    project: Project,
    board: str = "",
    status: str | None = None,
    move_open_tasks_to: str = "",
    default: bool | None = None,
    **details: str,
) -> str:
    """Create a board, or change one if you name an existing 'board'.

    An empty text ('') empties a field. A board with open tasks can only be closed if
    you say where they should go. Tasks that are done stay on the board.
    """
    fields = translate_details("board", details)
    if "milestone" in details:
        name = details["milestone"].strip()
        fields["milestoneId"] = project.id_of("milestone", name) if name else None
    item = _find_item(project, "board", board, fields)
    leftovers = _plan_closing(project, item, status, move_open_tasks_to)
    with ChangeSet(project) as change:
        move_notes = leftovers.move(change) if leftovers else []
        item, notes = _save_item(change, "board", item, fields, status)
        notes = move_notes + notes
        if default is not None:
            notes += _set_default(change, item, default)
    return change.report(_describe_result("board", item, notes))


@Tool(
    title="Create or change a milestone",
    access="write",
    areas=("planning.milestones",),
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
    item = _find_item(project, "milestone", milestone, fields)
    if _is_closing(item, status):
        _check_nothing_is_open(project, "milestone", item)
    with ChangeSet(project) as change:
        item, notes = _save_item(change, "milestone", item, fields, status)
    return change.report(_describe_result("milestone", item, notes))


def _find_item(project: Project, kind: str, wanted: str, fields: dict) -> dict:
    """Return the item that should change, or an empty one if it has to be created."""
    if wanted.strip():
        return read_item(project, kind, project.id_of(kind, wanted))
    if "name" not in fields:
        raise InvalidInputError(
            f"Give a 'name' to create a {kind}, or name an existing '{kind}'."
        )
    existing_names = [entry["name"] for entry in project.entries(kind)]
    check_name_is_free(kind, fields["name"], existing_names)
    return {}


def _is_closing(item: dict, status: str | None) -> bool:
    """Return whether an existing item is open now and should be closed."""
    return bool(item) and status == "closed" and not item.get("closingDate")


def _plan_closing(
    project: Project, board: dict, status: str | None, destination: str
) -> Leftovers | None:
    """Find the open tasks that have to leave a board before it can be closed."""
    is_closing = _is_closing(board, status)
    if is_closing and not destination:
        _check_nothing_is_open(project, "board", board)
    if not destination:
        return None
    if not is_closing:
        raise InvalidInputError(
            "'move_open_tasks_to' is for closing an open board. To move tasks without "
            "closing it, use update_tasks."
        )
    project.settings.require_write("tasks.tasks")
    return Leftovers(project, board, destination)


def _check_nothing_is_open(project: Project, kind: str, item: dict) -> None:
    """Make sure that no open tasks or boards get lost when their container closes."""
    item_id = id_of_item(kind, item)
    if kind == "board":
        contents = "tasks"
        advice = "Close them, or say with 'move_open_tasks_to' where they should go."
        open_tasks = open_tasks_of(project, item_id)
        open_items = [f"#{task['workItemId']}" for task in open_tasks]
    else:
        contents = "boards"
        advice = "Close them or move them somewhere else first."
        boards = project.boards_of(item_id)
        open_items = [
            project.name_of("board", board["boardId"])
            for board in boards
            if not board.get("closingDate")
        ]
    if open_items:
        raise InvalidInputError(
            f"{item['name']} still has open {contents}: {', '.join(open_items[:50])}. "
            f"{advice}"
        )


def _save_item(
    change: ChangeSet, kind: str, item: dict, fields: dict, status: str | None
) -> tuple[dict, list[str]]:
    """Create or change a board or milestone. Return it and what is different now."""
    if not item:
        item = change.create(kind, fields)
        notes = ["created"]
    else:
        notes = change.update(kind, item, fields)

    is_closed = bool(item.get("closingDate"))
    should_be_closed = status == "closed"
    if status is not None and should_be_closed != is_closed:
        set_closed(change.project, kind, item, should_be_closed)
        note = "closed" if should_be_closed else "reopened"
        item_id = id_of_item(kind, item)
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
    old_id = project.default_board_id()
    if should_be_default == (old_id == board_id):
        return []
    new_id = board_id if should_be_default else None
    set_default_board(project, new_id)
    note = "now the default board" if should_be_default else "not the default board"
    undo_step = {"default_board": project.id, "old": old_id, "new": new_id}
    change.record_note("board", board, note, undo_step)
    return [note]


def set_default_board(project: Project, board_id: int | None) -> None:
    """Choose the default board of a project, or none."""
    path = f"{project.path}/boards/default"
    if board_id is None:
        project.api.delete(path)
    else:
        project.api.post(path, board_id)
    project.forget("board")


@contextmanager
def keep_default_board(project: Project, is_needed: bool = True) -> Iterator[None]:
    """Make sure that deleting a board doesn't change the default board.

    Hack'n'Plan makes the first board of the project the default one then, even if
    another board was deleted.
    """
    if not is_needed:
        yield
        return
    project.forget("board")
    old_id = project.default_board_id()
    yield
    project.forget("board")
    remaining_ids = [board["boardId"] for board in project.entries("board")]
    if old_id in remaining_ids and project.default_board_id() != old_id:
        set_default_board(project, old_id)


def _describe_result(kind: str, item: dict, notes: list[str]) -> str:
    """Say what happened to a board or milestone."""
    title = f"{kind.capitalize()} {item['name']} (id {id_of_item(kind, item)})"
    return summarize_changes(title, notes)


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
