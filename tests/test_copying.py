"""Copies boards and design elements, and moves what is left over on a board."""

from __future__ import annotations

import unittest

from hacknplan_mcp.errors import InvalidInputError
from tests.tool_test import ToolTest


class FinishBoardTest(ToolTest):
    """Closes a board and moves its open tasks."""

    def setUp(self):
        super().setUp()
        add = self.api.add_task
        self.open = add("Open", boardId=1)
        self.done = add("Done", boardId=1, stageId=2)
        self.story = add("Story", isStory=True, categoryId=1, boardId=1)
        self.open_part = add("Open part", parentId=self.story, boardId=1)
        self.done_part = add("Done part", parentId=self.story, boardId=1, stageId=2)
        self.elsewhere = add("Elsewhere", parentId=self.story, boardId=None)

    def boards(self) -> dict[str, int | None]:
        """Return the board of each task by its title."""
        return {t["title"]: t.get("boardId") for t in self.api.tasks.values()}

    def finish(self, destination: str) -> str:
        """Close the board 'Sprint'."""
        return self.run_tool(
            "save_board",
            board="Sprint",
            status="closed",
            move_open_tasks_to=destination,
        )

    def test_only_open_tasks_move(self):
        before = self.boards()
        for destination, board_id in (("Release", 2), ("backlog", None)):
            with self.subTest(destination):
                self.finish(destination)
                expected = {
                    "Open": board_id,
                    "Done": 1,
                    "Story": board_id,
                    "Open part": board_id,
                    "Done part": 1,
                    "Elsewhere": None,
                }
                self.assertEqual(self.boards(), expected)
                self.assertTrue(self.api.boards[1]["closingDate"])

                self.run_tool("undo_change")
                self.assertEqual(self.boards(), before)
                self.assertFalse(self.api.boards[1]["closingDate"])

    def test_open_tasks_are_never_forgotten(self):
        with self.assertRaisesRegex(InvalidInputError, "move_open_tasks_to"):
            self.run_tool("save_board", board="Sprint", status="closed")
        self.assertNotIn("closingDate", self.api.boards[1])

    def test_mistakes_change_nothing(self):
        before = self.boards()
        for mistake in ("Sprint", "Unknown"):
            with self.subTest(mistake), self.assertRaises(InvalidInputError):
                self.finish(mistake)
        self.api.boards[2]["closingDate"] = "2026-12-01T12:00:00Z"
        self.context.forget_everything()
        with self.assertRaisesRegex(InvalidInputError, "is closed"):
            self.finish("Release")
        with self.assertRaisesRegex(InvalidInputError, "closing an open board"):
            self.run_tool("save_board", board="Sprint", move_open_tasks_to="backlog")
        self.assertEqual(self.boards(), before)
        self.assertNotIn("closingDate", self.api.boards[1])


class DuplicateTest(ToolTest):
    """Copies belong to each other, just like the originals."""

    def test_board(self):
        self.api.boards[1].update(generalInfo="Rules", dueDate="2026-12-01T12:00:00Z")
        add = self.api.add_task
        second = add("Second", boardId=1, boardIndex=2, dueDate="2026-12-01T12:00:00Z")
        story = add("Story", isStory=True, categoryId=1, boardId=1)
        add("Part", parentId=story, boardId=1, dependencyIds=[second])
        add("First", boardId=1, boardIndex=1, stageId=2, subTasks=["A", "B"])
        add("Other board", boardId=2)
        old_tasks = set(self.api.tasks)

        answer = self.run_tool("duplicate_board", board="Sprint", name="Sprint 2")
        self.assertIn("tasks: 4", answer)
        board = self.api.boards[max(self.api.boards)]
        self.assertEqual((board["name"], board["generalInfo"]), ("Sprint 2", "Rules"))
        self.assertNotIn("dueDate", board)

        copies = {
            task["title"]: (key, task)
            for key, task in self.api.tasks.items()
            if key not in old_tasks
        }
        self.assertEqual({t["boardId"] for _, t in copies.values()}, {board["boardId"]})
        self.assertLess(copies["First"][0], copies["Second"][0])
        self.assertEqual(copies["First"][1]["stageId"], 1)
        self.assertEqual(self.api.subtask_titles(copies["First"][0]), ["A", "B"])
        self.assertNotIn("dueDate", copies["Second"][1])
        part = copies["Part"][1]
        self.assertEqual(part["parentId"], copies["Story"][0])
        self.assertEqual(part["dependencyIds"], [copies["Second"][0]])

        self.run_tool("undo_change")
        self.assertEqual(set(self.api.tasks), old_tasks)
        self.assertEqual(set(self.api.boards), {1, 2})

    def test_board_without_tasks(self):
        self.api.add_task("Task", boardId=1)
        self.run_tool(
            "duplicate_board",
            board="Sprint",
            name="Empty",
            due_date="2027-01-31",
            include_tasks=False,
        )
        self.assertEqual(len(self.api.tasks), 1)
        board = self.api.boards[max(self.api.boards)]
        self.assertEqual(board["dueDate"], "2027-01-31T12:00:00Z")

    def test_too_many_tasks(self):
        for number in range(101):
            self.api.add_task(f"Task {number}", boardId=1)
        with self.assertRaisesRegex(InvalidInputError, "more than 100"):
            self.run_tool("duplicate_board", board="Sprint", name="Sprint 2")
        self.assertEqual(len(self.api.boards), 2)

    def test_design_element(self):
        weapons = self.api.add_element("Weapons", description="Dangerous")
        rifle = self.api.add_element("Rifle", parentId=weapons)
        self.api.add_element("Dragon")
        self.api.add_task("Model", designElementId=rifle, boardId=1)
        self.run_tool(
            "duplicate_design_element",
            element="Weapons",
            name="Tools",
            include_tasks=True,
        )
        elements = self.api.elements
        copy, child = sorted(elements)[-2:]
        self.assertEqual(elements[copy]["name"], "Tools")
        self.assertEqual(elements[copy]["description"], "Dangerous")
        self.assertEqual(elements[child]["parentId"], copy)
        self.assertEqual(elements[rifle]["parentId"], weapons)
        task = self.api.tasks[max(self.api.tasks)]
        self.assertEqual((task["designElementId"], task["boardId"]), (child, 1))

        self.run_tool("undo_change")
        self.assertEqual(len(elements), 3)
        self.assertEqual(len(self.api.tasks), 1)

    def test_design_element_into_itself(self):
        weapons = self.api.add_element("Weapons")
        self.api.add_element("Rifle", parentId=weapons)
        self.run_tool(
            "duplicate_design_element", element="Weapons", name="Old", parent="Weapons"
        )
        self.assertEqual(len(self.api.elements), 4)


if __name__ == "__main__":
    unittest.main()
