"""Tools that show what this server has changed, and take it back."""

from __future__ import annotations

import time

from hacknplan_mcp.context import Context
from hacknplan_mcp.errors import InvalidInputError, NotFoundError
from hacknplan_mcp.items import ITEM_KINDS
from hacknplan_mcp.project import Project
from hacknplan_mcp.schema import integer
from hacknplan_mcp.tools.registry import tool
from hacknplan_mcp.tools.task_filter import tasks_with_tag
from hacknplan_mcp.undo import take_back
from hacknplan_mcp.undo_log import RecordedChange

SHOWN_STEPS = 5
ONE_DAY = 24 * 60 * 60
MAX_CONTENTS = 200


@tool(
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
    for change in reversed(_sorted_changes(context)):
        if change.project_id not in project_names or len(lines) == limit:
            continue
        date = time.strftime("%Y-%m-%d %H:%M", time.localtime(change.timestamp))
        undone = " [taken back]" if change.is_undone else ""
        steps = [entry["text"] for entry in change.entries]
        if len(steps) > SHOWN_STEPS:
            steps[SHOWN_STEPS:] = [f"and {len(steps) - SHOWN_STEPS} more"]
        lines.append(
            f"Change {change.number}, {date}, {project_names[change.project_id]}"
            f"{undone}: {'; '.join(steps)}"
        )
    return "\n".join(lines) or "This server hasn't changed anything yet."


@tool(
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
    changes = _sorted_changes(context)
    chosen = _choose_change(changes, change)
    project = _find_project(context, chosen)
    for entry in chosen.entries:
        _check_permission(project, entry)

    # Taking back something new means deleting it, and that has rules of its own
    new_items = [entry for entry in chosen.entries if _is_new_item(entry)]
    reason_to_keep = _reason_to_keep(project, chosen) if new_items else ""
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
                results += take_back(project, entry)
    finally:
        context.forget_everything()
    context.undo_log.mark_undone(chosen.number)
    return "\n".join([f"Change {chosen.number} was taken back.", *results])


def _sorted_changes(context: Context) -> list[RecordedChange]:
    """Return everything in the undo log, the oldest change first."""
    changes = context.undo_log.read_changes()
    return [changes[number] for number in sorted(changes)]


def _choose_change(changes: list[RecordedChange], number: int | None) -> RecordedChange:
    """Return the change with this number, or the latest one."""
    if number is None:
        candidates = [change for change in changes if not change.is_undone]
        if not candidates:
            raise InvalidInputError("There is nothing to take back.")
    else:
        candidates = [change for change in changes if change.number == number]
        if not candidates:
            raise InvalidInputError(
                f"Change {number} isn't in the log. list_changes shows what is."
            )

    chosen = candidates[-1]
    if chosen.is_undone:
        raise InvalidInputError(f"Change {number} was already taken back.")
    if not any(entry["steps"] for entry in chosen.entries):
        raise InvalidInputError(
            f"Change {chosen.number} can only be taken back in Hack'n'Plan itself: "
            f"{chosen.entries[0]['text']}"
        )
    return chosen


def _find_project(context: Context, change: RecordedChange) -> Project:
    """Return the project of a change, if Claude may still use it."""
    for project in context.projects():
        if project.id == change.project_id:
            return project
    raise InvalidInputError(
        "That change was made in a project that config.ini doesn't allow any more."
    )


def _check_permission(project: Project, entry: dict) -> None:
    """Make sure that Claude may still change this kind of item."""
    kind, _, _ = entry["item"].rpartition(" ")
    if kind in ITEM_KINDS:
        project.settings.require_write(ITEM_KINDS[kind].area)


def _is_new_item(entry: dict) -> bool:
    """Return whether this step has created an item, for example a task or a tag."""
    return any(step.get("deletes") for step in entry["steps"])


def _reason_to_keep(project: Project, change: RecordedChange) -> str:
    """Return why new items of this change must not be deleted, if there is a reason."""
    if project.settings.delete_mode == "no":
        return (
            "because deleting is switched off ('delete = undo' in config.ini allows it)"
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
        if not change.is_undone and any(e["item"] in items for e in change.entries):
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
        if kind == "tag":
            _check_tag_is_unused(project, int(item_id))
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


def _check_tag_is_unused(project: Project, tag_id: int) -> None:
    """Protect a new tag that is in use by now. All tasks would lose it."""
    numbers = [f"#{task['workItemId']}" for task in tasks_with_tag(project, tag_id)]
    if numbers:
        raise InvalidInputError(
            f"Tag #{tag_id} is used by tasks: {', '.join(numbers[:50])}. They would "
            "lose it. Remove it from them first."
        )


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
