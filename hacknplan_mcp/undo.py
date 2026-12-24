"""Takes recorded steps back.

A step is a dictionary in the undo log. Its first key names its type, and there is one
function for each type, marked with @undoes. Most of these functions are next to the
code that makes the change:

    call              send this request                       (here)
    set               write the old values of an item back   (here)
    subtask           put the old title or state back        (tools/subtasks.py)
    deleted_subtask   create the subtask again               (tools/subtasks.py)
    subtask_order     restore the order                      (tools/subtasks.py)
    card_order        restore the order                      (tools/cards.py)
    comment           put the old text back                  (tools/comments.py)
    time_entry        put the old value back                 (tools/time_tracking.py)
    closed            close or reopen a board or milestone   (tools/planning.py)
    default_board     choose the old default board again     (tools/planning.py)
    element_order     restore the order                      (tools/design_order.py)
    card_picture      show the old picture again             (tools/attachments.py)
    project_texts     put the old texts back                 (tools/project_settings.py)
    role_access       give a role its old rights back        (tools/roles.py)
    member_role       give a member the old role back        (tools/roles.py)
    deleted_item      create the item again                  (tools/restoring.py)

Steps of older versions stay in the log, so their keys must not be renamed.
"""

from __future__ import annotations

from collections.abc import Callable

from hacknplan_mcp.errors import ConflictError, NotFoundError
from hacknplan_mcp.items import (
    current_fields,
    describe_field,
    field_label,
    find_differences,
    is_same_value,
    item_label,
    read_item,
    write_fields,
)
from hacknplan_mcp.project import Project

_UNDO_FUNCTIONS: dict[str, Callable] = {}


def undoes(step_type: str) -> Callable:
    """Mark a function as the one that takes back this type of step."""

    def register(function: Callable) -> Callable:
        _UNDO_FUNCTIONS[step_type] = function
        return function

    return register


def take_back(project: Project, entry: dict) -> list[str]:
    """Take back one entry of the undo log and say what happened."""
    results = []
    for step in entry["steps"]:
        undo_function = _UNDO_FUNCTIONS[next(iter(step))]
        results.append(undo_function(project, step, entry["text"]))
    return results


def restore_value(current: object, step: dict, write: Callable, text: str) -> str:
    """Write the old value back, unless somebody has changed it since.

    Args:
        current: The value as it is now.
        step: The step from the undo log, with the "old" and the "new" value.
        write: A function that saves the value it gets.
        text: What the change was, in words.
    """
    if current != step["new"]:
        return f"Left alone because it was changed since: {text}"
    write(step["old"])
    return f"Taken back: {text}"


@undoes("call")
def _send_request(project: Project, step: dict, text: str) -> str:
    """Send the request that is the opposite of the original one."""
    try:
        project.api.request(step["call"], step["path"], step.get("body"))
    except (NotFoundError, ConflictError):
        return f"Was already taken back: {text}"
    return f"Taken back: {text}"


@undoes("set")
def _restore_fields(project: Project, step: dict, _text: str) -> str:
    """Write old values back. What somebody else has changed since stays as it is."""
    kind = step["set"]
    try:
        item = read_item(project, kind, step["id"])
    except NotFoundError as error:
        return str(error)
    current = current_fields(project, kind, item)
    old_values = {}
    changed_since = []
    for field, value in step["new"].items():
        if is_same_value(field, current.get(field), value):
            old_values[field] = step["old"].get(field)
        else:
            changed_since.append(field_label(kind, field))

    _, restored = find_differences(project, kind, item, old_values)
    notes = [
        describe_field(project, kind, field, value) for field, value in restored.items()
    ]
    if restored:
        write_fields(project, kind, step["id"], restored)
    label = item_label(kind, item)
    result = ", ".join(notes) or "nothing to restore"
    if changed_since:
        fields = ", ".join(changed_since)
        result += f". Left alone because it was changed since: {fields}"
    return f"{label[0].upper()}{label[1:]}: {result}"
