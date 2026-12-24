"""Deletes items and creates them again."""

from __future__ import annotations

import unittest

from hacknplan_mcp.errors import InvalidInputError
from tests.tool_test import ToolTest


class DeletingTest(ToolTest):
    """Allows deleting."""

    def setUp(self):
        super().setUp()
        self.context.settings.delete_mode = "yes"

    def delete(self, kind: str, item_id: int, **options) -> str:
        """Delete an item."""
        return self.run_tool("delete_item", kind=kind, item_id=item_id, **options)

    def undo(self, times: int = 1) -> str:
        """Take back the latest changes and return the last answer."""
        for _ in range(times):
            answer = self.run_tool("undo_change")
        return answer

    def newest(self, items: dict[int, dict]) -> dict:
        """Return the item that was created last."""
        return items[max(items)]


class RestoringTest(DeletingTest):
    """Undoing a deletion creates an item with another id."""

    def test_element_and_its_parent(self):
        parent = self.api.add_element("Weapons")
        child = self.api.add_element("Rifle", parentId=parent, description="Loud")
        self.delete("design_element", child)
        self.delete("design_element", parent)
        self.undo(2)
        ids = {e["name"]: key for key, e in self.api.elements.items()}
        restored = self.api.elements[ids["Rifle"]]
        self.assertEqual(restored["parentId"], ids["Weapons"])
        self.assertEqual(restored["description"], "Loud")

    def test_deleted_twice(self):
        board = self.api.add_board("Demo")
        task = self.api.add_task("Dragon", boardId=board)
        self.delete("task", task)
        for _ in range(2):
            self.delete("board", max(self.api.boards))
            self.undo()
        self.undo()
        self.assertEqual(self.newest(self.api.tasks)["boardId"], max(self.api.boards))
        self.assertGreater(max(self.api.boards), board)

    def test_board_and_its_milestone(self):
        """Hack'n'Plan gives a new milestone the id of a deleted one."""
        self.run_tool("save_milestone", name="Alpha")
        self.run_tool("save_board", name="Demo", milestone="Alpha")
        for _ in range(2):  # the second time, the log has several new ids
            self.delete("board", max(self.api.boards))
            self.delete("milestone", 1)
            self.undo(2)
            self.assertEqual(self.api.milestones[1]["name"], "Alpha")
            self.assertEqual(self.newest(self.api.boards)["milestoneId"], 1)

    def test_id_belongs_to_another_milestone_now(self):
        self.run_tool("save_milestone", name="Alpha")
        self.run_tool("save_board", name="Demo", milestone="Alpha")
        self.delete("board", max(self.api.boards))
        self.delete("milestone", 1)
        self.run_tool("save_milestone", name="Beta")
        self.run_tool("undo_change", change=4)  # Alpha has the id 2 from now on
        self.run_tool("undo_change", change=3)
        self.assertEqual(self.newest(self.api.boards)["milestoneId"], 2)

        # What was put into Beta after that has nothing to do with Alpha
        self.run_tool("save_board", name="Trailer", milestone="Beta")
        self.delete("board", max(self.api.boards))
        self.undo()
        self.assertEqual(self.newest(self.api.boards)["milestoneId"], 1)

    def test_task_and_its_story(self):
        story = self.api.add_task("Story", isStory=True, categoryId=1)
        task = self.api.add_task("Task", parentId=story)
        self.delete("task", task)
        self.delete("task", story)
        self.undo(2)
        ids = {t["title"]: key for key, t in self.api.tasks.items()}
        self.assertEqual(self.api.tasks[ids["Task"]]["parentId"], ids["Story"])

    def test_task_that_waits(self):
        first = self.api.add_task("First")
        task = self.api.add_task("Second", dependencyIds=[first], stageId=2)
        self.delete("task", task)
        self.assertNotIn("Not restored", self.undo())
        restored = self.newest(self.api.tasks)
        self.assertEqual(restored["stageId"], 2)
        self.assertEqual(restored["dependencyIds"], [first])

    def test_task_that_others_wait_for(self):
        first = self.api.add_task("First")
        second = self.api.add_task("Second", dependencyIds=[first])
        self.delete("task", first)
        self.assertEqual(self.api.tasks[second]["dependencyIds"], [])
        self.undo()
        self.assertEqual(self.api.tasks[second]["dependencyIds"], [max(self.api.tasks)])

    def test_both_tasks(self):
        for first_deleted in ("First", "Second"):
            with self.subTest(first_deleted):
                self.api.tasks.clear()
                first = self.api.add_task("First")
                second = self.api.add_task("Second", dependencyIds=[first])
                order = [first, second]
                if first_deleted == "Second":
                    order.reverse()
                for task in order:
                    self.delete("task", task)
                self.undo(2)
                ids = {t["title"]: key for key, t in self.api.tasks.items()}
                restored = self.api.tasks[ids["Second"]]
                self.assertEqual(restored["dependencyIds"], [ids["First"]])

    def test_lost_files_are_mentioned(self):
        element = self.api.add_element("Rifle")
        self.api.attach({"name": "sketch.png"})
        with self.assertRaisesRegex(InvalidInputError, "sketch.png"):
            self.delete("design_element", element)
        self.delete("design_element", element, lose_attachments=True)
        self.assertIn("Not restored: attached files (sketch.png)", self.undo())


class DefaultBoardTest(DeletingTest):
    """Hack'n'Plan chooses another default board whenever a board is deleted."""

    def setUp(self):
        super().setUp()
        self.default = self.api.add_board("Default", isDefault=True)

    def test_deletion_of_another_board(self):
        self.delete("board", self.api.add_board("Old"))
        self.assertTrue(self.api.boards[self.default]["isDefault"])

    def test_undo_of_a_new_board(self):
        self.run_tool("save_board", name="New", default=True)
        self.undo()
        self.assertEqual(max(self.api.boards), self.default)
        self.assertTrue(self.api.boards[self.default]["isDefault"])

    def test_deletion_of_the_default_board(self):
        self.delete("board", self.default)
        self.undo()
        self.assertTrue(self.newest(self.api.boards)["isDefault"])


if __name__ == "__main__":
    unittest.main()
