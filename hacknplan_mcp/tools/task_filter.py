"""Finds tasks by their properties."""

from __future__ import annotations

from hacknplan_mcp.project import Project
from hacknplan_mcp.rendering import is_closed_task
from hacknplan_mcp.schema import integer, string
from hacknplan_mcp.text import format_date, parse_date

MAX_SEARCHED_TASKS = 2000
MAX_TASKS_WITH_TAG = 10_000

# Where tasks can be. Several tools use these filters.
PLACE_INPUTS = {
    "board": string("Name, id or 'backlog'"),
    "milestone": string(),
    "design_element": string("Name, id or path like 'Weapons > Rifle'"),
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
    "due_before": string("YYYY-MM-DD"),
    "updated_since": string("YYYY-MM-DD"),
}


class TaskFilter:
    """Filters for tasks. Those that Hack'n'Plan doesn't know are applied here."""

    def __init__(self, project: Project, filters: dict) -> None:
        """Translate names into ids. An empty text means that a filter isn't used."""
        filters = {name: value for name, value in filters.items() if value != ""}
        self.query = _build_query(project, filters)
        tag = filters.get("tag")
        self._tag_id = project.id_of("tag", tag) if tag else None
        self._due_before = _normalized_date(filters.get("due_before", ""))
        self._updated_since = _normalized_date(filters.get("updated_since", ""))
        # Tasks in a closed stage are always closed, so a stage alone shows all of them
        default_status = "all" if "stage" in filters else "open"
        self._status = filters.get("status", default_status)

    def matches(self, task: dict) -> bool:
        """Apply the filters that Hack'n'Plan doesn't know."""
        return (
            self._has_wanted_status(task)
            and self._has_wanted_tag(task)
            and self._is_due_in_time(task)
            and self._was_updated_in_time(task)
        )

    def _has_wanted_status(self, task: dict) -> bool:
        """Compare whether the task is open or closed."""
        if self._status == "all":
            return True
        return is_closed_task(task) == (self._status == "closed")

    def _has_wanted_tag(self, task: dict) -> bool:
        """Look for the tag."""
        if self._tag_id is None:
            return True
        return any(tag["tagId"] == self._tag_id for tag in task.get("tags") or [])

    def _is_due_in_time(self, task: dict) -> bool:
        """Compare the due date. Tasks without one never match."""
        if not self._due_before:
            return True
        return "" < format_date(task.get("dueDate")) <= self._due_before

    def _was_updated_in_time(self, task: dict) -> bool:
        """Compare the date of the last change."""
        if not self._updated_since:
            return True
        updated = task.get("updateDate") or task.get("creationDate")
        return format_date(updated) >= self._updated_since


def last_changed_first(project: Project, query: dict) -> list[dict]:
    """Return tasks in the order of their last change.

    Hack'n'Plan accepts this order, but answers with the newest task first, even if an
    older one was changed later. So the tasks are sorted here.
    """
    tasks = project.tasks(MAX_SEARCHED_TASKS, **query, sortField="id", sortMode="desc")
    return sorted(tasks, key=_last_change, reverse=True)


def tasks_with_tag(project: Project, tag_id: int) -> list[dict]:
    """Return all tasks that have a tag. Hack'n'Plan can't search for it."""
    return [
        task
        for task in project.tasks(MAX_TASKS_WITH_TAG)
        if any(tag["tagId"] == tag_id for tag in task.get("tags") or [])
    ]


def _last_change(task: dict) -> str:
    """Return when a task was changed or created, as a text that can be compared."""
    return (task.get("updateDate") or task.get("creationDate") or "").rstrip("Z")


def _build_query(project: Project, filters: dict) -> dict:
    """Collect the filters that Hack'n'Plan understands."""
    query = {}
    if "text" in filters:
        query["searchTerms"] = filters["text"]
    if "board" in filters:
        query["boardId"] = project.board_id(filters["board"]) or 0  # 0 = backlog
    if "design_element" in filters:
        element_id = project.design_element_id(filters["design_element"])
        query["designElementId"] = element_id
    if "story" in filters:
        query["parentStoryId"] = filters["story"]
    if "assigned_to" in filters:
        query["userId"] = project.member_id(filters["assigned_to"])
    if "milestone" in filters:
        query["milestoneId"] = project.id_of("milestone", filters["milestone"])
    if "stage" in filters:
        query["stageId"] = project.id_of("stage", filters["stage"])
    if "category" in filters:
        query["categoryId"] = project.id_of("category", filters["category"])
    if "importance" in filters:
        importance_id = project.id_of("importance level", filters["importance"])
        query["importanceLevelId"] = importance_id
    return query


def _normalized_date(text: str) -> str:
    """Check a date and return it as YYYY-MM-DD, which can be compared as text."""
    return format_date(parse_date(text))
