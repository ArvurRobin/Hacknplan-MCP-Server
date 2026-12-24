"""What the AI may do: the areas of config.ini and their levels.

An area is written as 'group.name'. The group is a section of config.ini, and the name
is a line in it: 'tasks.comments' is the line 'comments' in [permissions.tasks].
"""

from __future__ import annotations

import re
from collections import namedtuple

# Every level includes the ones before it
LEVELS = ("off", "read", "write", "delete")

# 'levels' are the ones that the area accepts. Without its 'parent', an area makes no
# sense: if the AI can't see tasks, it can't see their comments either.
Area = namedtuple("Area", "levels parent", defaults=(None,))

AREAS = {
    "tasks.tasks": Area(LEVELS),
    "tasks.subtasks": Area(LEVELS, "tasks.tasks"),
    "tasks.assigned_members": Area(("off", "read", "write"), "tasks.tasks"),
    "tasks.comments": Area(LEVELS, "tasks.tasks"),
    "tasks.logged_time": Area(LEVELS, "tasks.tasks"),
    "tasks.attachments": Area(("off", "read", "write"), "tasks.tasks"),
    "tasks.tags": Area(LEVELS),
    "planning.boards": Area(LEVELS),
    "planning.milestones": Area(LEVELS),
    "design_model.design_elements": Area(LEVELS),
    "design_model.comments": Area(LEVELS, "design_model.design_elements"),
    "design_model.attachments": Area(
        ("off", "read", "write"), "design_model.design_elements"
    ),
    "project.description": Area(("off", "read", "write")),
    "project.stages": Area(("read", "write")),
    "project.categories": Area(("read", "write")),
    "project.importance_levels": Area(("read", "write")),
    "project.design_element_types": Area(("read", "write")),
    "project.new_projects": Area(("off", "write")),
    "members.members": Area(("off", "read")),
    "members.invitations": Area(("off", "write")),
    "members.roles": Area(("off", "read", "write")),
    "members.member_roles": Area(("off", "read", "write")),
}

# Kinds of items (see items.py) -> their area
AREA_OF_KIND = {
    "task": "tasks.tasks",
    "tag": "tasks.tags",
    "board": "planning.boards",
    "milestone": "planning.milestones",
    "design element": "design_model.design_elements",
    "stage": "project.stages",
    "category": "project.categories",
    "importance level": "project.importance_levels",
    "design element type": "project.design_element_types",
    "role": "members.roles",
}

# The single section [permissions] that config.ini had before 1.8.0
OLD_LEVELS = {
    "tasks": ("off", "read", "write"),
    "boards": ("off", "read", "write"),
    "milestones": ("off", "read", "write"),
    "design_model": ("off", "read", "write"),
    "members": ("read", "write"),
    "attachments": ("off", "read", "write"),
    "project_settings": ("read", "write"),
    "roles": ("read", "write"),
    "new_projects": ("off", "write"),
}
OLD_DELETE_MODES = ("no", "undo", "yes")
# Areas -> the old settings that decided about them. The lowest one counts
OLD_SETTINGS = {
    "tasks.tasks": ("tasks",),
    "tasks.subtasks": ("tasks",),
    "tasks.assigned_members": ("tasks",),
    "tasks.comments": ("tasks",),
    "tasks.logged_time": ("tasks",),
    "tasks.attachments": ("tasks", "attachments"),
    "tasks.tags": ("tasks",),
    "planning.boards": ("boards",),
    "planning.milestones": ("milestones",),
    "design_model.design_elements": ("design_model",),
    "design_model.comments": ("design_model",),
    "design_model.attachments": ("design_model", "attachments"),
    "project.description": ("project_settings",),
    "project.stages": ("project_settings",),
    "project.categories": ("project_settings",),
    "project.importance_levels": ("project_settings",),
    "project.design_element_types": ("project_settings",),
    "project.new_projects": ("new_projects",),
    "members.members": ("members",),
    "members.invitations": ("members",),
    "members.roles": ("roles",),
    "members.member_roles": ("roles",),
}

# Parts of tasks and design elements: how their addresses in the API end -> their name
_PARTS = {
    "subtasks": "subtasks",
    "users": "assigned_members",
    "comments": "comments",
    "worklogs": "logged_time",
    "attachments": "attachments",
}
_PART_PATH = re.compile(rf"/(workitem|designelement)s?/\d+/({'|'.join(_PARTS)})(/|$)")


def careful_level(levels: tuple[str, ...]) -> str:
    """Return what applies if a line is missing: only reading, if that is possible."""
    return "read" if "read" in levels else "off"


def area_of_part(kind: str, part: str) -> str:
    """Return the area for a part of an item: 'design element', 'comments'."""
    group, _, _ = AREA_OF_KIND[kind].partition(".")
    return f"{group}.{part}"


def translate_old_levels(old: dict[str, str], delete_mode: str) -> dict[str, str]:
    """Return the level of every area for a config.ini from before 1.8.0.

    The AI may do the same as before. That is why subtasks get 'delete': whoever could
    change tasks could always delete their subtasks.
    """
    levels = {}
    for area, settings in OLD_SETTINGS.items():
        level = min((old[name] for name in settings), key=LEVELS.index)
        may_delete = delete_mode == "yes" or area == "tasks.subtasks"
        if level == "write" and may_delete:
            level = "delete"
        # Some areas don't have this level. Then it's the next lower one
        accepted = AREAS[area].levels
        while level not in accepted:
            level = LEVELS[LEVELS.index(level) - 1]
        levels[area] = level
    return levels


def areas_of_entry(entry: dict) -> set[str]:
    """Return which areas an entry of the undo log belongs to.

    The log only knows the item, for example 'task 17'. Whether it was about a comment
    or something else can be seen from the addresses in its steps.
    """
    kind, _, _ = entry["item"].rpartition(" ")
    areas = {_area_of_step(kind, step) for step in entry["steps"]}
    if not entry["steps"]:
        areas = {"members.members" if kind == "member" else AREA_OF_KIND.get(kind, "")}
    return areas - {""}


def _area_of_step(kind: str, step: dict) -> str:
    """Return the area of a single step, or an empty text if it has none."""
    if "member_role" in step:
        return "members.member_roles"
    if "project_texts" in step:
        return "project.description"
    # The address is either the 'path' or, in all other types, the first value
    part = _PART_PATH.search(str(step.get("path") or next(iter(step.values()))))
    if part:
        owner = "task" if part[1] == "workitem" else "design element"
        return area_of_part(owner, _PARTS[part[2]])
    return AREA_OF_KIND.get(kind, "")
