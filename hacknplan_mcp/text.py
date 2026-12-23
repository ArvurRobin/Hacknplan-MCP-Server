"""Small helpers that turn values from Hack'n'Plan into text, and text into values."""

from __future__ import annotations

import calendar
import datetime
import re
import time

from hacknplan_mcp.errors import InvalidInputError


def normalize(text: object) -> str:
    """Prepare a name for comparing: upper case and extra spaces don't matter."""
    return " ".join(str(text).casefold().split())


def join_parts(*parts: object, separator: str = " | ") -> str:
    """Join all parts that aren't empty."""
    return separator.join(str(part) for part in parts if part)


def nested(item: dict, key: str, field: str):
    """Return item[key][field], or None if a part of it is missing."""
    return (item.get(key) or {}).get(field)


def format_amount(value: float | None) -> str:
    """Write an estimate or logged time without needless zeros."""
    return f"{value or 0:.2f}".rstrip("0").rstrip(".")


def format_size(size: int) -> str:
    """Write a file size the way people do."""
    if size < 1024:
        return f"{size} bytes"
    if size < 1024 * 1024:
        return f"{size / 1024:.0f} KB"
    return f"{size / 1024 / 1024:.1f} MB"


def parse_date(text: str) -> str | None:
    """Convert '2027-01-31' for Hack'n'Plan. An empty text means 'no date'.

    Hack'n'Plan stores a moment in UTC. Noon is the same day in nearly every time zone.
    """
    if not text.strip():
        return None
    try:
        date = datetime.date.fromisoformat(text.strip()[:10])
    except ValueError:
        raise InvalidInputError(f"'{text}' is not a date. Use YYYY-MM-DD.") from None
    return f"{date.isoformat()}T12:00:00Z"


def format_date(timestamp: str | None) -> str:
    """Convert a UTC timestamp from Hack'n'Plan into a date in the user's time zone."""
    if not timestamp:
        return ""
    numbers = [int(number) for number in re.findall(r"\d+", timestamp)[:6]]
    numbers += [0] * (6 - len(numbers))
    local_time = time.localtime(calendar.timegm(tuple(numbers)))
    return time.strftime("%Y-%m-%d", local_time)


def format_period(item: dict) -> str:
    """Describe the start and due date of an item, or return an empty text."""
    start = format_date(item.get("startDate"))
    due = format_date(item.get("dueDate"))
    return f"{start or '...'} to {due or '...'}" if start or due else ""
