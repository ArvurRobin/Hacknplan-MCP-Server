"""Changes the project itself and what its members may do."""

from __future__ import annotations

import copy
import unittest

from hacknplan_mcp.errors import ApiError, InvalidInputError
from hacknplan_mcp.project import Project
from hacknplan_mcp.tools.registry import allowed_tools
from tests.tool_test import ToolTest

NEW_AREAS = {"project_settings": "write", "roles": "write", "new_projects": "write"}


class PermissionTest(ToolTest):
    """An update must not give the AI more power by itself."""

    def test_everything_new_is_off(self):
        powerful = {
            "save_project",
            "save_project_list",
            "save_role",
            "set_member_role",
            "create_project",
            "upload_attachment",
        }
        settings = self.context.settings
        self.assertEqual(powerful & allowed_tools(settings).keys(), set())
        settings.permissions.update(NEW_AREAS, attachments="write")
        self.assertEqual(powerful - allowed_tools(settings).keys(), set())

    def test_undo_needs_the_permission_as_well(self):
        self.context.settings.permissions.update(NEW_AREAS)
        self.run_tool("save_project", description="New")
        self.context.settings.permissions["project_settings"] = "read"
        with self.assertRaisesRegex(InvalidInputError, "config.ini"):
            self.run_tool("undo_change")


class SettingsToolTest(ToolTest):
    """Allows everything."""

    def setUp(self):
        super().setUp()
        self.context.settings.permissions.update(NEW_AREAS)


class ProjectTest(SettingsToolTest):
    """The texts of a project, new projects, and units."""

    def test_texts(self):
        self.run_tool("save_project", description="", info="Rules")
        self.assertIn("General info:\nRules", self.run_tool("get_project"))
        self.api.project["generalInfo"] = "Changed by somebody else"
        self.run_tool("undo_change")
        expected = {"description": "A game", "generalInfo": "Changed by somebody else"}
        self.assertEqual(self.api.project, expected)

    def test_new_project(self):
        answer = self.run_tool(
            "create_project", name="RPG", estimates_in="days", hours_per_day=6
        )
        self.assertIn("Created project RPG (id 101)", answer)
        self.assertIn("can't be taken back", answer)
        self.assertNotIn("config.ini", answer)
        (body,) = self.api.new_projects
        self.assertEqual((body["costMetric"], body["hoursPerDay"]), ("Days", 6))
        with self.assertRaises(InvalidInputError):
            self.run_tool("create_project", name="test")

    def test_new_project_that_is_not_allowed_yet(self):
        self.context.settings.projects = ["Test"]
        answer = self.run_tool("create_project", name="RPG")
        self.assertIn("has to add 101 to 'projects'", answer)

    def test_units(self):
        for metric, expected in (("Hours", "2 h"), ("Days", "2 h"), ("Points", "2 pt")):
            data = {"id": 1, "name": "Test", "costMetric": metric}
            self.assertEqual(Project(self.context, data).effort(2), expected)


class ListTest(SettingsToolTest):
    """Stages, categories, importance levels and design element types."""

    def save(self, kind: str, *entries: dict) -> str:
        """Create or change entries of a list."""
        return self.run_tool("save_project_list", list=kind, entries=list(entries))

    def test_stage(self):
        self.save("stage", {"name": "Testing", "status": "Created"})
        stage = self.api.lists["stages"][-1]
        self.assertEqual(stage["status"], "created")
        self.assertEqual((stage["color"], stage["icon"]), ("#b3bac5", "calendar"))
        self.assertFalse(stage["isUnblocker"])
        self.save("stage", {"entry": "Testing", "name": "Review", "unblocks": True})
        self.assertEqual((stage["name"], stage["isUnblocker"]), ("Review", True))
        self.run_tool("undo_change")
        self.assertEqual((stage["name"], stage["isUnblocker"]), ("Testing", False))
        self.run_tool("undo_change", change=1)
        self.assertEqual(len(self.api.lists["stages"]), 2)

    def test_closed_stage(self):
        self.save("stage", {"name": "Dropped", "status": "closed"})
        stage = self.api.lists["stages"][-1]
        self.assertEqual((stage["icon"], stage["isUnblocker"]), ("check", True))

    def test_new_entries_in_use_stay(self):
        for kind, name, field in (
            ("category", "categories", "categoryId"),
            ("importance_level", "importancelevels", "importanceLevelId"),
        ):
            with self.subTest(kind):
                self.save(kind, {"name": "New"})
                entry = self.api.lists[name][-1]
                task = self.api.add_task("Task", **{field: entry[field]})
                with self.assertRaisesRegex(InvalidInputError, f"task #{task}"):
                    self.run_tool("undo_change")
                del self.api.tasks[task]
                self.run_tool("undo_change")
                self.assertNotIn(entry, self.api.lists[name])

    def test_rename_type(self):
        self.save("design_element_type", {"entry": "Object", "name": "Thing"})
        self.assertEqual(self.api.lists["designelementtypes"][0]["name"], "Thing")
        self.run_tool("undo_change")
        self.assertEqual(self.api.lists["designelementtypes"][0]["name"], "Object")

    def test_new_type_in_use_stays(self):
        self.save("design_element_type", {"name": "Weapon"})
        type_id = self.api.lists["designelementtypes"][-1]["designElementTypeId"]
        element = self.api.add_element("Rifle", designElementTypeId=type_id)
        with self.assertRaisesRegex(InvalidInputError, "Rifle"):
            self.run_tool("undo_change")
        del self.api.elements[element]
        self.run_tool("undo_change")
        self.assertEqual(len(self.api.lists["designelementtypes"]), 2)

    def test_default_importance(self):
        self.save("importance_level", {"name": "Urgent", "default": True})
        normal, urgent = self.api.lists["importancelevels"]
        self.assertEqual((normal["isDefault"], urgent["isDefault"]), (False, True))
        self.run_tool("undo_change")
        self.assertEqual(self.api.lists["importancelevels"], [normal])
        self.assertTrue(normal["isDefault"])

    def test_mistakes_change_nothing(self):
        before = copy.deepcopy(self.api.lists)
        for kind, *entries in (
            ("stage", {"name": "New"}),
            ("stage", {"name": "New", "status": "sleeping"}),
            ("category", {"name": "New"}, {"name": "Bug"}),
            ("category", {"name": "New"}, {"entry": "Bug", "status": "closed"}),
            ("category", {"entry": "Bug", "color": "red"}),
            ("design_element_type", {"name": "New", "color": "#ffffff"}),
            ("importance_level", {"entry": "Normal", "default": False}),
        ):
            with self.subTest(entries), self.assertRaises(InvalidInputError):
                self.save(kind, *entries)
        self.assertEqual(self.api.lists, before)


class RoleTest(SettingsToolTest):
    """What members may do. Admin rights are never touched."""

    def setUp(self):
        super().setUp()
        self.api.lists["roles"] = [
            {"roleId": 1, "name": "Artist", "isAdmin": False},
            {"roleId": 2, "name": "Boss", "isAdmin": True},
            {"roleId": 3, "name": "Tester", "isAdmin": False},
        ]
        artist, boss, _ = self.api.lists["roles"]
        self.api.members = [
            {"user": {"id": 4, "username": "anna"}, "role": artist},
            {"user": {"id": 5, "username": "robin"}, "isAdmin": True, "role": boss},
            {"user": {"id": 6, "username": "guest"}, "isGuest": True},
            {"user": {"id": 7, "username": "new"}, "role": None},
        ]

    def role_of(self, place: int) -> str:
        """Return the name of a member's role."""
        return self.api.members[place]["role"]["name"]

    def test_member_gets_another_role(self):
        self.run_tool("set_member_role", member="anna", role="Tester")
        self.assertEqual(self.role_of(0), "Tester")
        self.run_tool("undo_change")
        self.assertEqual(self.role_of(0), "Artist")

    def test_member_without_a_role(self):
        answer = self.run_tool("set_member_role", member="new", role="Tester")
        self.assertIn("can't be taken back", answer)

    def test_admin_rights_are_off_limits(self):
        before = copy.deepcopy((self.api.members, self.api.lists))
        for name, arguments in (
            ("set_member_role", {"member": "anna", "role": "Boss"}),
            ("set_member_role", {"member": "robin", "role": "Artist"}),
            ("set_member_role", {"member": "guest", "role": "Artist"}),
            ("save_role", {"role": "Boss", "name": "Bigger boss"}),
            ("save_role", {"role": "2", "access": [{"to": "Bug", "level": "none"}]}),
        ):
            with self.subTest(arguments), self.assertRaises(InvalidInputError):
                self.run_tool(name, **arguments)
        self.assertEqual((self.api.members, self.api.lists), before)

    def test_undo_does_not_give_admin_rights(self):
        self.run_tool("set_member_role", member="anna", role="Tester")
        self.api.lists["roles"][0]["isAdmin"] = True
        with self.assertRaisesRegex(InvalidInputError, "admin rights"):
            self.run_tool("undo_change")
        self.assertEqual(self.role_of(0), "Tester")

    def test_access(self):
        before = copy.deepcopy(self.api.sections)
        access = [
            {"to": "Bug", "level": "update"},
            {"to": "Design model", "level": "write"},
            {"to": "Boards", "level": "none"},
        ]
        self.run_tool("save_role", role="Artist", access=access)
        bug = self.api.category_access[-1]
        self.assertEqual((bug["canUpdate"], bug["canWrite"]), (True, False))
        self.assertTrue(self.api.design_access["canWrite"])
        boards, storage = self.api.sections
        self.assertFalse(boards["canRead"] or boards["canWrite"])
        self.assertEqual(storage, before[1])

        self.run_tool("undo_change")
        self.assertEqual(self.api.sections, before)
        self.assertFalse(self.api.design_access["canWrite"])

    def test_incomplete_rights_are_left_alone(self):
        self.api.sections = []
        access = [{"to": "Bug", "level": "write"}]
        with self.assertRaisesRegex(ApiError, "left alone"):
            self.run_tool("save_role", role="Artist", access=access)
        self.assertFalse(self.api.category_access[-1]["canWrite"])

    def test_new_role(self):
        self.run_tool("save_role", name="Writer")
        role = self.api.lists["roles"][-1]
        self.assertEqual((role["name"], role["isAdmin"]), ("Writer", False))
        self.run_tool("set_member_role", member="anna", role="Writer")
        with self.assertRaisesRegex(InvalidInputError, "used by anna"):
            self.run_tool("undo_change", change=1)


if __name__ == "__main__":
    unittest.main()
