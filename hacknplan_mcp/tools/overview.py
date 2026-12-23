"""Tools that give an overview of a project and its progress."""

from __future__ import annotations

from hacknplan_mcp.context import Context
from hacknplan_mcp.errors import InvalidInputError
from hacknplan_mcp.items import ITEM_KINDS, item_path, read_item
from hacknplan_mcp.project import NAME_LISTS, Project
from hacknplan_mcp.rendering import is_closed_stage
from hacknplan_mcp.schema import string
from hacknplan_mcp.text import format_amount, format_period, join_parts, nested
from hacknplan_mcp.tools.registry import PROJECT_INPUT, tool


@tool(title="Show project", needs_project=False, inputs={"project": PROJECT_INPUT})
def get_project(context: Context, project: str = "") -> str:
    """List the projects, or show the names of everything in a project.

    That is its stages, categories, importance levels, tags, members, roles, milestones
    and boards. Use it first, because the other tools take these names.
    """
    lines = []
    if not project:
        projects = context.projects()
        lines.append("Projects:")
        for entry in projects:
            closed = " [closed]" if entry.is_closed else ""
            lines.append(f"- {entry.name} (id {entry.id}){closed}")
        if not context.settings.default_project and len(projects) != 1:
            lines.append("Name a project to see its stages, boards and so on.")
            return "\n".join(lines)
        lines.append("")
    lines += _describe_project(context.find_project(project))
    return "\n".join(lines)


@tool(
    title="Show progress",
    inputs={
        "board": string(),
        "milestone": string(),
        "design_element": string("Name, id or path like 'Weapons > Rifle'"),
    },
)
def get_progress(
    project: Project, board: str = "", milestone: str = "", design_element: str = ""
) -> str:
    """Show done and open tasks with their estimated, logged and remaining time.

    Covers the whole project, or one board, milestone or design element.
    """
    if sum(map(bool, (board, milestone, design_element))) > 1:
        raise InvalidInputError(
            "Ask for one board, milestone or design element at a time."
        )
    if design_element:
        path, lines = _introduce_design_element(project, design_element)
    elif board:
        path, lines = _introduce_container(project, "board", board)
    elif milestone:
        path, lines = _introduce_container(project, "milestone", milestone)
    else:
        path, lines = project.path, [project.name]

    metrics = project.api.get(f"{path}/metrics")
    lines.append(_describe_metrics(project, metrics))
    for category in metrics.get("categories") or []:
        if _count_tasks(category):
            name = nested(category, "category", "name") or "Stories"
            lines.append(f"- {name}: {_describe_metrics(project, category)}")
    return "\n".join(line for line in lines if line)


def _introduce_design_element(project: Project, wanted: str) -> tuple[str, list[str]]:
    """Return the address of a design element and the first lines about it."""
    project.settings.require_read("design_model")
    element_id = project.design_element_id(wanted)
    if element_id is None:
        raise InvalidInputError("Which design element?")
    title = " > ".join(project.design_element(element_id).path)
    return item_path(project, "design element", element_id), [title]


def _introduce_container(
    project: Project, kind: str, wanted: str
) -> tuple[str, list[str]]:
    """Return the address of a board or milestone and the first lines about it."""
    project.settings.require_read(ITEM_KINDS[kind].area)
    item_id = project.id_of(kind, wanted)
    item = read_item(project, kind, item_id)
    title = join_parts(
        item["name"], format_period(item), item.get("closingDate") and "closed"
    )
    lines = [title, item.get("description") or "", item.get("generalInfo") or ""]
    return item_path(project, kind, item_id), lines


def _describe_project(project: Project) -> list[str]:
    """List the names of everything in a project."""
    unit = "hours" if project.counts_hours else "points"
    stages = [
        f"{stage['name']} [closed]" if is_closed_stage(stage) else stage["name"]
        for stage in project.entries("stage")
    ]
    importance_levels = [
        f"{level['name']} [default]" if level.get("isDefault") else level["name"]
        for level in project.entries("importance level")
    ]
    lines = [
        f"Project {project.name} (id {project.id}), estimates in {unit}",
        f"Stages: {', '.join(stages)}",
        f"Categories: {_names(project, 'category')}",
        f"Importance: {', '.join(importance_levels)}",
        f"Tags: {_describe_tags(project)}",
        f"Design element types: {_names(project, 'design element type')}",
        f"Members: {', '.join(_describe_members(project))}",
        f"Roles: {_names(project, 'role')}",
    ]
    if project.settings.can_read("milestones"):
        lines += ["", "Milestones:", *_describe_containers(project, "milestone")]
    if project.settings.can_read("boards"):
        lines += ["", "Boards:", *_describe_containers(project, "board")]
    return lines


def _names(project: Project, kind: str) -> str:
    """List the names of all tags, categories and so on."""
    return ", ".join(entry["name"] for entry in project.entries(kind)) or "none"


def _describe_tags(project: Project) -> str:
    """List all tags with their ids and colors."""
    descriptions = []
    for tag in project.entries("tag"):
        details = join_parts(f"id {tag['tagId']}", tag.get("color"), separator=", ")
        descriptions.append(f"{tag['name']} ({details})")
    return ", ".join(descriptions) or "none"


def _describe_members(project: Project) -> list[str]:
    """List all members with their roles."""
    descriptions = []
    for member in project.members():
        status = "admin" if member.get("isAdmin") else nested(member, "role", "name")
        if member.get("isGuest"):
            status = "guest"
        name = member["user"]["username"]
        descriptions.append(f"{name} ({status})" if status else name)
    return descriptions


def _describe_containers(project: Project, kind: str) -> list[str]:
    """List all boards or milestones, one per line."""
    id_field = NAME_LISTS[kind].id_field
    lines = []
    for entry in project.entries(kind):
        milestone_id = entry.get("milestoneId") if kind == "board" else None
        milestone = milestone_id and project.name_of("milestone", milestone_id)
        description = join_parts(
            f"{entry['name']} (id {entry[id_field]})",
            format_period(entry),
            milestone and f"milestone: {milestone}",
            entry.get("isDefault") and "default board",
            entry.get("closingDate") and "closed",
        )
        lines.append(f"- {description}")
    return lines or ["none"]


def _describe_metrics(project: Project, metrics: dict) -> str:
    """Describe the progress in one line."""
    total = _count_tasks(metrics)
    closed = metrics.get("closedWorkItems") or 0
    percentage = f" ({100 * closed // total}%)" if total else ""
    estimated = format_amount(_estimated_cost(metrics))
    logged = format_amount(metrics.get("loggedCost"))
    remaining = format_amount(metrics.get("remainingCost"))
    unit = project.unit
    return (
        f"{closed} of {total} tasks done{percentage} | estimated {estimated} {unit}, "
        f"logged {logged} {unit}, remaining {remaining} {unit}"
    )


def _count_tasks(metrics: dict) -> int:
    """Return how many tasks there are now.

    Once a board or milestone has started, Hack'n'Plan's own total only counts what was
    planned at the start. Open and closed tasks are always up to date.
    """
    if metrics.get("openWorkItems") is None:
        return metrics.get("totalWorkItems") or 0
    return metrics["openWorkItems"] + (metrics.get("closedWorkItems") or 0)


def _estimated_cost(metrics: dict) -> float:
    """Return the estimate of all tasks, including those that were added later."""
    estimated = metrics.get("estimatedCost") or 0
    planned_tasks = metrics.get("totalWorkItems") or 0
    later_tasks = metrics.get("totalWorkItemsVariation") or 0
    if planned_tasks + later_tasks == _count_tasks(metrics):
        estimated += metrics.get("estimatedCostVariation") or 0
    return estimated
