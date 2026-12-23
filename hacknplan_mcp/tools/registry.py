"""The list of tools. Every tool adds itself with the @tool decorator."""

from __future__ import annotations

from collections.abc import Callable

from hacknplan_mcp.context import Context
from hacknplan_mcp.schema import check_input, record, string
from hacknplan_mcp.settings import Settings

PROJECT_INPUT = string("Name or id. Leave out for the default project.")

TOOLS: dict[str, Tool] = {}


class Tool:
    """A function that Claude can call, and what Claude is told about it."""

    def __init__(
        self,
        function: Callable,
        *,
        title: str,
        access: str,
        areas: tuple[str, ...],
        schema: dict,
        needs_project: bool,
        only_adds: bool,
        contacts_people: bool,
    ) -> None:
        """Take over the settings of the decorator."""
        self.name = function.__name__
        self.description = " ".join((function.__doc__ or "").split())
        self.title = title
        self.schema = schema
        self._function = function
        self._access = access
        self._areas = areas
        self._needs_project = needs_project
        self._only_adds = only_adds
        self._contacts_people = contacts_people

    @property
    def is_read_only(self) -> bool:
        """Return whether the tool never changes anything."""
        return self._access == "read"

    def is_allowed(self, settings: Settings) -> bool:
        """Return whether config.ini lets Claude use this tool."""
        if self._access == "delete" and settings.delete_mode != "yes":
            return False
        if self.is_read_only:
            return not self._areas or any(map(settings.can_read, self._areas))
        return any(map(settings.can_write, self._areas or settings.permissions))

    def describe(self) -> dict:
        """Return the entry for the tool list that Claude gets."""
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


def tool(
    *,
    title: str,
    access: str = "read",
    areas: tuple[str, ...] = (),
    inputs: dict | None = None,
    required: tuple[str, ...] = (),
    needs_project: bool = True,
    only_adds: bool = False,
    contacts_people: bool = False,
) -> Callable:
    """Turn a function into a tool.

    The docstring of the function is what Claude reads about the tool, so it's written
    for both of you. The function gets the project as its first argument, or the context
    if 'needs_project' is off. The other arguments are the inputs by their name.

    'access' is read, write or delete. 'areas' are areas from [permissions] in
    config.ini. The tool is offered if one of them allows this kind of access.
    """
    properties = {"project": PROJECT_INPUT} if needs_project else {}
    schema = record({**properties, **(inputs or {})}, required)

    def register(function: Callable) -> Callable:
        TOOLS[function.__name__] = Tool(
            function,
            title=title,
            access=access,
            areas=areas,
            schema=schema,
            needs_project=needs_project,
            only_adds=only_adds,
            contacts_people=contacts_people,
        )
        return function

    return register


def allowed_tools(settings: Settings) -> dict[str, Tool]:
    """Return the tools that config.ini allows. Claude doesn't even see the others."""
    allowed = [entry for entry in TOOLS.values() if entry.is_allowed(settings)]
    allowed.sort(key=lambda entry: not entry.is_read_only)
    return {entry.name: entry for entry in allowed}
