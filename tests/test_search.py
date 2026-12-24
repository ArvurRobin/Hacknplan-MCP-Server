"""Searches tasks in an imitation of Hack'n'Plan."""

from __future__ import annotations

import re
import unittest

from hacknplan_mcp.errors import InvalidInputError
from tests.tool_test import ToolTest


class SearchTest(ToolTest):
    """Finds tasks and compares their titles."""

    def find(self, **filters) -> list[str]:
        """Return the titles of all tasks that were found."""
        answer = self.run_tool("find_tasks", **filters)
        return re.findall(r"^#\d+ (.*?) \|", answer, re.MULTILINE)


class DateFilterTest(SearchTest):
    """Days, always including the first and the last one."""

    def setUp(self):
        super().setUp()
        for day in (1, 2, 3):
            date = f"2026-12-0{day}T12:00:00Z"
            self.api.add_task(
                f"Done {day}", stageId=2, closingDate=date, creationDate=date
            )
        self.api.add_task("Open", dueDate="2026-12-02T12:00:00Z")
        # Hack'n'Plan could keep the date when a task is opened again
        self.api.add_task("Reopened", closingDate="2026-12-02T12:00:00Z")

    def test_closed(self):
        self.assertEqual(self.find(closed_since="2026-12-02"), ["Done 2", "Done 3"])
        found = self.find(closed_since="2026-12-02", closed_before="2026-12-02")
        self.assertEqual(found, ["Done 2"])
        self.assertEqual(self.find(closed_since="2026-12-02", status="open"), [])

    def test_closed_without_a_date(self):
        for title, stage in (("No date", 2), ("Still open", 1)):
            date = "2026-12-05T12:00:00Z"
            self.api.add_task(title, stageId=stage, updateDate=date)
        self.assertEqual(self.find(closed_since="2026-12-04"), ["No date"])
        self.assertEqual(self.find(sort="closed")[0], "No date")

    def test_created(self):
        found = self.find(created_before="2026-12-02", status="all")
        self.assertEqual(found, ["Done 1", "Done 2"])

    def test_due(self):
        self.assertEqual(self.find(due_since="2026-12-02"), ["Open"])
        self.assertEqual(self.find(due_since="2026-12-03"), [])
        self.assertEqual(self.find(due_before="2026-12-02"), ["Open"])

    def test_last_closed_first(self):
        self.assertEqual(self.find(sort="closed"), ["Done 3", "Done 2", "Done 1"])
        found = self.find(sort="closed", reverse=True)
        self.assertEqual(found, ["Done 1", "Done 2", "Done 3"])


class OtherFilterTest(SearchTest):
    """People, estimates and design elements."""

    def test_people(self):
        anna = {"user": {"id": 4, "username": "anna"}}
        robin = {"id": 5, "username": "robin"}
        self.api.add_task("Anna's", assignedUsers=[anna], user=robin)
        self.api.add_task("Nobody's", user=anna)
        self.assertEqual(self.find(assigned_to="nobody"), ["Nobody's"])
        self.assertEqual(self.find(created_by="me"), ["Anna's"])

    def test_estimate(self):
        self.api.add_task("None")
        self.api.add_task("Small", estimatedCost=1)
        self.api.add_task("Large", estimatedCost=8)
        self.assertEqual(self.find(max_estimate=0), ["None"])
        self.assertEqual(self.find(min_estimate=1, max_estimate=2), ["Small"])
        self.assertEqual(self.find(sort="estimate"), ["Large", "Small", "None"])

    def test_opposite_order(self):
        self.api.add_task("First")
        self.api.add_task("Second")
        self.assertEqual(self.find(reverse=True), ["Second", "First"])

    def test_design_element_with_its_contents(self):
        weapons = self.api.add_element("Weapons")
        rifle = self.api.add_element("Rifle", parentId=weapons)
        scope = self.api.add_element("Scope", parentId=rifle)
        other = self.api.add_element("Dragon")
        for element in (weapons, scope, other):
            self.api.add_task(f"Task {element}", designElementId=element)
        self.assertEqual(self.find(design_element="Weapons"), [f"Task {weapons}"])
        found = self.find(design_element="Weapons", include_child_elements=True)
        self.assertEqual(found, [f"Task {weapons}", f"Task {scope}"])


class DependencyTest(ToolTest):
    """Hack'n'Plan only knows what a task needs, not which tasks need it."""

    def test_blocked_tasks(self):
        model = self.api.add_task("Model")
        self.api.add_task("Animation", dependencyIds=[model])
        self.api.add_task("Sound")
        answer = self.run_tool("get_tasks", ids=[model], find_blocked=True)
        blocked = answer.partition("Blocks:")[2]
        self.assertIn("Animation", blocked)
        self.assertNotIn("Sound", blocked)
        self.assertNotIn("Blocks:", self.run_tool("get_tasks", ids=[model]))


class CalendarTest(ToolTest):
    """The events of a project."""

    def test_period(self):
        self.api.events = [
            {
                "name": "Sprint",
                "startDate": "2026-12-01T12:00:00Z",
                "endDate": "2026-12-14T12:00:00Z",
            },
            {"name": "Task", "startDate": "2026-11-30T12:00:00Z", "endDate": None},
        ]
        answer = self.run_tool("get_calendar", since="2026-12-01", until="2026-12-31")
        self.assertIn(
            "- 2026-11-30 | Task\n- 2026-12-01 to 2026-12-14 | Sprint", answer
        )
        query = self.api.queries[-1][1]
        self.assertRegex(query["from"], r"^2026-1[12]-\d\dT\d\d:00:00Z$")
        with self.assertRaises(InvalidInputError):
            self.run_tool("get_calendar", since="2026-12-02", until="2026-12-01")


if __name__ == "__main__":
    unittest.main()
