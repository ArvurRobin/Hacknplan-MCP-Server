"""Writes the game design model as one text. This is a part of get_design_model."""

from __future__ import annotations

from hacknplan_mcp.design_tree import DesignElement, collect_entries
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

    The API reference says that the list of all elements contains them. If it has none
    for elements inside of others, that could be wrong. Then these are read one by one.
    """
    entries = collect_entries(project.api.get(item_path(project, "design element")))
    descriptions = {
        element_id: entry.get("description")
        for element_id, (entry, _) in entries.items()
    }
    if any(descriptions[key] for key, (_, parent_id) in entries.items() if parent_id):
        return descriptions

    missing = [element.id for element in elements if not descriptions.get(element.id)]
    if len(missing) > MAX_READ_ELEMENTS:
        raise InvalidInputError(
            f"The descriptions of {len(missing)} design elements have to be read one "
            f"by one, but only {MAX_READ_ELEMENTS} are possible at once. Name an "
            "'element' to get a part of the model."
        )
    for element_id in missing:
        item = read_item(project, "design element", element_id)
        descriptions[element_id] = item.get("description")
    return descriptions
