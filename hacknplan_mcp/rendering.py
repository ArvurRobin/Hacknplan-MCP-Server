"""Describes tasks and their parts in a few words, to keep the answers short."""

from __future__ import annotations

from hacknplan_mcp.project import Project
from hacknplan_mcp.text import format_amount, format_date, join_parts, nested

CLOSED_STATUSES = ("closed", "completed")


def is_closed_stage(stage: dict | None) -> bool:
    """Return whether tasks in this stage are done."""
    return str((stage or {}).get("status")).lower() in CLOSED_STATUSES


def is_closed_task(task: dict) -> bool:
    """Return whether a task is done."""
    return is_closed_stage(task.get("stage"))


def describe_task(project: Project, task: dict) -> str:
    """Describe a task in one line."""
    estimated = task.get("estimatedCost")
    logged = task.get("loggedCost")
    design_element = nested(task, "designElement", "name")
    story_mark = " (story)" if task.get("isStory") else ""
    story_id = task.get("parentStoryId")
    due_date = format_date(task.get("dueDate"))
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
        design_element and f"design: {design_element}",
        story_id and f"story #{story_id}",
        (estimated or logged)
        and f"{format_amount(logged)}/{format_amount(estimated)} {project.unit}",
        due_date and f"due {due_date}",
        tags and f"tags: {tags}",
        members,
        task.get("isBlocked") and "BLOCKED",
    )


def section(title: str, lines: list[str]) -> list[str]:
    """Return a part of an answer with its title, or nothing if there are no lines."""
    return [f"{title}:", *lines] if lines else []


def author_of(entry: dict) -> dict:
    """Return the user who wrote something.

    In some answers of the API this is the user, in others the membership of the user.
    """
    author = entry.get("user") or {}
    return author.get("user") or author


def author_and_date(entry: dict) -> str:
    """Say who wrote something and when: 'anna, 2026-12-24'."""
    author = author_of(entry).get("username")
    return join_parts(author, format_date(entry.get("creationDate")), separator=", ")
