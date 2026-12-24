"""The tool that brings design elements into a new order."""

from __future__ import annotations

import contextlib

from hacknplan_mcp.changes import ChangeSet
from hacknplan_mcp.errors import InvalidInputError, ServerError
from hacknplan_mcp.items import item_path, read_item
from hacknplan_mcp.ordering import Position, SortableList, complete_order
from hacknplan_mcp.project import Project
from hacknplan_mcp.schema import array
from hacknplan_mcp.tools.inputs import DESIGN_ELEMENT, find_design_element
from hacknplan_mcp.tools.registry import Tool
from hacknplan_mcp.undo import undoes


class Neighbors(SortableList):
    """All design elements with the same parent, or all at the top of the tree."""

    def __init__(self, project: Project, parent_id: int | None) -> None:
        """Remember whose contents are meant."""
        self._project = project
        self._parent_id = parent_id

    def read_positions(self) -> list[Position]:
        """Return the ids and indexes in the order in which people see them."""
        self._project.forget("design element")
        return [
            Position(element.id, element.index)
            for element in self._project.design_elements()
            if element.parent_id == self._parent_id
        ]

    def move(self, element_id: int, index: int) -> None:
        """Give an element a new index."""
        path = item_path(self._project, "design element", element_id)
        # Without a description, Hack'n'Plan answers with error 500, but saves the
        # change. Whether the order is right gets checked in any case
        with contextlib.suppress(ServerError):
            self._project.api.patch(path, {"index": index})


@Tool(
    title="Reorder design elements",
    access="write",
    areas=("design_model.design_elements",),
    inputs={"elements": array(DESIGN_ELEMENT, "In their new order")},
    required=("elements",),
)
def order_design_elements(project: Project, elements: list[str]) -> str:
    """Bring design elements with the same parent into a new order.

    They are put at the top, and the others follow in their old order. To move an
    element to another parent, use save_design_elements.
    """
    wanted = [find_design_element(project, name) for name in elements]
    wanted = list(dict.fromkeys(wanted))  # without duplicates
    parent_ids = {project.design_element(entry_id).parent_id for entry_id in wanted}
    if len(parent_ids) > 1:
        raise InvalidInputError("Only elements with the same parent can be sorted.")
    parent_id = parent_ids.pop()

    neighbors = Neighbors(project, parent_id)
    old_order = [position.entry_id for position in neighbors.read_positions()]
    new_order = complete_order(wanted, old_order)
    names = ", ".join(project.design_element(entry_id).name for entry_id in new_order)
    if new_order == old_order:
        return f"The elements are already in this order: {names}"
    first_element = read_item(project, "design element", new_order[0])
    with ChangeSet(project) as change:
        neighbors.reorder(new_order)
        note = "put in order together with its neighbors"
        undo_step = {"element_order": parent_id, "old": old_order, "new": new_order}
        change.record_note("design element", first_element, note, undo_step)
    return change.report(f"New order: {names}")


@undoes("element_order")
def _restore_element_order(project: Project, step: dict, text: str) -> str:
    """Go back to the old order, unless somebody has changed it since."""
    return Neighbors(project, step["element_order"]).restore_order(step, text)
