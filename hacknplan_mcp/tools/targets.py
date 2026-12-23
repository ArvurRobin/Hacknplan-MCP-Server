"""Finds the task or design element that a tool is asked to work with."""

from __future__ import annotations

from hacknplan_mcp.errors import InvalidInputError
from hacknplan_mcp.items import read_item
from hacknplan_mcp.project import Project
from hacknplan_mcp.schema import integer, string

TARGET_INPUTS = {
    "task": integer("Task number"),
    "design_element": string("Name, id or path like 'Weapons > Rifle'"),
}


def find_target(
    project: Project, task: int | None, design_element: str | None
) -> tuple[str, dict]:
    """Return what kind of item is meant, and the item itself."""
    if (task is None) == (design_element is None):
        raise InvalidInputError("Name either a 'task' or a 'design_element'.")
    if task is not None:
        return "task", read_item(project, "task", task)
    element_id = project.design_element_id(design_element or "")
    if element_id is None:
        raise InvalidInputError("Which design element?")
    return "design element", read_item(project, "design element", element_id)
