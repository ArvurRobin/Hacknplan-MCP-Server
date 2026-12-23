"""Finds tasks by their properties."""

from __future__ import annotations

from collections.abc import Iterator

from hacknplan_mcp.project import Project
from hacknplan_mcp.rendering import is_closed_task
from hacknplan_mcp.schema import integer, string
from hacknplan_mcp.text import format_date, parse_date
from hacknplan_mcp.tools.inputs import DATE, DESIGN_ELEMENT
from hacknplan_mcp.tools.task_fields import translate_value

MAX_SEARCHED_TASKS = 2000
MAX_TASKS_WITH_TAG = 10_000

# Where tasks can be. Several tools use these filters.
PLACE_INPUTS = {
    "board": string("Name, id or 'backlog'"),
    "milestone": string(),
    "design_element": DESIGN_ELEMENT,
    "story": integer("Number of a story, to get its tasks"),
}
FILTER_INPUTS = {
    "text": string("Words in title or description"),
    **PLACE_INPUTS,
    "stage": string(),
    "category": string(),
    "importance": string(),
    "tag": string(),
    "assigned_to": string("Member name or 'me'"),
    "status": string("Default: open", choices=("open", "closed", "all")),
    "due_before": DATE,
    "updated_since": DATE,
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
NEWEST_FIRST = {"sortField": "id", "sortMode": "desc"}


class TaskFilter:
    """Searches for tasks. Filters that Hack'n'Plan doesn't know are applied here."""

    def __init__(self, project: Project, filters: dict) -> None:
        """Translate names into ids. An empty text means that a filter isn't used."""
        filters = {name: value for name, value in filters.items() if value != ""}
        self._project = project
        self.query = {
            field: translate_value(project, name, filters[name])
            for name, field in QUERY_FIELDS.items()
            if name in filters
        }
        if "board" in filters:
            self.query["boardId"] = self.query["boardId"] or 0  # 0 is the backlog
        self._tag_id = project.id_of("tag", filters["tag"]) if "tag" in filters else 0
        self._due_before = _normalized_date(filters.get("due_before", ""))
        self._updated_since = _normalized_date(filters.get("updated_since", ""))
        # Tasks in a closed stage are always closed, so a stage alone shows all of them
        default_status = "all" if "stage" in filters else "open"
        self._status = filters.get("status", default_status)
        self.searched_tasks = 0

    def find(self, **order: str) -> Iterator[dict]:
        """Return the tasks that fit, and count how many were searched.

        They are read page by page. A task that doesn't fit is forgotten immediately.
        """
        tasks = self._project.tasks(MAX_SEARCHED_TASKS, **self.query, **order)
        for task in tasks:
            self.searched_tasks += 1
            if self._matches(task):
                yield task

    def _matches(self, task: dict) -> bool:
        """Apply the filters that Hack'n'Plan doesn't know."""
        if self._status != "all" and is_closed_task(task) != (self._status == "closed"):
            return False
        if self._tag_id and not _has_tag(task, self._tag_id):
            return False
        due_date = format_date(task.get("dueDate")) if self._due_before else ""
        if self._due_before and not "" < due_date <= self._due_before:
            return False  # tasks without a due date never match
        if not self._updated_since:
            return True
        return format_date(last_change(task)) >= self._updated_since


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


def _has_tag(task: dict, tag_id: int) -> bool:
    """Return whether a task has this tag."""
    return any(tag["tagId"] == tag_id for tag in task.get("tags") or [])


def _normalized_date(text: str) -> str:
    """Check a date and return it as YYYY-MM-DD, which can be compared as text."""
    return format_date(parse_date(text))
