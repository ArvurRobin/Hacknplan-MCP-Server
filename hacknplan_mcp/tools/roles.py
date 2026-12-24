"""Tools for roles, which decide what the members of a project may do.

They are only offered if [permissions.members] in config.ini allows it. Admin rights are
off limits: nobody gets them here, nobody loses them, and roles that have them can't be
changed.
"""

from __future__ import annotations

from hacknplan_mcp.changes import ChangeSet
from hacknplan_mcp.errors import ApiError, InvalidInputError
from hacknplan_mcp.items import item_label, item_path
from hacknplan_mcp.matching import find_match
from hacknplan_mcp.project import Project
from hacknplan_mcp.schema import array, record, string
from hacknplan_mcp.text import nested, summarize_changes
from hacknplan_mcp.tools.members import find_harmless_role
from hacknplan_mcp.tools.named_entries import EntryPlan, check_names_are_unique
from hacknplan_mcp.tools.registry import Tool
from hacknplan_mcp.undo import restore_value, undoes

# Level -> what Hack'n'Plan calls it. Everything that isn't mentioned is forbidden
LEVELS = {
    "none": {"canRead": False, "canUpdate": False, "canWrite": False},
    "read": {"canRead": True, "canUpdate": False, "canWrite": False},
    "update": {"canRead": True, "canUpdate": True, "canWrite": False},
    "write": {"canRead": True, "canUpdate": True, "canWrite": True},
}
ACCESS_INPUT = record(
    {
        "to": string("A category, 'Design model' or another section of the project"),
        "level": string(
            "update (only for categories): tasks assigned to the member",
            choices=tuple(LEVELS),
        ),
    },
    required=("to", "level"),
)


@Tool(
    title="Create or change a role",
    access="write",
    areas=("members.roles",),
    inputs={
        "role": string("Existing role, name or id"),
        "name": string("New name"),
        "access": array(ACCESS_INPUT, "Only what should change"),
    },
)
def save_role(
    project: Project, role: str = "", access: list[dict] | None = None, **name: str
) -> str:
    """Create a role, or change what the members with an existing 'role' may do.

    Use it only when the user asked for it. Roles with admin rights can't be created or
    changed here.
    """
    project.forget("role")
    if role.strip():
        find_harmless_role(project, role)
    plan = EntryPlan(project, "role", role, name)
    check_names_are_unique(project, "role", [plan])
    for entry in access or []:
        _check_level(project, entry)
    with ChangeSet(project) as change:
        item, line = plan.carry_out(change, {"isAdmin": False})
        lines = [line]
        if access:
            lines.append(_change_access(change, item, access))
    return change.report(*lines)


@Tool(
    title="Give a member another role",
    access="write",
    areas=("members.member_roles",),
    inputs={"member": string("Name of the member"), "role": string()},
    required=("member", "role"),
)
def set_member_role(project: Project, member: str, role: str) -> str:
    """Give a member of the project another role.

    Use it only when the user asked for it. Admins and guests can't be changed here, and
    roles with admin rights can't be given to anybody.
    """
    project.forget("members")
    project.forget("role")
    role_id = find_harmless_role(project, role)
    user_id = project.member_id(member)
    entry = _find_member(project, user_id)
    username = entry["user"]["username"]
    if entry.get("isAdmin") or entry.get("isGuest"):
        status = "an admin" if entry.get("isAdmin") else "a guest"
        raise InvalidInputError(
            f"{username} is {status}. That can only be changed in Hack'n'Plan itself."
        )
    old_id = nested(entry, "role", "roleId")
    role_name = project.name_of("role", role_id)
    if old_id == role_id:
        return f"{username} has the role {role_name} already."

    text = f"{username} has the role {role_name} now"
    # Without an old role, the member had rights of their own, and Hack'n'Plan doesn't
    # show all of them. So they can't be restored
    undo_steps = [{"member_role": user_id, "old": old_id, "new": role_id}]
    with ChangeSet(project) as change:
        _write_member_role(project, user_id, role_id)
        change.record(f"member {username}", text, *(undo_steps if old_id else []))
    return change.report(text)


def _check_level(project: Project, entry: dict) -> None:
    """Only categories know the level 'update'."""
    if entry["level"] == "update":
        project.id_of("category", entry["to"])


def _change_access(change: ChangeSet, role: dict, access: list[dict]) -> str:
    """Change what a role may do, and leave everything else as it is."""
    project = change.project
    role_id = role["roleId"]
    old = _read_permissions(project, role)
    new = {
        "categoryPermissions": [dict(e) for e in old["categoryPermissions"]],
        "gameDesignModelPermissions": dict(old["gameDesignModelPermissions"]),
        "featurePermissions": [dict(e) for e in old["featurePermissions"]],
    }
    targets = _name_targets(project, new)
    notes = []
    for entry in access:
        names = [(number, name) for number, (name, _) in enumerate(targets)]
        name, target = targets[find_match("section", names, entry["to"])]
        level = LEVELS[entry["level"]]
        target.update({right: level[right] for right in target if right in level})
        notes.append(f"{name}: {entry['level']}")
    if new == old:
        return summarize_changes(role["name"], [])
    project.api.patch(item_path(project, "role", role_id), {"permissions": new})
    project.forget("role")
    note = f"access changed ({', '.join(notes)})"
    undo_step = {"role_access": role_id, "old": old, "new": new}
    change.record_note("role", role, note, undo_step)
    return f"{item_label('role', role)}: {note}"


def _name_targets(project: Project, permissions: dict) -> list[tuple[str, dict]]:
    """Return everything a role can have access to, with its name."""
    targets = [("Design model", permissions["gameDesignModelPermissions"])]
    for entry in permissions["categoryPermissions"]:
        targets.append((project.name_of("category", entry["categoryId"]), entry))
    for entry in permissions["featurePermissions"]:
        targets.append((entry["name"], entry))
    return targets


def _read_permissions(project: Project, role: dict) -> dict:
    """Return everything that a role may do, the way a change needs it.

    When a role is read, Hack'n'Plan leaves out the sections of the project. It only
    shows them in the answer to a change. So this "changes" the name to what it is.
    Without knowing everything, a change could take away rights by accident.
    """
    path = item_path(project, "role", role["roleId"])
    answer = project.api.patch(path, {"name": role["name"]})
    parts = ("categoryAccess", "designAccess", "featureAccess")
    if not isinstance(answer, dict) or not all(answer.get(part) for part in parts):
        raise ApiError(
            "Hack'n'Plan doesn't show everything that this role may do, so its access "
            "is left alone. Please change it in Hack'n'Plan itself."
        )
    categories, design_model, features = (answer[part] for part in parts)
    rights = tuple(LEVELS["none"])
    return {
        "categoryPermissions": [
            {field: entry[field] for field in ("categoryId", *rights)}
            for entry in categories
        ],
        "gameDesignModelPermissions": _section_rights(design_model),
        "featurePermissions": [_section_rights(entry) for entry in features],
    }


def _section_rights(entry: dict) -> dict:
    """Return the rights for one section of the project."""
    return {field: entry[field] for field in ("id", "name", "canRead", "canWrite")}


def _find_member(project: Project, user_id: int) -> dict:
    """Return the membership of a user."""
    for member in project.members():
        if member["user"]["id"] == user_id:
            return member
    raise InvalidInputError(f"There is no member {user_id} any more.")


def _write_member_role(project: Project, user_id: int, role_id: int) -> None:
    """Save the role of a member."""
    project.api.patch(f"{project.path}/users/{user_id}", {"roleId": role_id})
    project.forget("members")


@undoes("role_access")
def _restore_access(project: Project, step: dict, text: str) -> str:
    """Give a role its old rights back."""
    role_id = step["role_access"]
    find_harmless_role(project, str(role_id))
    role = next(r for r in project.entries("role") if r["roleId"] == role_id)
    path = item_path(project, "role", role_id)
    return restore_value(
        _read_permissions(project, role),
        step,
        lambda old: project.api.patch(path, {"permissions": old}),
        text,
    )


@undoes("member_role")
def _restore_member_role(project: Project, step: dict, text: str) -> str:
    """Give a member the old role back. It may have got admin rights since then."""
    project.forget("members")
    project.forget("role")
    find_harmless_role(project, str(step["old"]))
    user_id = step["member_role"]
    return restore_value(
        nested(_find_member(project, user_id), "role", "roleId"),
        step,
        lambda role_id: _write_member_role(project, user_id, role_id),
        text,
    )
