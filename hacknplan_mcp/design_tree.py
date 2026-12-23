"""Puts the game design model in order."""

from __future__ import annotations

from collections import namedtuple

from hacknplan_mcp.text import format_period, nested

# 'path' has the names of all elements from the top down to this one
DesignElement = namedtuple(
    "DesignElement", "id name type parent_id path period total_tasks closed_tasks"
)


def build_design_tree(answer: list | dict | None) -> list[DesignElement]:
    """Turn the design model into a list in which children follow their parent.

    The API reference doesn't say whether elements contain their children or only point
    to their parent. This works with both.
    """
    top_level = answer if isinstance(answer, list) else [answer or {}]
    entries: dict[int, tuple[dict, int | None]] = {}
    _collect_entries(top_level, None, entries)

    children: dict[int | None, list[dict]] = {}
    for entry, parent_id in entries.values():
        # An element whose parent is unknown is shown at the top
        known_parent_id = parent_id if parent_id in entries else None
        children.setdefault(known_parent_id, []).append(entry)
    return _elements_below(None, (), children)


def _collect_entries(
    level: list[dict],
    parent_id: int | None,
    entries: dict[int, tuple[dict, int | None]],
) -> None:
    """Remember every element of this level and of all levels below with its parent."""
    for entry in level:
        element_id = entry.get("designElementId")
        if element_id and element_id not in entries:
            parent = parent_id or nested(entry, "parent", "designElementId")
            entries[element_id] = (entry, parent)
        children = entry.get("children") or []
        _collect_entries(children, element_id or parent_id, entries)


def _elements_below(
    parent_id: int | None,
    parent_path: tuple[str, ...],
    children: dict[int | None, list[dict]],
) -> list[DesignElement]:
    """Return everything inside of an element, each child followed by its contents."""
    elements = []
    for entry in children.get(parent_id, []):
        name = entry.get("name") or ""
        element = DesignElement(
            id=entry["designElementId"],
            name=name,
            type=nested(entry, "type", "name"),
            parent_id=parent_id,
            path=(*parent_path, name),
            period=format_period(entry),
            total_tasks=entry.get("totalWorkItemCount") or 0,
            closed_tasks=entry.get("closedWorkItemCount") or 0,
        )
        elements += [element, *_elements_below(element.id, element.path, children)]
    return elements
