"""Takes recorded steps back.

Every step in the undo log has a type, and there is one function for each type. Most of
these functions are next to the code that makes the change, for example in comments.py.
"""

from __future__ import annotations

from collections.abc import Callable

from hacknplan_mcp.errors import ConflictError, NotFoundError
from hacknplan_mcp.items import (
    FIELD_LABELS,
    current_fields,
    describe_field,
    find_differences,
    is_same_value,
    item_label,
    read_item,
    write_fields,
)

# Only for type checkers. Importing 'typing' would cost memory at every start.
TYPE_CHECKING = False
if TYPE_CHECKING:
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
    """Write the old value back, unless somebody has changed it since."""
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
    item = read_item(project, kind, step["id"])
    current = current_fields(project, kind, item)
    unchanged_fields = [
        field
        for field, value in step["new"].items()
        if is_same_value(field, current.get(field), value)
    ]
    changed_labels = [
        FIELD_LABELS[field] for field in step["new"] if field not in unchanged_fields
    ]

    old_values = {field: step["old"].get(field) for field in unchanged_fields}
    _, restored = find_differences(project, kind, item, old_values)
    notes = [
        describe_field(project, kind, field, value) for field, value in restored.items()
    ]
    if restored:
        write_fields(project, kind, step["id"], restored)
    label = item_label(kind, item)
    result = (
        f"{label[0].upper()}{label[1:]}: {', '.join(notes) or 'nothing to restore'}"
    )
    if changed_labels:
        result += (
            f". Left alone because it was changed since: {', '.join(changed_labels)}"
        )
    return result
