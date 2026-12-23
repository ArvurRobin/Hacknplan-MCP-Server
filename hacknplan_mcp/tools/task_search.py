"""Tools that find and read tasks."""

from __future__ import annotations

from collections.abc import Iterable

from hacknplan_mcp.errors import InvalidInputError, NotFoundError
from hacknplan_mcp.items import item_path, read_item
from hacknplan_mcp.project import Project
from hacknplan_mcp.rendering import author_and_date, describe_task, section
from hacknplan_mcp.schema import array, integer, string
from hacknplan_mcp.text import format_date, join_parts
from hacknplan_mcp.tools.attachments import describe_attachments
from hacknplan_mcp.tools.comments import describe_comments
from hacknplan_mcp.tools.registry import tool
from hacknplan_mcp.tools.task_filter import (
    FILTER_INPUTS,
    MAX_SEARCHED_TASKS,
    TaskFilter,
    last_changed_first,
)
from hacknplan_mcp.tools.time_tracking import describe_time_entries

MAX_TASKS_OF_A_STORY = 200

# Names for Claude -> names that the API uses
SORT_FIELDS = {
    "id": "id",
    "name": "name",
    "due": "duedate",
    "importance": "importancelevel",
}


@tool(
    title="Find tasks",
    areas=("tasks",),
    inputs={
        **FILTER_INPUTS,
        "sort": string(choices=(*SORT_FIELDS, "updated", "position")),
        "limit": integer("Default 50", maximum=200),
    },
)
def find_tasks(
    project: Project, sort: str = "id", limit: int = 50, **filters: str | int
) -> str:
    """Search tasks, one line each. All filters are optional and can be combined.

    sort=updated shows what changed recently. sort=position shows the cards of a board
    from top to bottom, stage by stage.
    """
    task_filter = TaskFilter(project, filters)
    tasks: Iterable[dict]
    if sort == "position":
        tasks = _tasks_by_position(project, task_filter)
    elif sort == "updated":
        tasks = last_changed_first(project, task_filter.query)
    else:
        tasks = project.tasks(
            MAX_SEARCHED_TASKS,
            **task_filter.query,
            sortField=SORT_FIELDS[sort],
            sortMode="asc",
        )

    lines: list[str] = []
    searched_tasks = 0
    for task in tasks:
        searched_tasks += 1
        if not task_filter.matches(task):
            continue
        if len(lines) == limit:
            lines.append(
                f"There are more. Showing the first {limit}: narrow the search or "
                "raise 'limit'."
            )
            break
        lines.append(describe_task(project, task))
    if searched_tasks == MAX_SEARCHED_TASKS:
        lines.append(
            f"Only the first {MAX_SEARCHED_TASKS} tasks were searched. Narrow the "
            "search with a board or a stage."
        )
    return "\n".join(lines) or "No tasks found."


@tool(
    title="Read tasks",
    areas=("tasks",),
    inputs={"ids": array(integer(), "Task numbers", max_items=10)},
    required=("ids",),
)
def get_tasks(project: Project, ids: list[int]) -> str:
    """Show everything about up to 10 tasks.

    That is the description, subtasks, dependencies, comments, logged time and
    attachments.
    """
    descriptions = []
    for task_id in ids:
        try:
            task = read_item(project, "task", task_id)
        except NotFoundError as error:
            descriptions.append(str(error))
        else:
            descriptions.append("\n".join(_describe_details(project, task)))
    return "\n\n---\n\n".join(descriptions)


def _tasks_by_position(project: Project, task_filter: TaskFilter) -> list[dict]:
    """Return the cards of a board in the order in which people see them."""
    if not task_filter.query.get("boardId"):
        raise InvalidInputError("sort=position needs a board.")
    stages = project.entries("stage")
    columns = {stage["stageId"]: number for number, stage in enumerate(stages)}
    return sorted(
        project.tasks(MAX_SEARCHED_TASKS, **task_filter.query),
        key=lambda task: (
            columns.get(task["stage"]["stageId"], len(columns)),
            task.get("boardIndex") or 0,
        ),
    )


def _describe_details(project: Project, task: dict) -> list[str]:
    """Describe a task with all of its parts."""
    task_id = task["workItemId"]
    path = item_path(project, "task", task_id)
    updated = format_date(task.get("updateDate"))
    starts = format_date(task.get("startDate"))
    lines = [
        describe_task(project, task),
        join_parts(
            f"created by {author_and_date(task)}",
            updated and f"changed {updated}",
            starts and f"starts {starts}",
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
        dependencies = project.api.get_list(f"{path}/dependencies")
        lines += section(
            "Depends on",
            [describe_task(project, entry["workItem"]) for entry in dependencies],
        )
    if task.get("loggedCost"):
        lines += section("Logged time", describe_time_entries(project, task_id))
    lines += section("Comments", describe_comments(project, "task", task_id))
    lines += section("Attachments", describe_attachments(project, "task", task_id))
    return lines
