"""Keeps tasks on the right board when they belong to a user story.

A task gets the board and the design element of its story whenever it joins the story,
and again whenever those of the story change. Hack'n'Plan does this by itself and
ignores other values in the same request. A later request can give a task a board or a
design element of its own.
"""

from __future__ import annotations

from hacknplan_mcp.items import (
    SHARED_WITH_STORY,
    current_fields,
    find_differences,
    read_item,
    write_fields,
)
from hacknplan_mcp.project import Project

MAX_TASKS_OF_A_STORY = 1000


def keep_own_place(project: Project, kind: str, item: dict, wanted: dict) -> dict:
    """Give a new task the board and design element that it was meant to have.

    'wanted' has the fields with which it was created. What isn't in there may come from
    the story. Return the task as it is now. Other kinds of items stay as they are.
    """
    if kind != "task" or not wanted.get("parentId"):
        return item
    place = {field: wanted[field] for field in SHARED_WITH_STORY if field in wanted}
    _, replaced = find_differences(project, "task", item, place)
    if not replaced:
        return item
    write_fields(project, "task", item["workItemId"], replaced)
    return read_item(project, "task", item["workItemId"])


def place_of_story(project: Project, story_id: int) -> dict:
    """Return the board and the design element of a story."""
    story = read_item(project, "task", story_id)
    fields = current_fields(project, "task", story)
    return {field: fields[field] for field in SHARED_WITH_STORY}


def steps_for_tasks_of(project: Project, story: dict, wanted: dict) -> list[dict]:
    """Return undo steps for the tasks that have a place of their own.

    They lose it when the story gets the 'wanted' fields. When that is taken back, all
    tasks follow the story to its old place. From there, these steps bring the others
    back to where they were.
    """
    place = {field: wanted[field] for field in SHARED_WITH_STORY if field in wanted}
    changed_fields, _ = find_differences(project, "task", story, place)
    if not story.get("isStory") or not changed_fields:
        return []
    steps = []
    story_id = story["workItemId"]
    for task in project.tasks(MAX_TASKS_OF_A_STORY, parentStoryId=story_id):
        fields = current_fields(project, "task", task)
        own_place = {field: fields[field] for field in changed_fields}
        after_undo, before = find_differences(project, "task", story, own_place)
        if before:
            step = {"set": "task", "id": task["workItemId"]}
            steps.append({**step, "old": before, "new": after_undo})
    return steps
