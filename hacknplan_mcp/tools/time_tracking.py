"""Tools for logging time and for showing who worked on what."""

from __future__ import annotations

from collections import Counter

from hacknplan_mcp.changes import ChangeSet
from hacknplan_mcp.errors import InvalidInputError, NotFoundError
from hacknplan_mcp.items import item_label, item_path, read_item
from hacknplan_mcp.project import Project
from hacknplan_mcp.rendering import author_and_date, author_of, signed
from hacknplan_mcp.schema import array, integer, number, record, string
from hacknplan_mcp.text import (
    format_amount,
    format_date,
    join_parts,
    nested,
    parse_date,
)
from hacknplan_mcp.tools.comments import read_comments
from hacknplan_mcp.tools.inputs import DATE
from hacknplan_mcp.tools.registry import Tool
from hacknplan_mcp.tools.task_filter import (
    NEWEST_FIRST,
    PLACE_INPUTS,
    TaskFilter,
    last_change,
)
from hacknplan_mcp.undo import restore_value, undoes

MAX_TASKS_WITH_TIME = 200  # each of them takes a request
SHOWN_ENTRIES = 100
MAX_COMMENT_LENGTH = 5000

TIME_ENTRY_INPUT = record(
    {
        "task": integer("Task number"),
        "value": number("In the project's unit (hours or points)"),
        "comment": string("What was done", max_length=MAX_COMMENT_LENGTH),
        "entry": integer("Id of an existing entry, to correct its value"),
    },
    required=("task", "value"),
)


@Tool(
    title="Log time",
    access="write",
    areas=("tasks.logged_time",),
    inputs={"entries": array(TIME_ENTRY_INPUT, max_items=25)},
    required=("entries",),
)
def log_time(project: Project, entries: list[dict]) -> str:
    """Log time on tasks, or correct the value of existing entries.

    Hack'n'Plan books new entries on the owner of the API key and dates them today.
    Another member or date isn't possible, but the comment can mention it.
    """
    # Everything is checked first, so that a typo doesn't leave half of the work done
    for entry in entries:
        _check_entry(entry)
    task_ids = dict.fromkeys(entry["task"] for entry in entries)
    tasks = {task_id: read_item(project, "task", task_id) for task_id in task_ids}
    old_values = [_read_old_value(project, entry) for entry in entries]

    logged = {task_id: task.get("loggedCost") or 0 for task_id, task in tasks.items()}
    lines = []
    with ChangeSet(project) as change:
        for entry, old_value in zip(entries, old_values):
            task = tasks[entry["task"]]
            if "entry" in entry:
                text = _correct_entry(change, task, entry, old_value)
            else:
                text = _add_entry(change, task, entry)
            logged[entry["task"]] += entry["value"] - old_value
            lines.append(
                f"{text}. Logged so far: {format_amount(logged[entry['task']])} of "
                f"{project.effort(task.get('estimatedCost'))}"
            )
    return change.report(*lines)


@Tool(
    title="Show logged time",
    areas=("tasks.logged_time",),
    inputs={
        **PLACE_INPUTS,
        "member": string("Name or 'me'"),
        "since": DATE,
        "until": DATE,
    },
)
def get_time_entries(
    project: Project,
    member: str | None = None,
    since: str = "",
    until: str = "",
    **places: str | int,
) -> str:
    """Show who logged how much time on which task, with a total for every member.

    Covers the whole project unless you name a board, milestone, design element or
    story. The entries are read task by task, so many tasks take a while.
    """
    member_id = project.member_id(member) if member else None
    first_day = format_date(parse_date(since))
    last_day = format_date(parse_date(until)) or "9999"

    tasks = _tasks_with_time(project, places)
    found = [
        (task, entry)
        for task in tasks[:MAX_TASKS_WITH_TIME]
        for entry in read_time_entries(project, task["workItemId"])
        if first_day <= format_date(entry["creationDate"]) <= last_day
        and member_id in (None, author_of(entry)["id"])
    ]
    if not found:
        return "No logged time found."
    found.sort(key=lambda pair: pair[1]["creationDate"], reverse=True)

    lines = _describe_totals(project, [entry for _, entry in found])
    lines.append("Entries, the latest first:")
    for task, entry in found[:SHOWN_ENTRIES]:
        lines.append(f"{_describe_entry(project, entry)} | {item_label('task', task)}")
    if len(found) > SHOWN_ENTRIES:
        lines.append(f"(the latest {SHOWN_ENTRIES} of {len(found)})")
    if len(tasks) > MAX_TASKS_WITH_TIME:
        lines.append(
            f"Only {MAX_TASKS_WITH_TIME} of {len(tasks)} tasks with logged time were "
            "read, so the totals are too low. Name a board or a milestone."
        )
    return "\n".join(lines)


def delete_time_entry(project: Project, task_id: int, entry_id: int) -> str:
    """Delete logged time. Taking that back logs the same time again."""
    task = read_item(project, "task", task_id)
    entries = {e["workLogId"]: e for e in read_time_entries(project, task_id)}
    if entry_id not in entries:
        raise InvalidInputError(f"Task #{task_id} has no time entry {entry_id}.")
    entry = entries[entry_id]
    path = item_path(project, "task", task_id, "worklogs")
    text = (
        f"Deleted time entry {entry_id} ({project.effort(entry['value'])}) from "
        f"{item_label('task', task)}"
    )
    # Hack'n'Plan shows the comment of an entry on the task, but doesn't delete it
    comment_ids = [
        comment["commentId"]
        for comment in read_comments(project, "task", task_id)
        if nested(comment, "workLog", "workLogId") == entry_id
    ]
    undo_step = {"call": "POST", "path": path, "body": repeat_time_entry(entry)}
    with ChangeSet(project) as change:
        project.api.delete(f"{path}/{entry_id}")
        change.record(f"task {task_id}", text, undo_step)
        for comment_id in comment_ids:
            comment_path = item_path(project, "task", task_id, "comments", comment_id)
            project.api.delete(comment_path)
    return change.report(text)


def repeat_time_entry(entry: dict) -> dict:
    """Return what is needed to log the same time again.

    New entries always belong to the owner of the API key and get today's date. So the
    comment mentions who worked and when.
    """
    comment = signed(entry, entry.get("comment") or "")
    return {"value": entry["value"], "comment": comment[:MAX_COMMENT_LENGTH]}


def read_time_entries(project: Project, task_id: int) -> list[dict]:
    """Return the logged time of a task, the oldest entry first."""
    entries = project.api.get_list(item_path(project, "task", task_id, "worklogs"))
    return sorted(entries, key=lambda entry: entry["creationDate"])


def describe_time_entries(project: Project, task_id: int) -> list[str]:
    """List the logged time of a task."""
    entries = read_time_entries(project, task_id)
    return [_describe_entry(project, entry) for entry in entries]


def _describe_totals(project: Project, entries: list[dict]) -> list[str]:
    """List how much everybody has logged, the busiest member first."""
    totals: Counter[str] = Counter()
    for entry in entries:
        totals[author_of(entry)["username"]] += entry["value"]
    lines = [f"Total: {project.effort(sum(totals.values()))}"]
    for name, total in totals.most_common():
        lines.append(f"- {name}: {project.effort(total)}")
    return lines


def _check_entry(entry: dict) -> None:
    """Refuse what Hack'n'Plan can't do."""
    if entry["value"] == 0:
        raise InvalidInputError("The value of an entry must be more than 0.")
    if "entry" in entry and "comment" in entry:
        raise InvalidInputError("Only the value of an entry can be corrected.")


def _read_old_value(project: Project, entry: dict) -> float:
    """Return the value that an entry has now. It's 0 for a new entry."""
    if "entry" not in entry:
        return 0
    path = item_path(project, "task", entry["task"], "worklogs", entry["entry"])
    return _read_value(project, path)


def _describe_entry(project: Project, entry: dict) -> str:
    """Describe an entry in one line."""
    return "- " + join_parts(
        author_and_date(entry),
        project.effort(entry["value"]),
        entry.get("comment"),
        f"id {entry['workLogId']}",
    )


def _tasks_with_time(project: Project, places: dict) -> list[dict]:
    """Find all tasks with logged time. The ones that changed last come first."""
    tasks = TaskFilter(project, {**places, "status": "all"}).find(**NEWEST_FIRST)
    tasks_with_time = [task for task in tasks if task.get("loggedCost")]
    return sorted(tasks_with_time, key=last_change, reverse=True)


def _add_entry(change: ChangeSet, task: dict, entry: dict) -> str:
    """Log time on a task."""
    project = change.project
    path = item_path(project, "task", entry["task"], "worklogs")
    body = {"value": entry["value"]}
    if entry.get("comment"):
        body["comment"] = entry["comment"]
    entry_id = project.api.post(path, body)["workLogId"]

    text = (
        f"Logged {project.effort(entry['value'])} on {item_label('task', task)} "
        f"(entry {entry_id})"
    )
    undo_step = {"call": "DELETE", "path": f"{path}/{entry_id}"}
    change.record(f"task {entry['task']}", text, undo_step)
    return text


def _correct_entry(change: ChangeSet, task: dict, entry: dict, old_value: float) -> str:
    """Change the value of an existing entry."""
    project = change.project
    path = item_path(project, "task", entry["task"], "worklogs", entry["entry"])
    text = (
        f"Changed entry {entry['entry']} on {item_label('task', task)} from "
        f"{format_amount(old_value)} to {project.effort(entry['value'])}"
    )
    project.api.put(path, entry["value"])
    undo_step = {"time_entry": path, "old": old_value, "new": entry["value"]}
    change.record(f"task {entry['task']}", text, undo_step)
    return text


def _read_value(project: Project, entry_path: str) -> float:
    """Return the current value of an entry."""
    try:
        return project.api.get(entry_path)["value"]
    except NotFoundError:
        _, task_id, _, entry_id = entry_path.rsplit("/", 3)
        raise NotFoundError(f"Task #{task_id} has no time entry {entry_id}.") from None


@undoes("time_entry")
def _restore_value(project: Project, step: dict, text: str) -> str:
    """Put the old value of an entry back."""
    path = step["time_entry"]
    return restore_value(
        _read_value(project, path),
        step,
        lambda old_value: project.api.put(path, old_value),
        text,
    )
