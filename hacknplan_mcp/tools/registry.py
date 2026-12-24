"""The list of tools. Every tool adds itself with the @Tool decorator."""

from __future__ import annotations

from collections.abc import Callable

from hacknplan_mcp.context import Context
from hacknplan_mcp.schema import check_input, record, string
from hacknplan_mcp.settings import Settings

PROJECT_INPUT = string("Name or id. Leave out for the default project.")

TOOLS: dict[str, Tool] = {}


class Tool:
    """Turns a function into a tool that the AI can call.

    The docstring of the function is what the AI reads about the tool, so it's written
    for the AI and for you. The function gets the project as its first argument, or the
    context if 'needs_project' is off. The other arguments are the inputs by their name.

    'access' is read, write or delete. 'areas' are areas from permissions.py. The tool
    is offered if config.ini allows this kind of access in one of them. If it has more
    than one area, the function has to check which one a request is about.
    """

    def __init__(
        self,
        *,
        title: str,
        access: str = "read",
        areas: tuple[str, ...] = (),
        inputs: dict | None = None,
        required: tuple[str, ...] = (),
        needs_project: bool = True,
        only_adds: bool = False,
        contacts_people: bool = False,
    ) -> None:
        """Take over what is written behind @Tool."""
        project_input = {"project": PROJECT_INPUT} if needs_project else {}
        self.schema = record({**project_input, **(inputs or {})}, required)
        self.title = title
        self._access = access
        self._areas = areas
        self._needs_project = needs_project
        self._only_adds = only_adds
        self._contacts_people = contacts_people

    def __call__(self, function: Callable) -> Callable:
        """Take over the function below @Tool and add the tool to the list."""
        self.name = function.__name__
        self.description = " ".join((function.__doc__ or "").split())
        self._function = function
        TOOLS[self.name] = self
        return function

    @property
    def is_read_only(self) -> bool:
        """Return whether the tool never changes anything."""
        return self._access == "read"

    def is_allowed(self, settings: Settings) -> bool:
        """Return whether config.ini lets the AI use this tool."""
        if self.is_read_only and not self._areas:
            return True
        checks = {
            "read": settings.can_read,
            "write": settings.can_write,
            "delete": settings.can_delete,
        }
        return any(map(checks[self._access], self._areas or settings.permissions))

    def describe(self) -> dict:
        """Return the entry for the tool list that the AI gets."""
        return {
            "name": self.name,
            "title": self.title,
            "description": self.description,
            "inputSchema": self.schema,
            "annotations": {
                "title": self.title,
                "readOnlyHint": self.is_read_only,
                "destructiveHint": not self.is_read_only and not self._only_adds,
                "openWorldHint": self._contacts_people,
            },
        }

    def run(self, context: Context, arguments: object) -> str | list[dict]:
        """Check the input and call the function."""
        checked = check_input(self.schema, arguments)
        if self._needs_project:
            project = context.find_project(checked.pop("project", None))
            return self._function(project, **checked)
        return self._function(context, **checked)


def allowed_tools(settings: Settings) -> dict[str, Tool]:
    """Return the tools that config.ini allows. The AI doesn't even see the others."""
    allowed = [entry for entry in TOOLS.values() if entry.is_allowed(settings)]
    allowed.sort(key=lambda entry: not entry.is_read_only)
    return {entry.name: entry for entry in allowed}
