"""Describes tasks and their parts in a few words, to keep the answers short."""

from __future__ import annotations

import re
from collections.abc import Sequence

from hacknplan_mcp.project import Project
from hacknplan_mcp.text import format_amount, format_date, join_parts, labeled, nested

CLOSED_STATUSES = ("closed", "completed")


def is_closed_stage(stage: dict | None) -> bool:
    """Return whether tasks in this stage are done."""
    return str((stage or {}).get("status")).lower() in CLOSED_STATUSES


def is_closed_task(task: dict) -> bool:
    """Return whether a task is done."""
    return is_closed_stage(task.get("stage"))


def describe_task(project: Project, task: dict) -> str:
    """Describe a task in one line.

    For example: '#17 Double jump | Planned | Programming | board: Sprint 1 | 2/5 h'.
    """
    estimated = task.get("estimatedCost")
    logged = task.get("loggedCost")
    effort = ""
    if estimated or logged:
        effort = f"{format_amount(logged)}/{project.effort(estimated)}"
    story_mark = " (story)" if task.get("isStory") else ""
    tags = ", ".join(tag["name"] for tag in task.get("tags") or [])
    members = " ".join(
        f"@{member['user']['username']}" for member in task.get("assignedUsers") or []
    )
    return join_parts(
        f"#{task['workItemId']} {task['title']}{story_mark}",
        nested(task, "stage", "name"),
        nested(task, "category", "name"),
        nested(task, "importanceLevel", "name"),
        f"board: {nested(task, 'board', 'name') or 'backlog'}",
        labeled("design: ", nested(task, "designElement", "name")),
        labeled("story #", task.get("parentStoryId")),
        effort,
        labeled("due ", format_date(task.get("dueDate"))),
        labeled("tags: ", tags),
        members,
        "BLOCKED" if task.get("isBlocked") else "",
    )


def section(title: str, lines: Sequence[str | None]) -> list[str]:
    """Return a part of an answer with its title, or nothing if there are no lines."""
    written_lines = [line for line in lines if line]
    return [f"{title}:", *written_lines] if written_lines else []


def author_of(entry: dict) -> dict:
    """Return the user who wrote something.

    In some answers of the API this is the user, in others the membership of the user.
    """
    author = entry.get("user") or {}
    return author.get("user") or author


def signed(entry: dict, text: str) -> str:
    """Put author and date in front of a text that has to be written again.

    Hack'n'Plan files it under another name and date. A text that was already written
    again before keeps its first author.
    """
    if re.match(r"\([^()]+, \d{4}-\d\d-\d\d\)( |$)", text):
        return text
    return f"({author_and_date(entry)}) {text}".rstrip()


def author_and_date(entry: dict) -> str:
    """Say who wrote something and when: 'anna, 2026-12-24'."""
    author = author_of(entry).get("username")
    return join_parts(author, format_date(entry.get("creationDate")), separator=", ")
