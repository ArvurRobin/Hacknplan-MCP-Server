"""Tries every line of the permissions in config.ini at every level."""

from __future__ import annotations

import os
import unittest

from hacknplan_mcp.errors import InvalidInputError, SettingsError
from hacknplan_mcp.permission_text import (
    EXPLANATIONS,
    NEW_INSTALLATION,
    permission_text,
)
from hacknplan_mcp.permissions import AREAS, LEVELS, areas_of_entry
from hacknplan_mcp.settings import BASE_FOLDER
from hacknplan_mcp.tools.registry import TOOLS, allowed_tools
from tests.test_settings import SettingsTest
from tests.tool_test import ToolTest

OLD_CONFIG = """
[permissions]
tasks = {tasks}
boards = write
milestones = read
design_model = write
members = write
attachments = {attachments}
project_settings = read
roles = read
new_projects = off
delete = {delete}
"""


class ConfigFileTest(SettingsTest):
    """How the levels get from config.ini into the server."""

    def test_the_template_has_the_same_text(self):
        with open(os.path.join(BASE_FOLDER, "config.ini"), encoding="utf-8") as file:
            self.assertIn(permission_text(NEW_INSTALLATION), file.read())
        self.assertEqual(NEW_INSTALLATION.keys(), AREAS.keys())
        self.assertLessEqual(EXPLANATIONS.keys(), AREAS.keys())

    def test_printed_permissions_can_be_read_again(self):
        old = self.read(
            more=OLD_CONFIG.format(tasks="write", attachments="write", delete="yes")
        )
        new = self.read(more=permission_text(old.permissions))
        self.assertEqual(new.permissions, old.permissions)
        self.assertFalse(new.has_old_permissions)

    def test_every_level(self):
        for area, (levels, _) in AREAS.items():
            group, _, name = area.partition(".")
            for level in LEVELS:
                more = f"[permissions.{group}]\n{name} = {level}"
                with self.subTest(area, level=level):
                    if level in levels:
                        self.assertEqual(self.read(more=more).permissions[area], level)
                    else:
                        with self.assertRaisesRegex(SettingsError, name):
                            self.read(more=more)

    def test_missing_lines_are_careful(self):
        settings = self.read()
        self.assertFalse(any(map(settings.can_write, AREAS)))
        self.assertFalse(settings.removes_new_items)
        self.assertIn("[permissions.tasks] comments", settings.missing_settings())

    def test_typos(self):
        for more in (
            "[permissions.tasks]\ncoments = off",
            "[permissions.task]\ncomments = off",
            "[permissions]\ncomments = off",
        ):
            with self.subTest(more), self.assertRaises(SettingsError):
                self.read(more=more)

    def test_parts_need_their_whole(self):
        more = "[permissions.tasks]\ntasks = off\ncomments = write\ntags = read"
        settings = self.read(more=more)
        self.assertEqual(settings.permissions["tasks.comments"], "off")
        self.assertEqual(settings.permissions["tasks.tags"], "read")


class OldConfigTest(SettingsTest):
    """A config.ini from before 1.8.0 allows exactly what it allowed before."""

    def old(self, tasks="write", attachments="read", delete="no", more=""):
        old = OLD_CONFIG.format(tasks=tasks, attachments=attachments, delete=delete)
        return self.read(more=old + more)

    def test_translation(self):
        expected = {
            "tasks.tasks": "write",
            "tasks.subtasks": "delete",
            "tasks.assigned_members": "write",
            "tasks.comments": "write",
            "tasks.logged_time": "write",
            "tasks.attachments": "read",
            "tasks.tags": "write",
            "planning.boards": "write",
            "planning.milestones": "read",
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
        self.assertEqual(self.old().permissions, expected)
        self.assertEqual(self.old(delete="undo").permissions, expected)

    def test_deleting(self):
        permissions = self.old(delete="yes").permissions
        deletable = {area for area, level in permissions.items() if level == "delete"}
        expected = {
            "tasks.tasks",
            "tasks.subtasks",
            "tasks.comments",
            "tasks.logged_time",
            "tasks.tags",
            "planning.boards",
            "design_model.design_elements",
            "design_model.comments",
        }
        self.assertEqual(deletable, expected)
        choices = {"no": False, "undo": True, "yes": True}
        for delete, removes_new_items in choices.items():
            with self.subTest(delete):
                settings = self.old(delete=delete)
                self.assertEqual(settings.removes_new_items, removes_new_items)
                self.assertNotIn("remove_new_items", str(settings.missing_settings()))

    def test_the_lower_setting_counts(self):
        read_only = self.old(tasks="read", attachments="write").permissions
        self.assertEqual(read_only["tasks.attachments"], "read")
        self.assertEqual(read_only["design_model.attachments"], "write")

    def test_new_lines_win(self):
        more = "[permissions.tasks]\ncomments = off\n[undo]\nremove_new_items = no"
        settings = self.old(delete="yes", more=more)
        self.assertEqual(settings.permissions["tasks.comments"], "off")
        self.assertEqual(settings.permissions["tasks.logged_time"], "delete")
        self.assertFalse(settings.removes_new_items)

    def test_nearly_empty_section(self):
        settings = self.read(more="[permissions]\ntasks = write")
        self.assertTrue(settings.can_write("tasks.comments"))
        self.assertFalse(settings.can_write("planning.boards"))


class ProjectWithEverything(ToolTest):
    """A project in which every kind of thing exists, and has a name of its own."""

    def setUp(self):
        super().setUp()
        self.allow("write")
        self.allow("delete")
        api = self.api
        api.boards = {1: {"boardId": 1, "name": "BoardName", "milestoneId": 1}}
        api.boards[2] = {"boardId": 2, "name": "Empty", "milestoneId": None}
        api.milestones[1] = {"milestoneId": 1, "name": "MilestoneName"}
        api.tags[1] = {"tagId": 1, "name": "TagName", "color": "#000000"}
        api.tags[2] = {"tagId": 2, "name": "Unused", "color": "#000000"}
        self.roles = [
            {"roleId": 1, "name": "RoleName", "isAdmin": False},
            {"roleId": 2, "name": "OtherRole", "isAdmin": False},
        ]
        api.lists["roles"] = self.roles
        api.members = [
            {"user": {"id": 4, "username": "MemberName"}, "role": self.roles[0]}
        ]
        api.project = {"description": "ProjectText", "generalInfo": None}
        self.element = api.add_element("ElementName")
        self.empty_element = api.add_element("Nothing inside")
        self.task = api.add_task(
            "TaskName",
            boardId=1,
            designElementId=self.element,
            tagIds=[1],
            subTasks=["SubtaskName"],
            loggedCost=77,
            assignedUsers=[{"user": {"id": 4, "username": "MemberName"}}],
        )
        self.lonely_task = api.add_task("Lonely")
        address = f"workitems/{self.task}"
        self.comment = api.add_entry(f"{address}/comments", "robin", text="TaskComment")
        self.time = api.add_entry(f"{address}/worklogs", value=77, comment="TimeText")
        api.add_entry(
            f"{address}/comments", text="TimeText", workLog={"workLogId": self.time}
        )
        self.element_comment = api.add_entry(
            f"designelements/{self.element}/comments", "robin", text="ElementComment"
        )
        api.attach({"name": "FileName.txt", "size": 1, "url": "x"})

        self.writes: list[str] = []
        original = api.request

        def request(method, path, body=None):
            if method != "GET":
                self.writes.append(f"{method} {path}")
            return original(method, path, body)

        api.request = request


class EveryLevelTest(ProjectWithEverything):
    """What each level allows, and that nothing is changed if it's too low."""

    def requests(self) -> list[tuple]:
        """Return an area, the level that is needed, a tool and its input."""
        task, element = self.task, self.element
        entries = [{"name": "New"}]
        stage = [{"entry": "Planned", "name": "New"}]

        def update(**changes):
            return "update_tasks", {"tasks": [{"id": task, **changes}]}

        def delete(kind, item_id, **place):
            return "delete_item", {"kind": kind, "item_id": item_id, **place}

        new_task = {"title": "New", "category": "Bug"}
        return [
            ("tasks.tasks", "read", "get_tasks", {"ids": [task]}),
            ("tasks.tasks", "read", "find_tasks", {}),
            ("tasks.tasks", "read", "get_calendar", {}),
            ("tasks.tasks", "write", *update(title="New")),
            ("tasks.tasks", "write", *update(add_tags=["Unused"])),
            ("tasks.tasks", "write", "create_tasks", {"tasks": [new_task]}),
            ("tasks.tasks", "write", "duplicate_task", {"task": task}),
            (
                "tasks.tasks",
                "write",
                "duplicate_board",
                {"board": "BoardName", "name": "New"},
            ),
            (
                "tasks.tasks",
                "delete",
                *delete("task", self.lonely_task, lose_attachments=True),
            ),
            ("tasks.subtasks", "write", *update(check_subtasks=["SubtaskName"])),
            ("tasks.subtasks", "write", *update(add_subtasks=["New"])),
            (
                "tasks.subtasks",
                "write",
                "create_tasks",
                {"tasks": [{**new_task, "subtasks": ["A"]}]},
            ),
            ("tasks.subtasks", "delete", *update(delete_subtasks=["SubtaskName"])),
            ("tasks.assigned_members", "read", "find_tasks", {"assigned_to": "nobody"}),
            (
                "tasks.assigned_members",
                "write",
                "create_tasks",
                {"tasks": [{**new_task, "assign": ["me"]}]},
            ),
            ("tasks.comments", "write", *update(comment="New")),
            ("tasks.comments", "write", "save_comment", {"task": task, "text": "New"}),
            (
                "tasks.comments",
                "write",
                "save_comment",
                {"task": task, "text": "New", "comment": self.comment},
            ),
            (
                "tasks.comments",
                "delete",
                *delete("comment", self.comment, in_task=task),
            ),
            ("tasks.logged_time", "read", "get_time_entries", {}),
            (
                "tasks.logged_time",
                "write",
                "log_time",
                {"entries": [{"task": task, "value": 1}]},
            ),
            (
                "tasks.logged_time",
                "delete",
                *delete("time_entry", self.time, in_task=task),
            ),
            (
                "tasks.attachments",
                "write",
                "upload_attachment",
                {"task": task, "name": "a.txt", "text": "A"},
            ),
            ("tasks.tags", "read", *update(add_tags=["Unused"])),
            ("tasks.tags", "read", "find_tasks", {"tag": "TagName"}),
            ("tasks.tags", "write", "save_tags", {"tags": entries}),
            ("tasks.tags", "delete", *delete("tag", 2)),
            ("planning.boards", "read", "find_tasks", {"board": "BoardName"}),
            ("planning.boards", "read", *update(board="Empty")),
            ("planning.boards", "read", "get_calendar", {}),
            ("planning.boards", "write", "save_board", {"name": "New"}),
            ("planning.boards", "delete", *delete("board", 2)),
            ("planning.milestones", "read", "find_tasks", {"milestone": "1"}),
            ("planning.milestones", "write", "save_milestone", {"name": "New"}),
            ("design_model.design_elements", "read", "get_design_model", {}),
            (
                "design_model.design_elements",
                "read",
                "find_tasks",
                {"design_element": "ElementName"},
            ),
            (
                "design_model.design_elements",
                "write",
                "save_design_elements",
                {"elements": [{"name": "New", "type": "Object"}]},
            ),
            (
                "design_model.design_elements",
                "delete",
                *delete("design_element", self.empty_element, lose_attachments=True),
            ),
            (
                "design_model.comments",
                "write",
                "save_comment",
                {"design_element": "ElementName", "text": "New"},
            ),
            (
                "design_model.comments",
                "delete",
                *delete(
                    "comment", self.element_comment, in_design_element="ElementName"
                ),
            ),
            (
                "design_model.attachments",
                "write",
                "upload_attachment",
                {"design_element": str(element), "name": "a.txt", "text": "A"},
            ),
            ("project.description", "write", "save_project", {"description": "New"}),
            (
                "project.stages",
                "write",
                "save_project_list",
                {"list": "stage", "entries": stage},
            ),
            (
                "project.categories",
                "write",
                "save_project_list",
                {"list": "category", "entries": entries},
            ),
            (
                "project.importance_levels",
                "write",
                "save_project_list",
                {"list": "importance_level", "entries": entries},
            ),
            (
                "project.design_element_types",
                "write",
                "save_project_list",
                {"list": "design_element_type", "entries": entries},
            ),
            ("project.new_projects", "write", "create_project", {"name": "New"}),
            ("members.members", "read", "find_tasks", {"created_by": "MemberName"}),
            (
                "members.members",
                "read",
                "set_member_role",
                {"member": "MemberName", "role": "OtherRole"},
            ),
            ("members.roles", "write", "save_role", {"name": "New"}),
            (
                "members.member_roles",
                "write",
                "set_member_role",
                {"member": "MemberName", "role": "OtherRole"},
            ),
        ]

    def test_every_request_at_every_level(self):
        for number in range(len(self.requests())):
            for level in LEVELS:
                self.setUp()  # an untouched project for every attempt
                area, needed, tool, arguments = self.requests()[number]
                if level not in AREAS[area].levels:
                    continue
                self.allow(level, area)
                with self.subTest(area, level=level, tool=tool, input=arguments):
                    if LEVELS.index(level) >= LEVELS.index(needed):
                        self.assertIn(tool, allowed_tools(self.context.settings))
                        self.run_tool(tool, **arguments)
                    else:
                        self.check_refusal(area, tool, arguments)
                self.doCleanups()

    def check_refusal(self, area, tool, arguments):
        """The tool is missing, or it names the line in config.ini."""
        if tool not in allowed_tools(self.context.settings):
            return
        group, _, name = area.partition(".")
        with self.assertRaisesRegex(InvalidInputError, f"'{name}' in .*{group}"):
            self.run_tool(tool, **arguments)
        self.assertEqual(self.writes, [])

    def test_every_area_is_tried(self):
        tried = {area for area, *_ in self.requests()}
        self.assertEqual(AREAS.keys() - tried, {"members.invitations"})

    def test_invitations(self):
        self.allow("off", "members.invitations")
        self.assertNotIn("invite_member", allowed_tools(self.context.settings))
        self.allow("write", "members.invitations")
        self.assertIn("invite_member", allowed_tools(self.context.settings))

    def test_every_tool_checks_its_own_areas(self):
        """If everything is off, only what needs no permission is offered."""
        settings = self.context.settings
        settings.permissions = dict.fromkeys(AREAS, "off")
        self.assertEqual(
            allowed_tools(settings).keys(), {"get_project", "list_changes"}
        )
        settings.permissions = dict.fromkeys(AREAS, "delete")
        self.assertEqual(allowed_tools(settings).keys(), TOOLS.keys())

    def test_comments_without_changing_the_task(self):
        """The levels are independent: a commenter doesn't have to be an editor."""
        self.allow("read", *(area for area in AREAS if area != "tasks.comments"))
        self.update_task(self.task, comment="Looks good")
        with self.assertRaisesRegex(InvalidInputError, "'tasks'"):
            self.update_task(self.task, comment="Done", stage="Completed")
        self.assertEqual(len(self.writes), 1)

    def test_a_copy_is_no_way_around(self):
        self.allow("read", "tasks.subtasks", "tasks.assigned_members")
        self.run_tool("duplicate_task", task=self.task)
        copy = self.api.tasks[max(self.api.tasks)]
        self.assertFalse(copy.get("assignedUserIds"))
        self.assertFalse(self.api.subtask_titles(max(self.api.tasks)))


class HiddenTest(ProjectWithEverything):
    """What is switched off doesn't show up anywhere."""

    SECRETS = {
        "tasks.tasks": ("TaskName", "tasks done"),
        "tasks.subtasks": ("SubtaskName",),
        "tasks.assigned_members": ("@MemberName",),
        "tasks.comments": ("TaskComment",),
        "tasks.logged_time": ("TimeText", "77"),
        "tasks.attachments": ("FileName",),
        "tasks.tags": ("TagName",),
        "planning.boards": ("BoardName",),
        "planning.milestones": ("MilestoneName",),
        "design_model.design_elements": ("ElementName",),
        "design_model.comments": ("ElementComment",),
        "design_model.attachments": ("FileName",),
        "project.description": ("ProjectText",),
        "members.members": ("Members:",),
        "members.roles": ("Roles:",),
        "members.member_roles": ("(RoleName)",),
    }

    def setUp(self):
        super().setUp()
        self.api.metrics = {"openWorkItems": 1, "loggedCost": 77}
        self.api.elements[self.element]["totalWorkItemCount"] = 1

    def read_everything(self, area: str) -> str:
        """Use every tool that reads, as far as it is offered."""
        requests = [
            ("get_project", {}),
            ("find_tasks", {"status": "all"}),
            ("get_tasks", {"ids": [self.task]}),
            ("get_progress", {}),
            ("get_time_entries", {}),
            ("get_design_model", {}),
            ("get_design_model", {"element": "ElementName"}),
            ("get_design_model", {"as_document": True}),
            ("list_changes", {}),
        ]
        offered = allowed_tools(self.context.settings)
        # Files on tasks and on design elements have the same name in the imitation
        if area == "tasks.attachments":
            offered.pop("get_design_model")
        if area == "design_model.attachments":
            offered.pop("get_tasks")
        return "\n".join(
            self.run_tool(tool, **arguments)
            for tool, arguments in requests
            if tool in offered
        )

    def test_nothing_shows_up(self):
        for area, secrets in self.SECRETS.items():
            with self.subTest(area):
                self.setUp()
                before = self.read_everything(area)
                self.allow("off", area)
                for part, (_, parent) in AREAS.items():
                    if parent == area:
                        self.allow("off", part)
                after = self.read_everything(area)
                for secret in secrets:
                    self.assertIn(secret, before)
                    self.assertNotIn(secret, after)
                self.doCleanups()

    def test_every_hideable_area_is_checked(self):
        hideable = {
            area
            for area, (levels, _) in AREAS.items()
            if {"off", "read"} <= set(levels)
        }
        self.assertEqual(hideable, set(self.SECRETS))

    def test_mistakes_do_not_list_hidden_names(self):
        attempts = {
            "planning.boards": {"board": "x"},
            "planning.milestones": {"milestone": "x"},
            "tasks.tags": {"tag": "x"},
            "design_model.design_elements": {"design_element": "x"},
            "members.members": {"assigned_to": "x"},
        }
        for area, filters in attempts.items():
            with self.subTest(area):
                self.allow("off", area)
                with self.assertRaises(InvalidInputError) as caught:
                    self.run_tool("find_tasks", **filters)
                self.assertNotIn("Name", str(caught.exception))
                self.allow("read", area)

    def test_old_changes_are_hidden(self):
        self.update_task(self.task, title="Secret plan")
        self.run_tool("save_tags", tags=[{"name": "Visible"}])
        self.allow("off", "tasks.tasks")
        answer = self.run_tool("list_changes")
        self.assertNotIn("Secret plan", answer)
        self.assertNotIn("TaskName", answer)
        self.assertIn("something that config.ini hides", answer)
        self.assertIn("Visible", answer)


class UndoPermissionTest(ProjectWithEverything):
    """Taking something back needs the same permission as doing it."""

    def test_each_part_has_its_own_permission(self):
        changes = {
            "tasks.tasks": {"title": "New"},
            "tasks.subtasks": {"check_subtasks": ["SubtaskName"]},
            "tasks.assigned_members": {"assign": ["me"]},
            "tasks.comments": {"comment": "New"},
        }
        for area, change in changes.items():
            with self.subTest(area):
                self.setUp()
                self.update_task(self.task, **change)
                self.allow("read", area)
                self.writes.clear()
                name = area.partition(".")[2]
                with self.assertRaisesRegex(InvalidInputError, f"'{name}'"):
                    self.run_tool("undo_change")
                self.assertEqual(self.writes, [])
                self.allow("write", area)
                self.assertIn("was taken back", self.run_tool("undo_change"))
                self.doCleanups()

    def check_area_of(self, area, step, item="task 1"):
        self.assertEqual(areas_of_entry({"item": item, "steps": [step]}), {area})

    def test_areas_of_steps(self):
        project = "/projects/1"
        element = "design element 3"
        self.check_area_of(
            "design_model.comments",
            {"call": "DELETE", "path": f"{project}/designelement/3/comments/4"},
            element,
        )
        self.check_area_of(
            "design_model.attachments",
            {"call": "DELETE", "path": f"{project}/designelements/3/attachments/4"},
            element,
        )
        self.check_area_of(
            "tasks.logged_time",
            {"time_entry": f"{project}/workitems/1/worklogs/2", "old": 1, "new": 2},
        )
        self.check_area_of(
            "tasks.subtasks", {"subtask_order": f"{project}/workitems/1/subtasks"}
        )
        self.check_area_of(
            "tasks.tasks", {"call": "DELETE", "path": f"{project}/workitems/1/tags/2"}
        )
        self.check_area_of("tasks.tasks", {"card_order": [1, 2], "old": [], "new": []})
        self.check_area_of(
            "members.member_roles", {"member_role": 4, "old": 1}, "member anna"
        )
        self.check_area_of("project.description", {"project_texts": 1}, "project 1")

    def test_a_text_can_not_pretend_to_be_an_address(self):
        text = "/workitems/1/comments/1"
        step = {"set": "task", "id": 1, "old": {"title": text}, "new": {"title": text}}
        self.check_area_of("tasks.tasks", step)

    def test_new_items(self):
        """An undo only deletes if 'remove_new_items' or the level allows it."""
        settings = self.context.settings
        for level, removes_new_items, disappears in (
            ("write", False, False),
            ("write", True, True),
            ("delete", False, True),
        ):
            with self.subTest(level=level, removes_new_items=removes_new_items):
                settings.removes_new_items = removes_new_items
                self.allow(level, "tasks.tags")
                self.run_tool("save_tags", tags=[{"name": f"T{level}{disappears}"}])
                count = len(self.api.tags)
                if disappears:
                    self.run_tool("undo_change")
                else:
                    with self.assertRaisesRegex(InvalidInputError, "remove_new_items"):
                        self.run_tool("undo_change")
                self.assertEqual(len(self.api.tags), count - disappears)


if __name__ == "__main__":
    unittest.main()
