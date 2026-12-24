"""What the tests of the tools have in common."""

from __future__ import annotations

import os
import tempfile
import unittest

import hacknplan_mcp.tools  # noqa: F401 (fills the list of tools)
from hacknplan_mcp import undo_log
from hacknplan_mcp.context import Context
from hacknplan_mcp.permissions import AREAS
from hacknplan_mcp.settings import Settings
from hacknplan_mcp.tools.registry import TOOLS
from tests.fake_hacknplan import FakeHackNPlan

CONFIG = """\
[hacknplan]
api_key = test
[access]
secret_key = only-for-tests-xxxxxxxxxxxxxxxxxxxx
[undo]
remove_new_items = yes
"""


# The AI may change everything inside of a project, but not the project itself
EVERYTHING_BUT_DELETING = {
    area: "write"
    for area in AREAS
    if area.startswith(("tasks.", "planning.", "design_model."))
    and not area.endswith(".attachments")
}
EVERYTHING_BUT_DELETING["tasks.subtasks"] = "delete"


class ToolTest(unittest.TestCase):
    """Prepares a project and an empty undo log for every test."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        old_folder = undo_log.DATA_FOLDER
        self.addCleanup(setattr, undo_log, "DATA_FOLDER", old_folder)
        undo_log.DATA_FOLDER = folder.name
        config_file = os.path.join(folder.name, "config.ini")
        with open(config_file, "w", encoding="utf-8") as file:
            file.write(CONFIG)
        settings = Settings(config_file)
        settings.permissions.update(EVERYTHING_BUT_DELETING)
        self.context = Context(settings)
        self.api = self.context.api = FakeHackNPlan()

    def allow(self, level: str, *areas: str) -> None:
        """Set the level of these areas, or of all areas that accept it."""
        for area in areas or AREAS:
            if level in AREAS[area].levels:
                self.context.settings.permissions[area] = level

    def run_tool(self, name: str, /, **arguments) -> str:
        """Call a tool the way the AI does."""
        return TOOLS[name].run(self.context, arguments)

    def update_task(self, task_id: int, **changes) -> str:
        """Change one task."""
        return self.run_tool("update_tasks", tasks=[{"id": task_id, **changes}])
