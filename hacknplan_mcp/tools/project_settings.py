"""Tools that change the project itself: its texts, stages, categories and so on.

They are only offered if [permissions.project] in config.ini allows it.
"""

from __future__ import annotations

from hacknplan_mcp.changes import ChangeSet
from hacknplan_mcp.errors import InvalidInputError
from hacknplan_mcp.items import id_of_item, item_path
from hacknplan_mcp.permissions import AREA_OF_KIND
from hacknplan_mcp.project import Project
from hacknplan_mcp.rendering import is_closed_stage
from hacknplan_mcp.schema import array, boolean, record, string
from hacknplan_mcp.text import normalize
from hacknplan_mcp.tools.named_entries import (
    DEFAULT_COLOR,
    EntryPlan,
    check_names_are_unique,
)
from hacknplan_mcp.tools.registry import Tool
from hacknplan_mcp.undo import undoes

MAX_ENTRIES = 25
DEFAULT_ICON = "calendar"  # Hack'n'Plan uses it for the stage "Planned"
LISTS = ("stage", "category", "importance_level", "design_element_type")

ENTRY_INPUT = record(
    {
        "entry": string("Existing entry, name or id"),
        "name": string("New name"),
        "color": string("Like '#e5484d'. Design element types have none"),
        "status": string("Only for stages: created, started or closed"),
        "unblocks": boolean("Only for stages: tasks in it no longer block others"),
        "default": boolean("Only for importance levels: true for the preselected one"),
    }
)
# Inputs that only one of the lists has -> the list, and the field in Hack'n'Plan
SPECIAL_INPUTS = {
    "status": ("stage", "status"),
    "unblocks": ("stage", "isUnblocker"),
    "default": ("importance level", "isDefault"),
}


@Tool(
    title="Describe the project",
    access="write",
    areas=("project.description",),
    inputs={
        "description": string("What the team sees in the list of projects"),
        "info": string("General info, Markdown"),
    },
)
def save_project(project: Project, **texts: str) -> str:
    """Change the description or the general info of a project.

    An empty text ('') empties it. get_project shows both.
    """
    if not texts:
        raise InvalidInputError("Give a 'description' or an 'info'.")
    fields = {"description": "description", "info": "generalInfo"}
    wanted = {fields[name]: text for name, text in texts.items()}
    current = _read_texts(project)
    new = {field: text for field, text in wanted.items() if text != current[field]}
    if not new:
        return f"{project.name} has these texts already."
    with ChangeSet(project) as change:
        project.api.patch(project.path, new)
        text = f"Changed the {' and the '.join(texts)} of {project.name}"
        undo_step = {"project_texts": project.id, "old": current, "new": new}
        change.record(f"project {project.id}", text, undo_step)
    return change.report(text)


@Tool(
    title="Change stages, categories and so on",
    access="write",
    areas=tuple(AREA_OF_KIND[name.replace("_", " ")] for name in LISTS),
    inputs={
        "list": string(choices=LISTS),
        "entries": array(ENTRY_INPUT, max_items=MAX_ENTRIES),
    },
    required=("list", "entries"),
)
def save_project_list(project: Project, entries: list[dict], **inputs: str) -> str:
    """Create or change stages, categories, importance levels or design element types.

    Without 'entry': creates one, at the end of the list. With 'entry': changes that
    one, everywhere in the project. Use it only when the user asked for it.
    """
    kind = inputs["list"].replace("_", " ")
    project.settings.require_write(AREA_OF_KIND[kind])
    # Everything is checked first, so that a typo doesn't leave half of the work done
    project.forget(kind)
    plans = []
    new_default = None
    for request in entries:
        existing_entry = request.pop("entry", "")
        fields = _translate(project, kind, request)
        is_default = fields.pop("isDefault", None)
        plan = EntryPlan(project, kind, existing_entry, fields)
        _complete_new_stage(project, plan)
        plans.append(plan)
        if is_default is False or (is_default and new_default):
            raise InvalidInputError(
                "Set 'default' to true for exactly one entry. The old one loses it."
            )
        new_default = plan if is_default else new_default
    check_names_are_unique(project, kind, plans)

    defaults = {} if kind == "design element type" else {"color": DEFAULT_COLOR}
    lines = []
    with ChangeSet(project) as change:
        for plan in plans:
            item, line = plan.carry_out(change, defaults)
            lines.append(line)
            if plan is new_default:
                lines += _choose_default(change, item)
    return change.report(*lines)


def _translate(project: Project, kind: str, request: dict) -> dict:
    """Translate the inputs for one entry into what Hack'n'Plan expects."""
    if "color" in request and kind == "design element type":
        raise InvalidInputError("Design element types have no color here.")
    fields = {}
    for name, value in request.items():
        only_kind, field = SPECIAL_INPUTS.get(name, (kind, name))
        if only_kind != kind:
            raise InvalidInputError(f"Only a {only_kind} can have '{name}'.")
        fields[field] = value
    if "status" in fields:
        fields["status"] = _find_status(project, fields["status"])
    return fields


def _find_status(project: Project, wanted: str) -> str:
    """Return a status the way Hack'n'Plan writes it."""
    known = _known_statuses(project)
    for status in known:
        if normalize(status) == normalize(wanted):
            return status
    raise InvalidInputError(f"There is no status '{wanted}'. Known: {', '.join(known)}")


def _known_statuses(project: Project) -> list[str]:
    """Return every status that a stage can have.

    The API reference doesn't list them. But every project has a stage with each status.
    """
    statuses = [str(stage.get("status")) for stage in project.entries("stage")]
    return list(dict.fromkeys(statuses))


def _complete_new_stage(project: Project, plan: EntryPlan) -> None:
    """Add what Hack'n'Plan needs for a new stage. Everything else stays as it is.

    Without an icon, Hack'n'Plan answers with error 500. The API reference has no list
    of icons, so the new stage gets the one of a stage with the same status.
    """
    if plan.kind != "stage" or plan.item is not None:
        return
    if "status" not in plan.fields:
        known = ", ".join(_known_statuses(project))
        raise InvalidInputError(f"A new stage needs a 'status'. Known: {known}")
    plan.fields.setdefault("isUnblocker", is_closed_stage(plan.fields))
    plan.fields["icon"] = next(
        (
            stage["icon"]
            for stage in project.entries("stage")
            if stage.get("icon") and stage["status"] == plan.fields["status"]
        ),
        DEFAULT_ICON,
    )


def _choose_default(change: ChangeSet, level: dict) -> list[str]:
    """Preselect an importance level for new tasks. The old one loses this."""
    project = change.project
    kind = "importance level"
    level_id = id_of_item(kind, level)
    old_ids = [
        id_of_item(kind, entry)
        for entry in project.entries(kind)
        if entry.get("isDefault")
    ]
    if old_ids == [level_id]:
        return []
    project.api.patch(item_path(project, kind, level_id), {"isDefault": True})
    project.forget(kind)
    # There always has to be one, so taking this back means choosing the old one again
    undo_steps = [
        {
            "set": kind,
            "id": old_id,
            "old": {"isDefault": True},
            "new": {"isDefault": False},
        }
        for old_id in old_ids
    ]
    text = f"{level['name']} is preselected for new tasks now"
    change.record(f"{kind} {level_id}", text, *undo_steps)
    return [text]


def _read_texts(project: Project) -> dict[str, str]:
    """Return the texts of a project as they are now."""
    data = project.api.get(project.path)
    return {field: data.get(field) or "" for field in ("description", "generalInfo")}


@undoes("project_texts")
def _restore_texts(project: Project, step: dict, text: str) -> str:
    """Put the old texts back, except for those that somebody has changed since."""
    current = _read_texts(project)
    old = {
        field: step["old"][field]
        for field, value in step["new"].items()
        if current[field] == value
    }
    if not old:
        return f"Left alone because it was changed since: {text}"
    project.api.patch(project.path, old)
    return f"Taken back: {text}"
