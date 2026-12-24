"""Tools for the game design model."""

from __future__ import annotations

from collections import namedtuple

from hacknplan_mcp.changes import ChangeSet
from hacknplan_mcp.errors import InvalidInputError
from hacknplan_mcp.items import read_item
from hacknplan_mcp.project import Project
from hacknplan_mcp.rendering import describe_task, section
from hacknplan_mcp.schema import array, boolean, integer, record, string
from hacknplan_mcp.text import join_parts, normalize, summarize_changes
from hacknplan_mcp.tools.attachments import describe_attachments
from hacknplan_mcp.tools.comments import describe_comments
from hacknplan_mcp.tools.design_document import write_design_document
from hacknplan_mcp.tools.inputs import DESIGN_ELEMENT, DETAIL_INPUTS, translate_details
from hacknplan_mcp.tools.registry import Tool

MAX_ELEMENTS = 25
MAX_SHOWN_TASKS = 200

ELEMENT_INPUT = record(
    {
        "id": integer("Only for an existing element"),
        **DETAIL_INPUTS,
        "type": string("Design element type"),
        "parent": DESIGN_ELEMENT,
    }
)

# What should happen to one element. Without an id, it's a new one. If its parent is new
# as well, 'new_parent' is the name of the parent, because there is no id for it yet.
ElementPlan = namedtuple("ElementPlan", "element_id fields new_parent")


@Tool(
    title="Show design model",
    areas=("design_model.design_elements",),
    inputs={
        "element": DESIGN_ELEMENT,
        "as_document": boolean("With all descriptions, as one text"),
        "start": integer("Continue a long document at this character"),
    },
)
def get_design_model(
    project: Project, element: str = "", as_document: bool = False, start: int = 0
) -> str:
    """Show the game design model as a tree with task counts.

    With 'element': its description, contents, tasks, comments and attachments. With
    'as_document': the whole model, or one element with everything inside of it, as a
    document with a heading for each element.
    """
    project.forget("design element")  # the task counts have to be up to date
    element_id = project.design_element_id(element)
    if as_document:
        return write_design_document(project, element_id, start)
    if element_id is not None:
        return _describe_element(project, element_id)

    lines = []
    shows_tasks = project.shows("task")
    for entry in project.design_elements():
        progress = ""
        if entry.total_tasks and shows_tasks:
            progress = f"{entry.closed_tasks}/{entry.total_tasks} tasks done"
        description = join_parts(
            f"{entry.name} (id {entry.id})", entry.type, progress, entry.period
        )
        lines.append(f"{'  ' * (len(entry.path) - 1)}- {description}")
    return "\n".join(lines) or "The design model is empty."


@Tool(
    title="Create or change design elements",
    access="write",
    areas=("design_model.design_elements",),
    inputs={"elements": array(ELEMENT_INPUT, max_items=MAX_ELEMENTS)},
    required=("elements",),
)
def save_design_elements(project: Project, elements: list[dict]) -> str:
    """Create or change up to 25 design elements.

    Without 'id': creates one, which needs a name and a type. With 'id': changes that
    one. List parents before their children; 'parent' can be the name of an element from
    the same call. An empty text ('') empties a field or moves the element to the top.
    """
    # Everything is checked first, so that a typo doesn't leave half of the work done
    plans: list[ElementPlan] = []
    for element in elements:
        plans.append(_plan_element(project, element, plans))

    lines = []
    new_ids: dict[str, int] = {}
    with ChangeSet(project) as change:
        for plan in plans:
            if plan.new_parent:
                plan.fields["parentId"] = new_ids[plan.new_parent]
            if plan.element_id is None:
                item = change.create("design element", plan.fields)
                element_id = item["designElementId"]
                new_ids[normalize(plan.fields["name"])] = element_id
                lines.append(f"Created {item['name']} (id {element_id})")
            else:
                lines.append(_change_element(change, plan))
    return change.report(*lines)


def _describe_element(project: Project, element_id: int) -> str:
    """Describe one design element with all of its parts."""
    kind = "design element"
    element = project.design_element(element_id)
    item = read_item(project, kind, element_id)
    children = [
        f"{child.name} (id {child.id})"
        for child in project.design_elements()
        if child.parent_id == element_id
    ]
    title = f"{' > '.join(element.path)} (id {element_id})"
    lines = [
        join_parts(title, element.type, element.period),
        f"Contains: {', '.join(children) or 'nothing'}",
        "Description:",
        item.get("description") or "(empty)",
    ]
    if project.shows("task"):
        tasks = project.tasks(MAX_SHOWN_TASKS, designElementId=element_id)
        lines += section("Tasks", [describe_task(project, task) for task in tasks])
    lines += section("Comments", describe_comments(project, kind, element_id))
    lines += section("Attachments", describe_attachments(project, kind, element_id))
    return "\n".join(lines)


def _plan_element(
    project: Project, element: dict, earlier_plans: list[ElementPlan]
) -> ElementPlan:
    """Check one element and translate it into what Hack'n'Plan expects."""
    element_id = element.get("id")
    if element_id is not None:
        project.design_element(element_id)  # complains if there is no such element
    elif not element.get("name", "").strip() or not element.get("type"):
        types = project.entries("design element type")
        raise InvalidInputError(
            "A new design element needs a 'name' and a 'type'. "
            f"Types: {', '.join(entry['name'] for entry in types)}."
        )

    fields = translate_details("design element", element)
    if element.get("type"):
        type_id = project.id_of("design element type", element["type"])
        fields["designElementTypeId"] = type_id
    if "parent" in element:
        parent = normalize(element["parent"])
        new_elements = [plan for plan in earlier_plans if plan.element_id is None]
        if any(parent == normalize(plan.fields["name"]) for plan in new_elements):
            return ElementPlan(element_id, fields, new_parent=parent)
        fields["parentId"] = project.design_element_id(element["parent"])
        _check_is_not_inside_itself(project, element_id, fields["parentId"])
    return ElementPlan(element_id, fields, new_parent=None)


def _change_element(change: ChangeSet, plan: ElementPlan) -> str:
    """Change an existing element and describe what is different now."""
    project = change.project
    # Checked once more, because earlier changes may have moved other elements
    _check_is_not_inside_itself(project, plan.element_id, plan.fields.get("parentId"))
    item = read_item(project, "design element", plan.element_id)
    notes = change.update("design element", item, plan.fields)
    return summarize_changes(f"{item['name']} (id {plan.element_id})", notes)


def _check_is_not_inside_itself(
    project: Project, element_id: int | None, parent_id: int | None
) -> None:
    """Prevent that an element is moved into itself or into its own contents."""
    if element_id is None:
        return
    while parent_id is not None:
        if parent_id == element_id:
            raise InvalidInputError("A design element can't be inside of itself.")
        parent_id = project.design_element(parent_id).parent_id
