"""Tools that show what this server has changed, and take it back."""

from __future__ import annotations

import time

from hacknplan_mcp.context import Context
from hacknplan_mcp.errors import InvalidInputError, NotFoundError
from hacknplan_mcp.items import KINDS_IN_SHORT_LISTS
from hacknplan_mcp.permissions import AREA_OF_KIND, areas_of_entry
from hacknplan_mcp.project import Project
from hacknplan_mcp.schema import integer
from hacknplan_mcp.text import nested
from hacknplan_mcp.tools.planning import keep_default_board
from hacknplan_mcp.tools.registry import Tool
from hacknplan_mcp.tools.task_filter import tasks_with_tag
from hacknplan_mcp.undo import take_back
from hacknplan_mcp.undo_log import RecordedChange

SHOWN_STEPS = 5
ONE_DAY = 24 * 60 * 60
MAX_CONTENTS = 200

HIDDEN_STEP = "something that config.ini hides"

# New entries of these lists can only be removed while no task uses them
TASK_FILTERS = {
    "stage": "stageId",
    "category": "categoryId",
    "importance level": "importanceLevelId",
}


@Tool(
    title="List changes",
    needs_project=False,
    inputs={"limit": integer("Default 15", maximum=100)},
)
def list_changes(context: Context, limit: int = 15) -> str:
    """List the latest changes that were made through this server.

    Their numbers are what undo_change needs.
    """
    project_names = {project.id: project.name for project in context.projects()}
    lines: list[str] = []
    for change in reversed(context.undo_log.read_changes()):
        if change.project_id not in project_names or len(lines) == limit:
            continue
        date = time.strftime("%Y-%m-%d %H:%M", time.localtime(change.timestamp))
        undone = " [taken back]" if change.is_undone else ""
        steps = [_visible_text(context, entry) for entry in change.entries]
        steps = list(dict.fromkeys(steps))  # one hint about hidden steps is enough
        if len(steps) > SHOWN_STEPS:
            steps[SHOWN_STEPS:] = [f"and {len(steps) - SHOWN_STEPS} more"]
        lines.append(
            f"Change {change.number}, {date}, {project_names[change.project_id]}"
            f"{undone}: {'; '.join(steps)}"
        )
    return "\n".join(lines) or "This server hasn't changed anything yet."


@Tool(
    title="Take back a change",
    access="write",
    needs_project=False,
    inputs={"change": integer("Number from list_changes")},
)
def undo_change(context: Context, change: int | None = None) -> str:
    """Take back a change that was made through this server.

    Without a number, it's the latest one. What somebody else has changed since then is
    left alone.
    """
    changes = context.undo_log.read_changes()
    chosen = _choose_change(changes, change)
    _load_steps(context, chosen)
    project = _find_project(context, chosen)
    for entry in chosen.entries:
        _check_permission(project, entry)

    # Taking back something new means deleting it, and that has rules of its own
    new_items = [entry for entry in chosen.entries if _is_new_item(entry)]
    reason_to_keep = _reason_to_keep(project, chosen, new_items) if new_items else ""
    if reason_to_keep and len(new_items) == len(chosen.entries):
        raise InvalidInputError(
            f"Change {chosen.number} can't be taken back here, {reason_to_keep}. "
            "The user can delete it in Hack'n'Plan."
        )
    if new_items and not reason_to_keep:
        _check_nothing_happened_since(changes, chosen, new_items)
        _check_nothing_was_added(project, new_items)

    results = []
    try:
        for entry in reversed(chosen.entries):
            if reason_to_keep and entry in new_items:
                results.append(f"Left in place, {reason_to_keep}: {entry['text']}")
            else:
                is_new_board = entry in new_items and entry["item"].startswith("board ")
                with keep_default_board(project, is_needed=is_new_board):
                    results += take_back(project, entry)
    finally:
        context.forget_everything()
    context.undo_log.mark_undone(chosen.number)
    return "\n".join([f"Change {chosen.number} was taken back.", *results])


def _visible_text(context: Context, entry: dict) -> str:
    """Return what a step has changed, unless config.ini hides that by now."""
    is_visible = all(map(context.settings.can_read, entry["areas"]))
    return entry["text"] if is_visible else HIDDEN_STEP


def _choose_change(changes: list[RecordedChange], number: int | None) -> RecordedChange:
    """Return the change with this number, or the latest one."""
    if number is None:
        candidates = [change for change in changes if not change.is_undone]
        problem = "There is nothing to take back."
    else:
        candidates = [change for change in changes if change.number == number]
        problem = f"Change {number} isn't in the log. list_changes shows what is."
    if not candidates:
        raise InvalidInputError(problem)

    chosen = candidates[-1]
    if chosen.is_undone:
        raise InvalidInputError(f"Change {number} was already taken back.")
    return chosen


def _load_steps(context: Context, change: RecordedChange) -> None:
    """Read from the log how this change can be taken back."""
    entries = context.undo_log.read_entries(change.number)
    if not any(entry["steps"] for entry in entries):
        raise InvalidInputError(
            f"Change {change.number} can only be taken back in Hack'n'Plan itself: "
            f"{_visible_text(context, change.entries[0])}"
        )
    change.entries = entries


def _find_project(context: Context, change: RecordedChange) -> Project:
    """Return the project of a change, if the AI may still use it."""
    for project in context.projects():
        if project.id == change.project_id:
            return project
    raise InvalidInputError(
        "That change was made in a project that config.ini doesn't allow any more."
    )


def _check_permission(project: Project, entry: dict) -> None:
    """Make sure that the AI may still change what this step has changed."""
    for area in sorted(areas_of_entry(entry)):
        project.settings.require_write(area)


def _is_new_item(entry: dict) -> bool:
    """Return whether this step has created an item, for example a task or a tag."""
    return any(step.get("deletes") for step in entry["steps"])


def _reason_to_keep(
    project: Project, change: RecordedChange, new_items: list[dict]
) -> str:
    """Return why new items of this change must not be deleted, if there is a reason."""
    kinds = {entry["item"].rpartition(" ")[0] for entry in new_items}
    may_delete = all(project.settings.can_delete(AREA_OF_KIND[kind]) for kind in kinds)
    if not may_delete and not project.settings.removes_new_items:
        return (
            "because deleting is switched off ('remove_new_items = yes' in [undo] in "
            "config.ini allows it)"
        )
    if time.time() - change.timestamp > ONE_DAY:
        return "because it was created more than a day ago and may be in use"
    return ""


def _check_nothing_happened_since(
    changes: list[RecordedChange], chosen: RecordedChange, new_items: list[dict]
) -> None:
    """Newer changes of the same items have to be taken back first."""
    items = {entry["item"] for entry in new_items}
    for change in reversed(changes):
        if change.number <= chosen.number:
            return
        changed_items = {entry["item"] for entry in change.entries}
        if not change.is_undone and changed_items & items:
            raise InvalidInputError(
                f"Change {change.number} changed the same item later. "
                "Take that one back first."
            )


def _check_nothing_was_added(project: Project, new_items: list[dict]) -> None:
    """Protect what others have put into a new story or design element since then.

    Hack'n'Plan deletes stories and design elements together with their contents. New
    boards and milestones are harmless: their contents only lose their place.
    """
    items = {entry["item"] for entry in new_items}
    project.forget("design element")
    for entry in new_items:
        kind, _, item_id = entry["item"].rpartition(" ")
        if kind in KINDS_IN_SHORT_LISTS:
            _check_is_unused(project, kind, int(item_id))
            continue
        added = [
            f"{name} (#{content_id})"
            for content_id, name in _contents(project, kind, int(item_id))
            if f"{kind} {content_id}" not in items
        ]
        if added:
            raise InvalidInputError(
                f"{kind.capitalize()} #{item_id} contains something that was added "
                f"later and would be deleted as well: {', '.join(added)}. Move it "
                "somewhere else first."
            )


def _check_is_unused(project: Project, kind: str, item_id: int) -> None:
    """Protect a new tag, stage, role and so on that is in use by now."""
    users = _users_of(project, kind, item_id)
    if users:
        raise InvalidInputError(
            f"{kind.capitalize()} #{item_id} is used by {', '.join(users[:50])}. "
            "Change that first."
        )


def _users_of(project: Project, kind: str, item_id: int) -> list[str]:
    """Name everything that uses a tag, stage, role and so on."""
    if kind == "role":
        project.forget("members")
        shows_names = project.settings.can_read("members.members")
        return [
            member["user"]["username"] if shows_names else "a member"
            for member in project.members()
            if nested(member, "role", "roleId") == item_id
        ]
    if kind == "design element type":
        name = project.name_of(kind, item_id)
        users = [e.id for e in project.design_elements() if e.type == name]
        return [project.name_of("design element", user) for user in users]
    if kind == "tag":
        numbers = tasks_with_tag(project, item_id)
    else:
        tasks = project.tasks(MAX_CONTENTS, **{TASK_FILTERS[kind]: item_id})
        numbers = [task["workItemId"] for task in tasks]
    return [f"task #{number}" for number in numbers]


def _contents(project: Project, kind: str, item_id: int) -> list[tuple[int, str]]:
    """Return id and name of everything that would be deleted together with an item."""
    if kind == "design element":
        return [
            (element.id, element.name)
            for element in project.design_elements()
            if element.parent_id == item_id
        ]
    if kind == "task":
        try:
            tasks = list(project.tasks(MAX_CONTENTS, parentStoryId=item_id))
        except NotFoundError:  # somebody has deleted the story already
            return []
        return [(task["workItemId"], task["title"]) for task in tasks]
    return []
