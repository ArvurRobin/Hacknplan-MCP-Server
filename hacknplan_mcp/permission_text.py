"""Writes the permissions the way they are in config.ini, with all explanations.

'server.py permissions' prints them. The config.ini in the repository has the same text,
and a test makes sure that it stays that way.
"""

from __future__ import annotations

from hacknplan_mcp.permissions import AREAS

INTRODUCTION = """\
# ============================================================================
#  Permissions: what the AI may do
#
#    off      no access, the AI doesn't get to see it
#    read     the AI can look at it
#    write    the AI can also create and change it
#    delete   the AI can also delete it
#
#  Each line lists the words that it accepts. If a line is missing, "read" applies,
#  or "off" where "read" isn't possible.
# ============================================================================"""

# What the config.ini of a new installation allows
NEW_INSTALLATION = {
    "tasks.tasks": "write",
    "tasks.subtasks": "delete",
    "tasks.assigned_members": "write",
    "tasks.comments": "write",
    "tasks.logged_time": "write",
    "tasks.attachments": "read",
    "tasks.tags": "write",
    "planning.boards": "write",
    "planning.milestones": "write",
    "design_model.design_elements": "write",
    "design_model.comments": "write",
    "design_model.attachments": "read",
    "project.description": "read",
    "project.stages": "read",
    "project.categories": "read",
    "project.importance_levels": "read",
    "project.design_element_types": "read",
    "project.new_projects": "off",
    "members.members": "read",
    "members.invitations": "write",
    "members.roles": "read",
    "members.member_roles": "read",
}

EXPLANATIONS = {
    "tasks.tasks": """\
Tasks and user stories: title, description, board, stage, dates, dependencies and so
on. If this is off, everything about tasks is off, except for the list of tags.""",
    "tasks.subtasks": """\
The checklist inside of a task. A deleted subtask can be brought back completely.""",
    "tasks.assigned_members": "Who works on a task. write = the AI can assign members.",
    "tasks.comments": "Comments on tasks. Only your own comments can be changed.",
    "tasks.logged_time": "Logged time. It's always booked on the owner of the API key.",
    "tasks.attachments": """\
Files on tasks. write = the AI can also attach new text files, images, PDF files and
sounds.""",
    "tasks.tags": """\
The list of tags in the project. To put existing tags on tasks, the AI needs "read"
here and "write" for tasks.""",
    "planning.boards": """\
Boards. To put tasks on a board, the AI needs "read" here and "write" for tasks.""",
    "planning.milestones": "Milestones.",
    "design_model.design_elements": """\
The elements of the game design model. If this is off, the next two are off as well.""",
    "design_model.comments": """\
Comments on design elements. Only your own comments can be changed.""",
    "design_model.attachments": "Files on design elements. write = attach new ones.",
    "project.description": "The description and the general info of the project.",
    "project.stages": """\
These four lists are always visible, because nothing works without their names.
write = the AI can add and change entries.""",
    "project.new_projects": "Creating projects. The server can't delete them again.",
    "members.members": """\
The list of members. If it's off, names still appear where somebody has written
something or is assigned to a task.""",
    "members.invitations": """\
Inviting somebody by email. Nobody can be removed, whatever you choose here.""",
    "members.roles": """\
Roles and what they allow. Roles with admin rights can't be changed or given to anybody,
whatever you choose here and in the next line.""",
    "members.member_roles": """\
Which member has which role. write = the AI can give a member another role.""",
}


def permission_text(levels: dict[str, str]) -> str:
    """Return the sections for config.ini with these levels."""
    lines = [INTRODUCTION]
    current_group = ""
    for area, (accepted, _) in AREAS.items():
        group, _, name = area.partition(".")
        if group != current_group:
            lines += ["", "", f"[permissions.{group}]"]
            current_group = group
        if area in EXPLANATIONS:
            lines.append("")
            lines += [f"# {line}" for line in EXPLANATIONS[area].splitlines()]
            lines.append(f"#   {', '.join(accepted[:-1])} or {accepted[-1]}")
        lines.append(f"{name} = {levels[area]}")
    return "\n".join(lines)
