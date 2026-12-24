"""Translates the fields of a task between the AI and Hack'n'Plan."""

from __future__ import annotations

from hacknplan_mcp.errors import InvalidInputError
from hacknplan_mcp.items import current_fields, item_path
from hacknplan_mcp.project import Project
from hacknplan_mcp.schema import number, string
from hacknplan_mcp.text import normalize, parse_date
from hacknplan_mcp.tools.inputs import DATE, DESIGN_ELEMENT
from hacknplan_mcp.type_hints import Any

# Fields that many tasks often have in common
SHARED_INPUTS = {
    "board": string("Name, id or 'backlog'"),
    "stage": string(),
    "category": string(),
    "importance": string(),
    "design_element": DESIGN_ELEMENT,
}
TASK_INPUTS = {
    "title": string(),
    "description": string("Markdown"),
    **SHARED_INPUTS,
    "estimate": number("In the project's unit (hours or points)"),
    "start_date": DATE,
    "due_date": DATE,
}

# Inputs of the tools -> fields in Hack'n'Plan
FIELD_NAMES = {
    "title": "title",
    "description": "description",
    "estimate": "estimatedCost",
    "start_date": "startDate",
    "due_date": "dueDate",
    "board": "boardId",
    "stage": "stageId",
    "category": "categoryId",
    "importance": "importanceLevelId",
    "design_element": "designElementId",
}

# Inputs that are the name of something, and what kind of thing it is
KINDS_OF_INPUTS = {
    "stage": "stage",
    "category": "category",
    "milestone": "milestone",
    "importance": "importance level",
}

# What Hack'n'Plan calls the category that all user stories have
STORY_CATEGORIES = ("user story", "user stories")

# What Hack'n'Plan decides itself for a new task: the first stage, the last position
ASSIGNED_BY_HACKNPLAN = ("stageId", "boardIndex", "designElementIndex")


def translate_fields(project: Project, request: dict) -> dict:
    """Translate the inputs of a tool into what Hack'n'Plan expects.

    Only the fields that the AI has sent are included. An empty text empties a field.
    """
    if "title" in request and not request["title"].strip():
        raise InvalidInputError("A task needs a title.")
    return {
        field: translate_value(project, name, request[name])
        for name, field in FIELD_NAMES.items()
        if name in request
    }


def translate_value(project: Project, name: str, value: Any) -> Any:
    """Translate one input: names into ids, and dates into timestamps."""
    if name in KINDS_OF_INPUTS:
        return project.id_of(KINDS_OF_INPUTS[name], value)
    if name in ("start_date", "due_date"):
        return parse_date(value)
    if name == "board":
        return project.board_id(value)
    if name == "design_element":
        return project.design_element_id(value)
    if name == "assigned_to":
        return project.member_id(value)
    return value


def fields_for_copy(project: Project, task: dict) -> dict:
    """Return what is needed to create the same task again, except for its subtasks."""
    fields = current_fields(project, "task", task)
    for name in ASSIGNED_BY_HACKNPLAN:
        del fields[name]
    fields["tagIds"] = [tag["tagId"] for tag in task.get("tags") or []]
    members = task.get("assignedUsers") or []
    fields["assignedUserIds"] = [member["user"]["id"] for member in members]
    fields["dependencyIds"] = read_dependencies(project, task)
    return fields


def read_dependencies(project: Project, task: dict) -> list[int]:
    """Return the numbers of the tasks that must be done before this one."""
    if not (task.get("hasDependencies") or task.get("isBlocked")):
        return []  # Hack'n'Plan doesn't have to be asked
    path = item_path(project, "task", task["workItemId"], "dependencies")
    return [entry["workItem"]["workItemId"] for entry in project.api.get_list(path)]


def story_category(project: Project) -> dict:
    """Return the category for user stories, the way a change needs it.

    A task keeps its old category if it's converted without this one.
    """
    for category in project.entries("category"):
        if normalize(category["name"]) in STORY_CATEGORIES:
            return {"categoryId": category["categoryId"]}
    return {}


def category_names(project: Project) -> str:
    """List all categories, for messages about a missing one."""
    return ", ".join(category["name"] for category in project.entries("category"))
