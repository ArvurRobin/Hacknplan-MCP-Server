"""The tool that shows the calendar of a project."""

from __future__ import annotations

import datetime

from hacknplan_mcp.errors import InvalidInputError
from hacknplan_mcp.project import Project
from hacknplan_mcp.text import (
    day_limits,
    format_date,
    join_parts,
    labeled,
    nested,
    parse_date,
)
from hacknplan_mcp.tools.inputs import DATE
from hacknplan_mcp.tools.registry import Tool

DEFAULT_DAYS = 30
MAX_EVENTS = 300
# The calendar mixes all of them, so the AI must be allowed to see all of them
CALENDAR_AREAS = ("tasks.tasks", "planning.boards", "planning.milestones")


@Tool(
    title="Show calendar", areas=CALENDAR_AREAS, inputs={"since": DATE, "until": DATE}
)
def get_calendar(project: Project, since: str = "", until: str = "") -> str:
    """Show the events of the project's calendar between two days.

    Without dates, these are the next 30 days.
    """
    for area in CALENDAR_AREAS:
        project.settings.require_read(area)
    today = datetime.date.today()
    first_day = format_date(parse_date(since)) or today.isoformat()
    end = datetime.date.fromisoformat(first_day) + datetime.timedelta(DEFAULT_DAYS)
    last_day = format_date(parse_date(until)) or end.isoformat()
    if last_day < first_day:
        raise InvalidInputError("'until' must not be before 'since'.")

    beginning, _ = day_limits(first_day)
    _, ending = day_limits(last_day)
    options = {"from": beginning, "to": ending}
    events = project.api.get_list(f"{project.path}/events", **options)
    events.sort(key=lambda event: event.get("startDate") or "")
    lines = [f"Calendar from {first_day} to {last_day}:"]
    lines += [_describe_event(event) for event in events[:MAX_EVENTS]]
    if len(events) > MAX_EVENTS:
        lines.append(f"There are {len(events)} events. Choose a shorter time.")
    return "\n".join(lines if events else [*lines, "nothing"])


def _describe_event(event: dict) -> str:
    """Describe an event in one line."""
    start = format_date(event.get("startDate"))
    end = format_date(event.get("endDate"))
    return "- " + join_parts(
        start if end in ("", start) else f"{start} to {end}",
        event.get("name"),
        labeled("category: ", nested(event, "category", "name")),
    )
