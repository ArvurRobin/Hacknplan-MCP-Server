"""The tool that invites people to a project. roles.py changes what they may do.

Removing somebody isn't possible with this server on purpose.
"""

from __future__ import annotations

import re

from hacknplan_mcp.changes import ChangeSet
from hacknplan_mcp.errors import ConflictError, InvalidInputError
from hacknplan_mcp.project import Project
from hacknplan_mcp.schema import boolean, string
from hacknplan_mcp.tools.registry import Tool


@Tool(
    title="Invite a member",
    access="write",
    areas=("members.invitations",),
    inputs={
        "email": string(),
        "role": string("Name of a role in this project"),
        "guest": boolean("Invite as a guest. Default: false"),
    },
    required=("email",),
    only_adds=True,
    contacts_people=True,
)
def invite_member(
    project: Project, email: str, role: str = "", guest: bool = False
) -> str:
    """Invite somebody to the project by email.

    Use it only when the user asked for it and gave you the address. The invitation goes
    out immediately, and neither the invitation nor the member can be removed here.
    """
    email = email.strip()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise InvalidInputError(f"'{email}' is not an email address.")
    body = {"email": email, "isAdmin": False, "isGuest": guest}
    role_id = None
    if role.strip():
        role_id = find_harmless_role(project, role)
    elif not guest:
        _check_no_role_is_needed(project)
    if role_id is not None:
        body["roleId"] = role_id

    invited_as = "as a guest" if guest else "as a member"
    if role_id is not None:
        invited_as += f" with the role {project.name_of('role', role_id)}"
    with ChangeSet(project) as change:
        try:
            answer = project.api.post(f"{project.path}/users", body)
        except ConflictError:
            raise InvalidInputError(
                f"{email} is already a member, or the workspace has no free seat."
            ) from None
        change.record(f"member {email}", f"Invited {email} {invited_as}")
    project.forget("members")

    # Hack'n'Plan only answers with a member if the address already had an account
    if isinstance(answer, dict) and answer.get("user"):
        return change.report(f"Added {email} to {project.name} {invited_as}")
    return change.report(f"Hack'n'Plan is inviting {email} by email {invited_as}")


def find_harmless_role(project: Project, wanted: str) -> int:
    """Find a role by its name or id. Roles with admin rights are not allowed."""
    role_id = project.id_of("role", wanted)
    for entry in project.entries("role"):
        if entry["roleId"] == role_id and entry.get("isAdmin"):
            raise InvalidInputError(
                f"The role {entry['name']} has admin rights. Those can only be given "
                "or changed in Hack'n'Plan itself."
            )
    return role_id


def _check_no_role_is_needed(project: Project) -> None:
    """Ask for a role if the project has any that can be given to a new member."""
    project.settings.require_read("members.roles")
    roles = project.entries("role")
    names = [entry["name"] for entry in roles if not entry.get("isAdmin")]
    if names:
        raise InvalidInputError(f"Which role? Available: {', '.join(names)}.")
