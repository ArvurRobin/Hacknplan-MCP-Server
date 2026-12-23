"""Puts the game design model in order."""

from __future__ import annotations

from collections import namedtuple

from hacknplan_mcp.text import format_period, nested

# 'path' has the names of all elements from the top down to this one
DesignElement = namedtuple(
    "DesignElement", "id name type parent_id path period total_tasks closed_tasks"
)


def build_design_tree(answer: object) -> list[DesignElement]:
    """Turn the design model into a list in which children follow their parent.

    The API reference doesn't say whether elements contain their children or only point
    to their parent. This works with both.
    """
    top_level = answer if isinstance(answer, list) else [answer or {}]
    entries: dict[int, dict] = {}
    parent_ids: dict[int, int | None] = {}
    _collect_entries(top_level, None, entries, parent_ids)

    child_ids: dict[int | None, list[int]] = {}
    for element_id, parent_id in parent_ids.items():
        # An element whose parent is unknown is shown at the top
        known_parent_id = parent_id if parent_id in entries else None
        child_ids.setdefault(known_parent_id, []).append(element_id)
    return _elements_below(None, (), entries, child_ids)


def _collect_entries(
    level: list[dict],
    parent_id: int | None,
    entries: dict[int, dict],
    parent_ids: dict[int, int | None],
) -> None:
    """Fill both dictionaries with the elements of one level and all levels below."""
    for entry in level:
        element_id = entry.get("designElementId")
        if element_id and element_id not in entries:
            entries[element_id] = entry
            parent_ids[element_id] = parent_id or nested(
                entry, "parent", "designElementId"
            )
        children = entry.get("children") or []
        _collect_entries(children, element_id or parent_id, entries, parent_ids)


def _elements_below(
    parent_id: int | None,
    parent_path: tuple[str, ...],
    entries: dict[int, dict],
    child_ids: dict[int | None, list[int]],
) -> list[DesignElement]:
    """Return everything inside of an element, each child followed by its contents."""
    elements = []
    for element_id in child_ids.get(parent_id, []):
        entry = entries[element_id]
        name = entry.get("name") or ""
        path = (*parent_path, name)
        element = DesignElement(
            id=element_id,
            name=name,
            type=nested(entry, "type", "name"),
            parent_id=parent_id,
            path=path,
            period=format_period(entry),
            total_tasks=entry.get("totalWorkItemCount") or 0,
            closed_tasks=entry.get("closedWorkItemCount") or 0,
        )
        elements.append(element)
        elements += _elements_below(element_id, path, entries, child_ids)
    return elements
