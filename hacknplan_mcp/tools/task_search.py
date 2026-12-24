"""Tools that find and read tasks."""

from __future__ import annotations

import heapq
import itertools
from collections.abc import Callable

from hacknplan_mcp.errors import InvalidInputError, NotFoundError
from hacknplan_mcp.items import item_path, read_item
from hacknplan_mcp.project import Project
from hacknplan_mcp.rendering import author_and_date, describe_task, section
from hacknplan_mcp.schema import array, boolean, integer, string
from hacknplan_mcp.text import format_date, join_parts, labeled
from hacknplan_mcp.tools.attachments import describe_attachments
from hacknplan_mcp.tools.comments import describe_comments
from hacknplan_mcp.tools.registry import Tool
from hacknplan_mcp.tools.task_fields import read_dependencies
from hacknplan_mcp.tools.task_filter import (
    FILTER_INPUTS,
    MAX_SEARCHED_TASKS,
    NEWEST_FIRST,
    TaskFilter,
    closing_date,
    estimate,
    last_change,
)
from hacknplan_mcp.tools.time_tracking import describe_time_entries
from hacknplan_mcp.type_hints import Any

MAX_TASKS_OF_A_STORY = 200
MAX_CHECKED_DEPENDENCIES = 200  # each task with dependencies takes a request

# Names for the AI -> names that the API uses
SORT_FIELDS = {
    "id": "id",
    "name": "name",
    "due": "duedate",
    "importance": "importancelevel",
}
# The server sorts by these itself, the latest or highest first
OWN_SORT_KEYS: dict[str, Callable[[dict], Any]] = {
    "updated": last_change,
    "closed": closing_date,
    "estimate": estimate,
}


@Tool(
    title="Find tasks",
    areas=("tasks",),
    inputs={
        **FILTER_INPUTS,
        "sort": string(choices=(*SORT_FIELDS, *OWN_SORT_KEYS, "position")),
        "reverse": boolean("The opposite order"),
        "limit": integer("Default 50", maximum=200),
    },
)
def find_tasks(
    project: Project,
    sort: str = "id",
    reverse: bool = False,
    limit: int = 50,
    **filters: str | float,
) -> str:
    """Search tasks, one line each. All filters are optional and can be combined.

    The days of 'since' and 'before' are included. sort=updated and sort=closed start
    with the latest, sort=estimate with the highest. sort=position shows the cards of a
    board from top to bottom, stage by stage. Hack'n'Plan often doesn't know when a task
    was closed. Then the closing date is that of its last change.
    """
    if sort == "closed":
        filters.setdefault("status", "closed")
    task_filter = TaskFilter(project, filters)
    wanted = limit + 1  # the extra one shows whether there are more
    if sort in OWN_SORT_KEYS:
        pick = heapq.nsmallest if reverse else heapq.nlargest
        found = pick(wanted, task_filter.find(**NEWEST_FIRST), OWN_SORT_KEYS[sort])
    elif sort == "position":
        if not task_filter.query.get("boardId"):
            raise InvalidInputError("sort=position needs a board.")
        pick = heapq.nlargest if reverse else heapq.nsmallest
        found = pick(wanted, task_filter.find(), _card_position(project))
    else:
        direction = "desc" if reverse else "asc"
        order = {"sortField": SORT_FIELDS[sort], "sortMode": direction}
        found = list(itertools.islice(task_filter.find(**order), wanted))

    lines = [describe_task(project, task) for task in found[:limit]]
    if len(found) > limit:
        lines.append(
            f"There are more. Showing the first {limit}: narrow the search or "
            "raise 'limit'."
        )
    elif task_filter.searched_tasks == MAX_SEARCHED_TASKS:
        lines.append(
            f"Only the first {MAX_SEARCHED_TASKS} tasks were searched. Narrow the "
            "search with a board or a stage."
        )
    return "\n".join(lines) or "No tasks found."


@Tool(
    title="Read tasks",
    areas=("tasks",),
    inputs={
        "ids": array(integer(), "Task numbers", max_items=10),
        "find_blocked": boolean("Also find the tasks that wait for these. Slower"),
    },
    required=("ids",),
)
def get_tasks(project: Project, ids: list[int], find_blocked: bool = False) -> str:
    """Show everything about up to 10 tasks.

    That is the description, subtasks, dependencies, comments, logged time and
    attachments.
    """
    waiting_tasks = _find_waiting_tasks(project, ids) if find_blocked else {}
    descriptions = []
    for task_id in ids:
        try:
            task = read_item(project, "task", task_id)
        except NotFoundError as error:
            descriptions.append(str(error))
        else:
            lines = _describe_details(project, task)
            if find_blocked:
                lines += ["Blocks:", *(waiting_tasks[task_id] or ["nothing"])]
            descriptions.append("\n".join(lines))
    return "\n\n---\n\n".join(descriptions)


def _find_waiting_tasks(project: Project, ids: list[int]) -> dict[int, list[str]]:
    """Return for each of these tasks which other tasks depend on it.

    Hack'n'Plan only answers the opposite question, so every task with dependencies has
    to be asked.
    """
    waiting_tasks: dict[int, list[str]] = {task_id: [] for task_id in ids}
    tasks = (t for t in project.tasks(MAX_SEARCHED_TASKS) if t.get("hasDependencies"))
    for task in itertools.islice(tasks, MAX_CHECKED_DEPENDENCIES):
        for required_id in read_dependencies(project, task):
            if required_id in waiting_tasks:
                waiting_tasks[required_id].append(describe_task(project, task))
    if next(tasks, None):
        note = f"(only {MAX_CHECKED_DEPENDENCIES} tasks with dependencies were checked)"
        for lines in waiting_tasks.values():
            lines.append(note)
    return waiting_tasks


def _card_position(project: Project) -> Callable[[dict], tuple[int, int]]:
    """Return a function that says where people see a card: its column and its place."""
    stages = project.entries("stage")
    columns = {stage["stageId"]: number for number, stage in enumerate(stages)}
    return lambda task: (
        columns.get(task["stage"]["stageId"], len(columns)),
        task.get("boardIndex") or 0,
    )


def _describe_details(project: Project, task: dict) -> list[str]:
    """Describe a task with all of its parts."""
    task_id = task["workItemId"]
    path = item_path(project, "task", task_id)
    lines = [
        describe_task(project, task),
        join_parts(
            f"created by {author_and_date(task)}",
            labeled("changed ", format_date(task.get("updateDate"))),
            labeled("starts ", format_date(task.get("startDate"))),
            separator=", ",
        ),
        "Description:",
        task.get("description") or "(empty)",
    ]

    subtasks = [
        f"[{'x' if subtask['isCompleted'] else ' '}] {subtask['title']} "
        f"(id {subtask['subTaskId']})"
        for subtask in project.api.get_list(f"{path}/subtasks")
    ]
    lines += section("Subtasks", subtasks)

    if task.get("isStory"):
        children = project.tasks(MAX_TASKS_OF_A_STORY, parentStoryId=task_id)
        lines += section("Tasks", [describe_task(project, child) for child in children])
    if task.get("hasDependencies") or task.get("isBlocked"):
        dependencies = [
            describe_task(project, entry["workItem"])
            for entry in project.api.get_list(f"{path}/dependencies")
        ]
        lines += section("Depends on", dependencies)
    if task.get("loggedCost"):
        lines += section("Logged time", describe_time_entries(project, task_id))
    lines += section("Comments", describe_comments(project, "task", task_id))
    lines += section("Attachments", describe_attachments(project, "task", task_id))
    return lines
