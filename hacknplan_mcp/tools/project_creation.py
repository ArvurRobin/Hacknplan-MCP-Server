"""The tool that creates a project. No tool can delete one."""

from __future__ import annotations

from hacknplan_mcp.changes import ChangeSet
from hacknplan_mcp.context import Context
from hacknplan_mcp.errors import InvalidInputError
from hacknplan_mcp.project import Project
from hacknplan_mcp.schema import number, string
from hacknplan_mcp.text import normalize
from hacknplan_mcp.tools.inputs import check_name_is_free
from hacknplan_mcp.tools.registry import Tool


@Tool(
    title="Create a project",
    access="write",
    areas=("project.new_projects",),
    needs_project=False,
    inputs={
        "name": string(),
        "description": string(),
        "info": string("General info, Markdown"),
        "estimates_in": string("Default: hours", choices=("hours", "days", "points")),
        "hours_per_day": number("Only for estimates in days. Default: 8"),
    },
    required=("name",),
    only_adds=True,
)
def create_project(
    context: Context,
    name: str,
    estimates_in: str = "hours",
    hours_per_day: float = 8,
    **texts: str,
) -> str:
    """Create a project. Hack'n'Plan gives it the usual stages, categories and so on.

    Use it only when the user asked for it. This server can't delete a project.
    """
    name = name.strip()
    if not name:
        raise InvalidInputError("A project needs a name.")
    check_name_is_free("project", name, [entry.name for entry in context.projects()])
    body: dict[str, object] = {
        "name": name,
        "description": texts.get("description", ""),
        "generalInfo": texts.get("info", ""),
        "costMetric": estimates_in.capitalize(),
    }
    if estimates_in == "days":
        if not 0 < hours_per_day <= 24:
            raise InvalidInputError("'hours_per_day' must be more than 0, up to 24.")
        body["hoursPerDay"] = hours_per_day

    # The undo log belongs to a project, but this one doesn't exist yet
    context.undo_log.prepare()
    data = context.api.post("/projects", body)
    context.forget_everything()
    project = Project(context, data)
    with ChangeSet(project) as change:
        text = f"Created project {project.name} (id {project.id})"
        change.record(f"project {project.id}", text)
    report = change.report(text)
    allowed = context.settings.projects
    if allowed and normalize(project.name) not in map(normalize, allowed):
        report += (
            "\nconfig.ini limits this server to certain projects. To use the new one, "
            f"the user has to add {project.id} to 'projects' there."
        )
    return report
