"""The tool that creates, renames and recolors the tags of a project."""

from __future__ import annotations

from hacknplan_mcp.changes import ChangeSet
from hacknplan_mcp.project import Project
from hacknplan_mcp.schema import array, record, string
from hacknplan_mcp.tools.named_entries import (
    DEFAULT_COLOR,
    EntryPlan,
    check_names_are_unique,
)
from hacknplan_mcp.tools.registry import Tool

MAX_TAGS = 25

TAG_INPUT = record(
    {
        "tag": string("Existing tag, name or id"),
        "name": string("New name"),
        "color": string("Like '#e5484d'. New tags are gray without it"),
    }
)


@Tool(
    title="Create or change tags",
    access="write",
    areas=("tasks.tags",),
    inputs={"tags": array(TAG_INPUT, max_items=MAX_TAGS)},
    required=("tags",),
)
def save_tags(project: Project, tags: list[dict]) -> str:
    """Create, rename or recolor up to 25 tags of the project.

    Without 'tag': creates one. With 'tag': changes that one, on all tasks that have it.
    To put tags on tasks, use create_tasks or update_tasks.
    """
    # Everything is checked first, so that a typo doesn't leave half of the work done
    project.forget("tag")
    plans = []
    for request in tags:
        existing_tag = request.pop("tag", "")
        plans.append(EntryPlan(project, "tag", existing_tag, request))
    check_names_are_unique(project, "tag", plans)

    lines = []
    with ChangeSet(project) as change:
        for plan in plans:
            _, line = plan.carry_out(change, {"color": DEFAULT_COLOR})
            lines.append(line)
    return change.report(*lines)
