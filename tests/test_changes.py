"""Changes tasks and design elements in an imitation of Hack'n'Plan, and undoes it."""

from __future__ import annotations

import os
import tempfile
import unittest
from unittest import mock

import hacknplan_mcp.tools  # noqa: F401 (fills the list of tools)
from hacknplan_mcp import undo_log
from hacknplan_mcp.context import Context
from hacknplan_mcp.errors import ApiError, InvalidInputError, UnreadableFileError
from hacknplan_mcp.settings import Settings
from hacknplan_mcp.tools.registry import TOOLS
from tests.fake_hacknplan import FakeHackNPlan

CONFIG = """\
[hacknplan]
api_key = test
[access]
secret_key = only-for-tests-xxxxxxxxxxxxxxxxxxxx
[permissions]
tasks = write
boards = write
design_model = write
delete = undo
"""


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
        self.context = Context(Settings(config_file))
        self.api = self.context.api = FakeHackNPlan()

    def run_tool(self, name: str, **arguments) -> str:
        """Call a tool the way the AI does."""
        return TOOLS[name].run(self.context, arguments)

    def update_task(self, task_id: int, **changes) -> str:
        """Change one task."""
        return self.run_tool("update_tasks", tasks=[{"id": task_id, **changes}])


class SubtaskTest(ToolTest):
    """Adding, deleting and sorting subtasks."""

    def setUp(self):
        super().setUp()
        self.task = self.api.add_task("Dragon", subTasks=["A", "B", "C"])

    def test_add_with_other_changes(self):
        answer = self.update_task(self.task, add_subtasks=["D", "E"], comment="Hi")
        self.assertIn("subtask 'E' added, comment added", answer)
        self.assertEqual(self.api.subtask_titles(self.task), ["A", "B", "C", "D", "E"])

    def test_undo_of_added_subtasks(self):
        self.update_task(self.task, add_subtasks=["D", "E"])
        self.run_tool("undo_change")
        self.assertEqual(self.api.subtask_titles(self.task), ["A", "B", "C"])

    def test_undo_of_a_deletion_restores_place_and_state(self):
        self.update_task(self.task, check_subtasks=["B"])
        self.update_task(self.task, delete_subtasks=["B"])
        self.assertEqual(self.api.subtask_titles(self.task), ["A", "C"])
        self.run_tool("undo_change")
        self.assertEqual(self.api.subtask_titles(self.task), ["A", "B", "C"])
        states = [entry["isCompleted"] for entry in self.api.subtasks[self.task]]
        self.assertEqual(states, [False, True, False])

    def test_replacing_a_subtask_whose_id_is_used_again(self):
        self.update_task(self.task, delete_subtasks=["C"], add_subtasks=["D"])
        self.assertEqual(self.api.subtask_titles(self.task), ["A", "B", "D"])

    def test_order_when_the_first_round_fails(self):
        for stubborn_moves in range(12):
            with self.subTest(stubborn_moves=stubborn_moves):
                task = self.api.add_task("Dragon", subTasks=["A", "B", "C", "D"])
                self.api.stubborn_moves = stubborn_moves
                self.update_task(task, order_subtasks=["D", "B"])
                self.assertEqual(self.api.subtask_titles(task), ["D", "B", "A", "C"])
                self.run_tool("undo_change")
                self.assertEqual(self.api.subtask_titles(task), ["A", "B", "C", "D"])

    def test_order_that_never_works_is_reported(self):
        self.api.stubborn_moves = 10_000
        with self.assertRaisesRegex(ApiError, "didn't accept the new order"):
            self.update_task(self.task, order_subtasks=["C", "B"])


class ConversionTest(ToolTest):
    """Tasks become user stories and the other way round."""

    def category_of(self, task_id: int) -> int:
        """Return the id of the category."""
        return self.api.tasks[task_id]["categoryId"]

    def test_task_to_story_and_back(self):
        story = self.api.add_task("Story", isStory=True, categoryId=1)
        task = self.api.add_task("Dragon", parentId=story)
        self.update_task(task, is_story=True)
        self.assertTrue(self.api.tasks[task]["isStory"])
        self.assertIsNone(self.api.tasks[task]["parentId"])
        self.assertEqual(self.category_of(task), 1)

        self.run_tool("undo_change")
        self.assertFalse(self.api.tasks[task]["isStory"])
        self.assertEqual(self.api.tasks[task]["parentId"], story)
        self.assertEqual(self.category_of(task), 2)

    def test_story_to_task_gets_the_category(self):
        story = self.api.add_task("Story", isStory=True, categoryId=1)
        self.update_task(story, is_story=False, category="Bug")
        self.assertFalse(self.api.tasks[story]["isStory"])
        self.assertEqual(self.category_of(story), 3)

        self.run_tool("undo_change")
        self.assertTrue(self.api.tasks[story]["isStory"])
        self.assertEqual(self.category_of(story), 1)


class StoryTest(ToolTest):
    """Hack'n'Plan gives a task the board and the design element of its story."""

    def setUp(self):
        super().setUp()
        self.rifle = self.api.add_element("Rifle")
        self.dragon = self.api.add_element("Dragon")
        self.story = self.api.add_task(
            "Story", isStory=True, categoryId=1, boardId=1, designElementId=self.rifle
        )
        self.task = self.api.add_task("Task", boardId=2, designElementId=self.dragon)

    def place(self, task_id: int) -> tuple:
        """Return the board and the design element of a task."""
        task = self.api.tasks[task_id]
        return task.get("boardId"), task.get("designElementId")

    def create(self, **fields) -> int:
        """Create a task in the story and return its number."""
        task = {"title": "New", "category": "Bug", "story": str(self.story), **fields}
        self.run_tool("create_tasks", tasks=[task])
        return max(self.api.tasks)

    def test_new_task_keeps_what_was_asked_for(self):
        new_task = self.create(board="Release", design_element="Dragon")
        self.assertEqual(self.place(new_task), (2, self.dragon))
        new_task = self.create(board="backlog")
        self.assertEqual(self.place(new_task), (None, self.rifle))

    def test_new_task_follows_the_story_otherwise(self):
        self.assertEqual(self.place(self.create()), (1, self.rifle))

    def test_copy_is_in_the_same_place(self):
        self.create(board="Release", design_element="")
        self.run_tool("duplicate_task", task=self.story)
        self.assertEqual(self.place(max(self.api.tasks)), (2, None))

    def test_joining_a_story_and_undo(self):
        answer = self.update_task(self.task, story=self.story)
        self.assertIn("story: #3, board: Sprint, design element: Rifle", answer)
        self.assertEqual(self.place(self.task), (1, self.rifle))
        self.run_tool("undo_change")
        self.assertEqual(self.place(self.task), (2, self.dragon))
        self.assertIsNone(self.api.tasks[self.task]["parentId"])

    def test_joining_a_story_with_a_place_of_its_own(self):
        # It's on this board already, but the story would replace it
        self.update_task(self.task, story=self.story, board="Release")
        self.assertEqual(self.place(self.task), (2, self.rifle))

    def test_changing_to_another_story_and_back(self):
        other_story = self.api.add_task("Other", isStory=True, categoryId=1, boardId=2)
        task = self.create(board="Release", design_element="Dragon")
        self.update_task(task, story=other_story)
        self.assertEqual(self.place(task), (2, None))
        self.run_tool("undo_change")
        self.assertEqual(self.place(task), (2, self.dragon))
        self.assertEqual(self.api.tasks[task]["parentId"], self.story)

    def test_moving_a_story_and_undo(self):
        follower = self.create()
        independent = self.create(board="backlog", design_element="Dragon")
        deleted = self.create(board="backlog")
        self.update_task(self.story, board="Release")
        self.assertEqual(self.place(independent), (2, self.dragon))
        del self.api.tasks[deleted]
        self.assertIn(f"no task #{deleted}", self.run_tool("undo_change"))
        self.assertEqual(self.place(self.story), (1, self.rifle))
        self.assertEqual(self.place(follower), (1, self.rifle))
        self.assertEqual(self.place(independent), (None, self.dragon))


class DesignElementTest(ToolTest):
    """Elements without a description, for which every change gets an error 500."""

    def test_change_without_description_can_be_undone(self):
        folder = self.api.add_element("Weapons")
        element = self.api.add_element("Rifle", parentId=folder)
        changes = {"id": element, "name": "Bow", "parent": ""}
        answer = self.run_tool("save_design_elements", elements=[changes])
        self.assertIn("undo_change can take it back", answer)
        self.assertEqual(self.api.elements[element]["name"], "Bow")
        self.assertIsNone(self.api.elements[element]["parentId"])

        self.run_tool("undo_change")
        self.assertEqual(self.api.elements[element]["name"], "Rifle")
        self.assertEqual(self.api.elements[element]["parentId"], folder)

    def test_real_problem_is_still_reported(self):
        element = self.api.add_element("Rifle")
        self.api.saves_changes = False
        with self.assertRaisesRegex(ApiError, "error 500"):
            self.run_tool(
                "save_design_elements", elements=[{"id": element, "name": "Bow"}]
            )


class UndoTest(ToolTest):
    """Nothing that was added later disappears together with a new item."""

    def test_new_element_with_later_contents_stays(self):
        self.run_tool(
            "save_design_elements",
            elements=[
                {"name": "Weapons", "type": "System"},
                {"name": "Rifle", "type": "Object", "parent": "Weapons"},
            ],
        )
        rifle = max(self.api.elements)
        scope = self.api.add_element("Scope", parentId=rifle)
        with self.assertRaisesRegex(InvalidInputError, "Scope"):
            self.run_tool("undo_change")
        self.assertEqual(len(self.api.elements), 3)

        self.api.elements[scope]["parentId"] = None
        self.run_tool("undo_change")
        self.assertEqual(list(self.api.elements), [scope])

    def test_new_story_with_later_tasks_stays(self):
        self.run_tool(
            "create_tasks",
            category="Bug",
            tasks=[
                {"title": "Story", "is_story": True},
                {"title": "Own task", "story": "Story"},
            ],
        )
        story = min(self.api.tasks)
        task = self.api.add_task("Later task", parentId=story)
        with self.assertRaisesRegex(InvalidInputError, "Later task"):
            self.run_tool("undo_change")
        self.assertEqual(len(self.api.tasks), 3)

        self.api.tasks[task]["parentId"] = None
        self.run_tool("undo_change")
        self.assertEqual(list(self.api.tasks), [task])


class TagTest(ToolTest):
    """Tags of the project, and what happens to the tasks that have them."""

    def setUp(self):
        super().setUp()
        self.run_tool("save_tags", tags=[{"name": "Art", "color": "E5484D"}])
        self.tag = max(self.api.tags)

    def save(self, *tags: dict) -> str:
        """Create or change tags."""
        return self.run_tool("save_tags", tags=list(tags))

    def test_the_list_is_read_once_for_all_tags(self):
        self.save({"name": "Sound"}, {"name": "Music"})
        self.run_tool("get_project")
        with mock.patch.object(self.api, "request", wraps=self.api.request) as request:
            self.save(
                {"tag": "Art", "color": "#111111"},
                {"tag": "Sound", "name": "Noise"},
                {"tag": "Music", "color": "#222222"},
            )
        methods = [call.args[0] for call in request.call_args_list]
        self.assertEqual(methods.count("GET"), 1)

    def test_create_and_undo(self):
        self.assertEqual(self.api.tags[self.tag]["color"], "#e5484d")
        self.save({"name": "Sound"}, {"name": "Level design"})
        colors = [tag["color"] for tag in self.api.tags.values()]
        self.assertEqual(colors, ["#e5484d", "#b3bac5", "#b3bac5"])
        self.assertIn(
            f"Tags: Art (id {self.tag}, #e5484d), Sound", self.run_tool("get_project")
        )
        self.run_tool("undo_change")
        self.assertEqual(list(self.api.tags), [self.tag])

    def test_change_and_undo(self):
        answer = self.save({"tag": "art", "name": "Artwork", "color": "#00ff00"})
        self.assertIn("name: Artwork, color: #00ff00", answer)
        self.run_tool("undo_change")
        self.assertEqual(self.api.tags[self.tag]["name"], "Art")
        self.assertEqual(self.api.tags[self.tag]["color"], "#e5484d")

    def test_undo_restores_a_missing_color(self):
        self.api.tags[self.tag].update(color=None, icon="star")
        self.save({"tag": "Art", "color": "#00ff00"})
        self.run_tool("undo_change")
        self.assertIsNone(self.api.tags[self.tag]["color"])
        self.assertEqual(self.api.tags[self.tag]["icon"], "star")

    def test_mistakes_change_nothing(self):
        before = {key: dict(tag) for key, tag in self.api.tags.items()}
        for mistake in (
            [{"name": "New"}, {"name": "ART"}],
            [{"name": "New"}, {"name": "new"}],
            [{"name": "New"}, {"tag": "Art", "name": "New"}],
            [{"name": "New", "color": "red"}],
            [{"name": " "}],
            [{"tag": "Unknown", "name": "New"}],
            [{"tag": "Art", "name": "A"}, {"tag": "Art", "name": "B"}],
        ):
            with self.subTest(mistake=mistake), self.assertRaises(InvalidInputError):
                self.save(*mistake)
        self.assertEqual(self.api.tags, before)

    def test_tag_in_use_is_not_undone(self):
        task = self.api.add_task("Dragon")
        self.update_task(task, add_tags=["Art"])
        with self.assertRaisesRegex(InvalidInputError, f"used by tasks: #{task}"):
            self.run_tool("undo_change", change=1)
        self.run_tool("undo_change")
        self.run_tool("undo_change", change=1)
        self.assertEqual(self.api.tags, {})

    def test_find_by_tag(self):
        self.api.add_task("Dragon", tagIds=[self.tag])
        self.api.add_task("Castle")
        answer = self.run_tool("find_tasks", tag="Art")
        self.assertIn("Dragon", answer)
        self.assertNotIn("Castle", answer)

    def test_delete_and_undo(self):
        self.context.settings.delete_mode = "yes"
        tasks = [self.api.add_task(name, tagIds=[self.tag]) for name in "AB"]
        answer = self.run_tool("delete_item", kind="tag", item_id=self.tag)
        self.assertIn("tasks with it: 2", answer)
        self.assertEqual(self.api.tasks[tasks[0]]["tagIds"], [])
        self.run_tool("undo_change")
        (new_tag,) = self.api.tags
        self.assertEqual(self.api.tags[new_tag]["name"], "Art")
        for task in tasks:
            self.assertEqual(self.api.tasks[task]["tagIds"], [new_tag])


class SortTest(ToolTest):
    """The order that Hack'n'Plan promises, but doesn't deliver."""

    def test_last_change_first(self):
        self.api.add_task("Changed first", updateDate="2026-12-24T08:00:00Z")
        self.api.add_task("Changed last", updateDate="2026-12-24T08:00:00.5Z")
        self.api.add_task("Never changed")
        lines = self.run_tool("find_tasks", sort="updated").splitlines()
        titles = [line.split(" | ")[0].split(" ", 1)[1] for line in lines]
        self.assertEqual(titles, ["Changed last", "Changed first", "Never changed"])


class AttachmentTest(ToolTest):
    """Hack'n'Plan gives the size of a file in KB."""

    def setUp(self):
        super().setUp()
        self.task = self.api.add_task("Dragon")

    def attach(self, size: int) -> None:
        """Attach a file to all tasks."""
        file = {"name": "a.txt", "size": size, "url": "https://example.com/a.txt"}
        entry = {"attachmentId": 1, "file": file, "creationDate": "2026-12-23T12:00:00"}
        self.api.attachments = [entry]

    def test_list_shows_the_size(self):
        self.attach(36)
        self.assertIn("a.txt (id 1, 36 KB", self.run_tool("get_tasks", ids=[self.task]))

    def test_large_file_is_not_downloaded(self):
        self.attach(30 * 1024)
        with self.assertRaisesRegex(UnreadableFileError, r"too large .*\(30.0 MB\)"):
            self.run_tool("read_attachment", task=self.task)


class ProgressTest(ToolTest):
    """The numbers of a board before and after it has started."""

    def progress(self, **metrics) -> str:
        """Return the last line of the answer."""
        self.api.metrics = metrics
        return self.run_tool("get_progress", board="Sprint").splitlines()[-1]

    def test_started_board_counts_what_was_added_later(self):
        answer = self.progress(
            totalWorkItems=1,
            totalWorkItemsVariation=2,
            openWorkItems=2,
            closedWorkItems=1,
            estimatedCost=2,
            estimatedCostVariation=5,
            remainingCost=3,
        )
        self.assertIn("1 of 3 tasks done (33%) | estimated 7 h", answer)
        self.assertIn("remaining 3 h", answer)

    def test_total_that_is_up_to_date_already(self):
        answer = self.progress(
            totalWorkItems=3,
            totalWorkItemsVariation=2,
            openWorkItems=3,
            closedWorkItems=0,
            estimatedCost=7,
            estimatedCostVariation=5,
        )
        self.assertIn("0 of 3 tasks done (0%) | estimated 7 h", answer)


if __name__ == "__main__":
    unittest.main()
