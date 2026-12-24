"""Moves the open tasks of a board to another place, so that the board can be closed."""

from __future__ import annotations

from hacknplan_mcp.changes import ChangeSet
from hacknplan_mcp.errors import InvalidInputError
from hacknplan_mcp.items import current_fields, write_fields
from hacknplan_mcp.project import Project
from hacknplan_mcp.rendering import is_closed_task
from hacknplan_mcp.stories import MAX_TASKS_OF_A_STORY, steps_for_tasks_of
from hacknplan_mcp.tools.task_filter import MAX_SEARCHED_TASKS

MAX_MOVED_TASKS = 100  # each of them takes one or two requests


class Leftovers:
    """The open tasks of a board, and the board or backlog where they should go."""

    def __init__(self, project: Project, board: dict, destination: str) -> None:
        """Find the tasks and check that all of them can be moved."""
        self._project = project
        self._board_id = board["boardId"]
        self._destination_id = project.board_id(destination)
        if self._destination_id == self._board_id:
            raise InvalidInputError("The open tasks can't stay on the board itself.")
        for entry in project.entries("board"):
            if entry["boardId"] == self._destination_id and entry.get("closingDate"):
                raise InvalidInputError(f"{entry['name']} is closed. Choose another.")

        self._tasks = open_tasks_of(project, self._board_id)
        if len(self._tasks) > MAX_MOVED_TASKS:
            raise InvalidInputError(
                f"{board['name']} has {len(self._tasks)} open tasks, but only "
                f"{MAX_MOVED_TASKS} can be moved at once. Move some with update_tasks "
                "first."
            )

    def move(self, change: ChangeSet) -> list[str]:
        """Move the tasks and return a note about it."""
        stories = [task for task in self._tasks if task.get("isStory")]
        for story in stories:
            self._move_story(change, story)
        story_ids = {story["workItemId"] for story in stories}
        for task in self._tasks:
            if not task.get("isStory") and task.get("parentStoryId") not in story_ids:
                change.update("task", task, {"boardId": self._destination_id})

        if not self._tasks:
            return []
        place = "the backlog"
        if self._destination_id is not None:
            place = self._project.name_of("board", self._destination_id)
        numbers = ", ".join(f"#{task['workItemId']}" for task in self._tasks)
        return [f"open tasks moved to {place} ({numbers})"]

    def _move_story(self, change: ChangeSet, story: dict) -> None:
        """Move a story together with its open tasks.

        Hack'n'Plan moves all tasks of a story. The ones that are done, or on another
        board, are brought back, because only what is left over should move.
        """
        project = self._project
        moving_ids = {task["workItemId"] for task in self._tasks}
        fields = {"boardId": self._destination_id}
        undo_steps = steps_for_tasks_of(project, story, fields)
        story_id = story["workItemId"]
        staying = {
            task["workItemId"]: current_fields(project, "task", task)["boardId"]
            for task in project.tasks(MAX_TASKS_OF_A_STORY, parentStoryId=story_id)
            if task["workItemId"] not in moving_ids
        }
        change.update("task", story, fields, *undo_steps)
        for task_id, board_id in staying.items():
            if board_id != self._destination_id:
                write_fields(project, "task", task_id, {"boardId": board_id})


def open_tasks_of(project: Project, board_id: int) -> list[dict]:
    """Return all tasks of a board that aren't done yet."""
    tasks = project.tasks(MAX_SEARCHED_TASKS, boardId=board_id)
    return [task for task in tasks if not is_closed_task(task)]
