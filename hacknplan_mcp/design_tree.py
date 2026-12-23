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
    entries: dict = {}
    parent_ids: dict = {}

    def collect(level: list, parent_id: int | None) -> None:
        """Remember all elements of one level, and then those inside of them."""
        for entry in level:
            element_id = entry.get("designElementId")
            if element_id and element_id not in entries:
                entries[element_id] = entry
                parent_ids[element_id] = parent_id or nested(
                    entry, "parent", "designElementId"
                )
            collect(entry.get("children") or [], element_id or parent_id)

    collect(answer if isinstance(answer, list) else [answer or {}], None)

    children: dict = {}
    for element_id, parent_id in parent_ids.items():
        known_parent_id = parent_id if parent_id in entries else None
        children.setdefault(known_parent_id, []).append(element_id)

    elements = []

    def add_children(parent_id: int | None, parent_path: tuple) -> None:
        """Add everything that is inside of an element."""
        for element_id in children.get(parent_id, []):
            entry = entries[element_id]
            name = entry.get("name") or ""
            path = (*parent_path, name)
            elements.append(
                DesignElement(
                    id=element_id,
                    name=name,
                    type=nested(entry, "type", "name"),
                    parent_id=parent_id,
                    path=path,
                    period=format_period(entry),
                    total_tasks=entry.get("totalWorkItemCount") or 0,
                    closed_tasks=entry.get("closedWorkItemCount") or 0,
                )
            )
            add_children(element_id, path)

    add_children(None, ())
    return elements
