"""Finds tasks by their properties."""

from __future__ import annotations

import itertools
from collections.abc import Callable, Iterator

from hacknplan_mcp.project import Project
from hacknplan_mcp.rendering import author_of, is_closed_task
from hacknplan_mcp.schema import integer, number, string
from hacknplan_mcp.text import format_date, nested, normalize, parse_date
from hacknplan_mcp.tools.inputs import (
    CHILD_ELEMENTS,
    DATE,
    DESIGN_ELEMENT,
    find_design_element,
)
from hacknplan_mcp.tools.task_fields import read_dependencies, translate_value

MAX_SEARCHED_TASKS = 2000
MAX_TASKS_WITH_TAG = 10_000
MAX_CHECKED_DEPENDENCIES = 200  # each task with dependencies takes a request

# Where tasks can be. Several tools use these filters.
PLACE_INPUTS = {
    "board": string("Name, id or 'backlog'"),
    "milestone": string(),
    "design_element": DESIGN_ELEMENT,
    "include_child_elements": CHILD_ELEMENTS,
    "story": integer("Number of a story, to get its tasks"),
}
FILTER_INPUTS = {
    "text": string("Words in title or description"),
    **PLACE_INPUTS,
    "stage": string(),
    "category": string(),
    "importance": string(),
    "tag": string(),
    "assigned_to": string("Member name, 'me' or 'nobody'"),
    "created_by": string("Member name or 'me'"),
    "status": string("Default: open", choices=("open", "closed", "all")),
    "due_since": DATE,
    "due_before": DATE,
    "created_since": DATE,
    "created_before": DATE,
    "updated_since": DATE,
    "closed_since": DATE,
    "closed_before": DATE,
    "min_estimate": number(),
    "max_estimate": number("0 finds tasks without an estimate"),
}

# These filters are applied by Hack'n'Plan itself: our name -> the name in the API
QUERY_FIELDS = {
    "text": "searchTerms",
    "board": "boardId",
    "design_element": "designElementId",
    "story": "parentStoryId",
    "assigned_to": "userId",
    "milestone": "milestoneId",
    "stage": "stageId",
    "category": "categoryId",
    "importance": "importanceLevelId",
}
NOBODY = "nobody"
NEWEST_FIRST = {"sortField": "id", "sortMode": "desc"}


class TaskFilter:
    """Searches for tasks. Filters that Hack'n'Plan doesn't know are applied here."""

    def __init__(self, project: Project, filters: dict) -> None:
        """Translate names into ids. An empty text means that a filter isn't used."""
        filters = {name: value for name, value in filters.items() if value != ""}
        self._project = project
        self._conditions = _find_conditions(project, filters)
        self.query = {
            field: translate_value(project, name, filters[name])
            for name, field in QUERY_FIELDS.items()
            if name in filters
        }
        if "board" in filters:
            self.query["boardId"] = self.query["boardId"] or 0  # 0 is the backlog
        self.searched_tasks = 0

    def find(self, **order: str) -> Iterator[dict]:
        """Return the tasks that fit, and count how many were searched.

        They are read page by page. A task that doesn't fit is forgotten immediately.
        """
        for task in self._project.tasks(MAX_SEARCHED_TASKS, **self.query, **order):
            self.searched_tasks += 1
            if all(is_met(task) for is_met in self._conditions):
                yield task


def _find_conditions(project: Project, filters: dict) -> list[Callable[[dict], bool]]:
    """Return a function for each filter that Hack'n'Plan doesn't know.

    These filters are taken out of 'filters'. What is left goes to Hack'n'Plan.
    """
    conditions = [_status_condition(filters)]
    if "assigned_to" in filters:
        project.settings.require_read("tasks.assigned_members")
    if "tag" in filters:
        tag_id = project.id_of("tag", filters["tag"])
        conditions.append(lambda task: _has_tag(task, tag_id))
    if normalize(filters.get("assigned_to", "")) == NOBODY:
        del filters["assigned_to"]
        conditions.append(lambda task: not task.get("assignedUsers"))
    if "created_by" in filters:
        creator_id = project.member_id(filters["created_by"])
        conditions.append(lambda task: author_of(task).get("id") == creator_id)
    if filters.get("include_child_elements") and "design_element" in filters:
        top_element = find_design_element(project, filters.pop("design_element"))
        branch_ids = {element.id for element in project.design_branch(top_element)}
        conditions.append(
            lambda task: nested(task, "designElement", "designElementId") in branch_ids
        )
    if "min_estimate" in filters or "max_estimate" in filters:
        lowest = filters.get("min_estimate", 0)
        highest = filters.get("max_estimate", float("inf"))
        conditions.append(lambda task: lowest <= estimate(task) <= highest)
    conditions += [
        _date_condition(read_date, filters.get(since, ""), filters.get(before, ""))
        for since, before, read_date in DATE_FILTERS
        if since in filters or before in filters
    ]
    return conditions


def _status_condition(filters: dict) -> Callable[[dict], bool]:
    """Return whether open tasks, closed tasks or all of them are wanted."""
    # Without a wish, only open tasks are shown. But tasks in a closed stage, and those
    # with a closing date, are never open
    shows_all = {"stage", "closed_since", "closed_before"} & filters.keys()
    status = filters.get("status", "all" if shows_all else "open")
    if status == "all":
        return lambda task: True
    return lambda task: is_closed_task(task) == (status == "closed")


def _date_condition(
    read_date: Callable[[dict], str | None], since: str, before: str
) -> Callable[[dict], bool]:
    """Return whether a date of a task is within two days, both included."""
    first_day = format_date(parse_date(since))
    last_day = format_date(parse_date(before)) or "9999"

    def is_within(task: dict) -> bool:
        date = format_date(read_date(task))
        return bool(date) and first_day <= date <= last_day

    return is_within


def estimate(task: dict) -> float:
    """Return the estimate of a task. It's 0 if there is none."""
    return task.get("estimatedCost") or 0


def closing_date(task: dict) -> str:
    """Return when a task was closed. An open task has an empty text.

    There is a field for it, but Hack'n'Plan leaves it empty when a task gets done. In
    that case, the last change is the best that is known.
    """
    if not is_closed_task(task):
        return ""
    return (task.get("closingDate") or "").rstrip("Z") or last_change(task)


def last_change(task: dict) -> str:
    """Return when a task was changed or created, as a text that can be compared.

    Hack'n'Plan accepts sorting by it, but answers with the newest task first, even if
    an older one was changed later. So the tools have to sort the tasks themselves.
    """
    return (task.get("updateDate") or task.get("creationDate") or "").rstrip("Z")


def tasks_with_tag(project: Project, tag_id: int) -> list[int]:
    """Return the numbers of all tasks with a tag. Hack'n'Plan can't search for it."""
    tasks = project.tasks(MAX_TASKS_WITH_TAG)
    return [task["workItemId"] for task in tasks if _has_tag(task, tag_id)]


def find_waiting_tasks(
    project: Project, ids: list[int]
) -> tuple[dict[int, list[dict]], bool]:
    """Return for each of these tasks which others depend on it, and if that's all.

    Hack'n'Plan only answers the opposite question, so every task with dependencies has
    to be asked.
    """
    waiting_tasks: dict[int, list[dict]] = {task_id: [] for task_id in ids}
    tasks = (t for t in project.tasks(MAX_SEARCHED_TASKS) if t.get("hasDependencies"))
    for task in itertools.islice(tasks, MAX_CHECKED_DEPENDENCIES):
        for required_id in read_dependencies(project, task):
            if required_id in waiting_tasks:
                waiting_tasks[required_id].append(task)
    is_complete = next(tasks, None) is None
    return waiting_tasks, is_complete


def _has_tag(task: dict, tag_id: int) -> bool:
    """Return whether a task has this tag."""
    return any(tag["tagId"] == tag_id for tag in task.get("tags") or [])


# Two filters for each date: since which day, until which day, and how to read the date
DATE_FILTERS = (
    ("due_since", "due_before", lambda task: task.get("dueDate")),
    ("created_since", "created_before", lambda task: task.get("creationDate")),
    ("updated_since", "", last_change),
    ("closed_since", "closed_before", closing_date),
)
