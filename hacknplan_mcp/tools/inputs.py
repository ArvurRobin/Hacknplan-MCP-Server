"""Inputs that several tools have in common, and what they mean."""

from __future__ import annotations

from hacknplan_mcp.errors import InvalidInputError
from hacknplan_mcp.items import read_item
from hacknplan_mcp.permissions import area_of_part
from hacknplan_mcp.project import Project
from hacknplan_mcp.schema import boolean, integer, string
from hacknplan_mcp.text import normalize, parse_date

DATE = string("YYYY-MM-DD")
DESIGN_ELEMENT = string("Name, id or path like 'Weapons > Rifle'")
CHILD_ELEMENTS = boolean("Also what is inside of the design element")

# The task or design element that a tool works with
TARGET_INPUTS = {"task": integer("Task number"), "design_element": DESIGN_ELEMENT}

# What boards, milestones and design elements have in common
DETAIL_INPUTS = {
    "name": string("New name"),
    "description": string("Markdown"),
    "start_date": DATE,
    "due_date": DATE,
}


def find_target(
    project: Project, task: int | None, design_element: str | None, part: str
) -> tuple[str, dict]:
    """Return what kind of item is meant, and the item itself.

    'part' is what the tool works with: 'comments' or 'attachments'. The AI must be
    allowed to see them. If a tool changes something, it has to check that as well.
    """
    if (task is None) == (design_element is None):
        raise InvalidInputError("Name either a 'task' or a 'design_element'.")
    kind = "design element" if task is None else "task"
    project.settings.require_read(area_of_part(kind, part))
    if task is not None:
        return "task", read_item(project, "task", task)
    element_id = find_design_element(project, design_element or "")
    return "design element", read_item(project, "design element", element_id)


def find_design_element(project: Project, wanted: str) -> int:
    """Return the id of a design element. Here, an empty text is a mistake."""
    element_id = project.design_element_id(wanted)
    if element_id is None:
        raise InvalidInputError("Which design element?")
    return element_id


def check_name_is_free(kind: str, name: str, existing_names: list[str]) -> None:
    """Prevent two items with the same name. The AI couldn't tell them apart."""
    if normalize(name) in map(normalize, existing_names):
        raise InvalidInputError(
            f"There is already a {kind} called '{name}'. "
            "Choose another name, or change the existing one."
        )


def translate_details(kind: str, details: dict) -> dict:
    """Translate DETAIL_INPUTS into what Hack'n'Plan expects.

    Only what the AI has sent is included. An empty text empties a field.
    """
    fields = {}
    if "name" in details:
        if not details["name"].strip():
            raise InvalidInputError(f"A {kind} needs a name.")
        fields["name"] = details["name"]
    if "description" in details:
        # Hack'n'Plan calls the text of a milestone 'general info'
        field = "generalInfo" if kind == "milestone" else "description"
        fields[field] = details["description"]
    if "info" in details:  # boards have this in addition to their description
        fields["generalInfo"] = details["info"]
    if "start_date" in details:
        fields["startDate"] = parse_date(details["start_date"])
    if "due_date" in details:
        fields["dueDate"] = parse_date(details["due_date"])
    return fields
