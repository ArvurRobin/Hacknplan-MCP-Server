"""Everything the tools need to do their work."""

from __future__ import annotations

from hacknplan_mcp.api_client import HackNPlanApi
from hacknplan_mcp.cache import ExpiringCache
from hacknplan_mcp.errors import InvalidInputError
from hacknplan_mcp.matching import find_match
from hacknplan_mcp.project import Project
from hacknplan_mcp.settings import Settings
from hacknplan_mcp.text import normalize
from hacknplan_mcp.undo_log import UndoLog


class Context:
    """The connection to Hack'n'Plan, the undo log and the projects the AI may use."""

    def __init__(self, settings: Settings) -> None:
        """Nothing is requested before it's needed."""
        self.settings = settings
        self.api = HackNPlanApi(settings.api_url, settings.api_key)
        self.undo_log = UndoLog(settings.remembered_changes)
        self._cache = ExpiringCache()

    def projects(self) -> list[Project]:
        """Return the projects that config.ini allows."""
        return self._cache.get("projects", self._load_projects)

    def find_project(self, wanted: str | None) -> Project:
        """Find a project by name or id. Without one, the default project is meant."""
        projects = self.projects()
        wanted = wanted or self.settings.default_project
        if not wanted and len(projects) == 1:
            return projects[0]
        if not wanted:
            names = ", ".join(project.name for project in projects) or "none"
            raise InvalidInputError(f"Which project? Available: {names}.")
        candidates = [(project.id, project.name) for project in projects]
        project_id = find_match("project", candidates, wanted)
        return next(project for project in projects if project.id == project_id)

    def forget_everything(self) -> None:
        """Read projects and names again next time."""
        self._cache.clear()

    def _load_projects(self) -> list[Project]:
        """Read all projects and leave out the ones the AI may not use."""
        allowed = {normalize(name) for name in self.settings.projects}
        return [
            Project(self, data)
            for data in self.api.get_list("/projects")
            if not allowed
            or normalize(data["name"]) in allowed
            or str(data["id"]) in allowed
        ]
