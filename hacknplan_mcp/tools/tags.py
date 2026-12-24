"""The tool that creates, renames and recolors the tags of a project."""

from __future__ import annotations

import re

from hacknplan_mcp.changes import ChangeSet
from hacknplan_mcp.errors import InvalidInputError
from hacknplan_mcp.project import Project
from hacknplan_mcp.schema import array, record, string
from hacknplan_mcp.text import summarize_changes
from hacknplan_mcp.tools.inputs import check_name_is_free
from hacknplan_mcp.tools.registry import Tool

MAX_TAGS = 25
DEFAULT_COLOR = "#b3bac5"  # a neutral gray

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
    areas=("tasks",),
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
    plans = [_plan_tag(project, request) for request in tags]
    _check_names_are_unique(project, plans)

    lines = []
    with ChangeSet(project) as change:
        for item, fields in plans:
            if item is None:
                new_item = change.create("tag", {"color": DEFAULT_COLOR, **fields})
                lines.append(f"Created {new_item['name']} (id {new_item['tagId']})")
            else:
                notes = change.update("tag", item, fields)
                title = f"{item['name']} (id {item['tagId']})"
                lines.append(summarize_changes(title, notes))
    return change.report(*lines)


def _plan_tag(project: Project, request: dict) -> tuple[dict | None, dict]:
    """Return the existing tag, or None for a new one, and the fields to write."""
    item = None
    if request.get("tag", "").strip():
        # Hack'n'Plan only hands out the whole list, and save_tags has just read it
        tag_id = project.id_of("tag", request["tag"])
        item = next(tag for tag in project.entries("tag") if tag["tagId"] == tag_id)
    fields = {}
    if "name" in request or item is None:
        fields["name"] = request.get("name", "").strip()
        if not fields["name"]:
            raise InvalidInputError(
                "A tag needs a 'name'. To change an existing one, name it as 'tag'."
            )
    if "color" in request:
        fields["color"] = _checked_color(request["color"])
    return item, fields


def _checked_color(text: str) -> str:
    """Return a color the way Hack'n'Plan writes it."""
    color = text.strip().lower().lstrip("#")
    if not re.fullmatch(r"[0-9a-f]{6}", color):
        raise InvalidInputError(f"'{text}' is not a color. Example: #e5484d")
    return f"#{color}"


def _check_names_are_unique(
    project: Project, plans: list[tuple[dict | None, dict]]
) -> None:
    """Two tags with the same name couldn't be told apart any more."""
    changed_ids = [item["tagId"] for item, _ in plans if item]
    if len(set(changed_ids)) < len(changed_ids):
        raise InvalidInputError("A tag is listed twice. Put its changes in one entry.")

    # The names as they are when a tag gets its turn. Earlier ones can be renamed then
    names = [tag["name"] for tag in project.entries("tag")]
    for item, fields in plans:
        if "name" not in fields:
            continue
        if item is not None:
            names.remove(item["name"])
        check_name_is_free("tag", fields["name"], names)
        names.append(fields["name"])
