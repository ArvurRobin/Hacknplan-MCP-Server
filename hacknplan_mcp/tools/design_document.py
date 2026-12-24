"""Writes the game design model as one text. This is a part of get_design_model."""

from __future__ import annotations

from hacknplan_mcp.design_tree import DesignElement
from hacknplan_mcp.errors import InvalidInputError
from hacknplan_mcp.items import item_path, read_item
from hacknplan_mcp.project import Project
from hacknplan_mcp.text import join_parts, text_page

MAX_READ_ELEMENTS = 200  # if each of them takes a request
DEEPEST_HEADING = 6  # Markdown has no smaller ones


def write_design_document(project: Project, element_id: int | None, start: int) -> str:
    """Return the design model, or one branch of it, with a heading for each element.

    If the document is long, this is the page that begins at the character 'start'.
    """
    elements = project.design_elements()
    title = f"Design model of {project.name}"
    if element_id is not None:
        elements = project.design_branch(element_id)
        title = f"Design element {elements[0].name}"
    if not elements:
        return "The design model is empty."

    descriptions = _read_descriptions(project, elements)
    top_level = len(elements[0].path)
    parts = []
    for element in elements:
        level = min(len(element.path) - top_level + 1, DEEPEST_HEADING)
        details = join_parts(element.type, element.period, separator=", ")
        heading = f"{'#' * level} {element.name}" + (f" ({details})" if details else "")
        parts += [heading, descriptions.get(element.id) or "(no description)"]
    return text_page(title, "\n\n".join(parts), start)


def _read_descriptions(
    project: Project, elements: list[DesignElement]
) -> dict[int, str | None]:
    """Return the description of each element by its id.

    The API reference says that the list of all elements contains them. If there is none
    at all in it, that could be wrong, so the elements are read one by one.
    """
    answer = project.api.get_list(item_path(project, "design element"))
    descriptions = {
        entry["designElementId"]: entry.get("description") for entry in answer
    }
    if any(descriptions.values()):
        return descriptions
    if len(elements) > MAX_READ_ELEMENTS:
        raise InvalidInputError(
            f"There are {len(elements)} design elements, but only {MAX_READ_ELEMENTS} "
            "can be read at once. Name an 'element' to get a part of the model."
        )
    return {
        element.id: read_item(project, "design element", element.id).get("description")
        for element in elements
    }
