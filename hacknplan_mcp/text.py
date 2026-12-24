"""Small helpers that turn values from Hack'n'Plan into text, and text into values."""

from __future__ import annotations

import datetime

from hacknplan_mcp.errors import InvalidInputError
from hacknplan_mcp.type_hints import Any

MAX_TEXT_LENGTH = 50_000  # characters in one answer


def normalize(text: object) -> str:
    """Prepare a name for comparing: upper case and extra spaces don't matter."""
    return " ".join(str(text).casefold().split())


def join_parts(*parts: object, separator: str = " | ") -> str:
    """Join all parts that aren't empty: 'Rifle | Weapon | due 2027-01-31'."""
    return separator.join(str(part) for part in parts if part)


def labeled(label: str, value: object) -> str:
    """Put a label in front of a value, or return an empty text without a value."""
    return f"{label}{value}" if value else ""


def summarize_changes(name: str, notes: list[str]) -> str:
    """Say in one line what has changed: 'Sprint 1 (id 3): name: Sprint 2, closed'."""
    return f"{name}: {', '.join(notes) or 'nothing to change'}"


def nested(item: dict, key: str, field: str) -> Any:
    """Return item[key][field], or None if a part of it is missing.

    Hack'n'Plan nests what belongs to an item: {"stage": {"stageId": 1, "name": ...}}.
    """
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


def day_limits(date: str) -> tuple[str, str]:
    """Return when a day like '2027-01-31' begins and ends in the user's time zone."""
    beginning = datetime.datetime.fromisoformat(date).astimezone()
    end = (beginning + datetime.timedelta(days=1)).replace(tzinfo=None).astimezone()
    end -= datetime.timedelta(seconds=1)
    utc = datetime.timezone.utc
    return (
        f"{beginning.astimezone(utc):%Y-%m-%dT%H:%M:%SZ}",
        f"{end.astimezone(utc):%Y-%m-%dT%H:%M:%SZ}",
    )


def text_page(title: str, text: str, start: int) -> str:
    """Return as much of a text as fits into one answer."""
    end = start + MAX_TEXT_LENGTH
    if len(text) <= MAX_TEXT_LENGTH:
        return f"{title}:\n{text}"
    page = f"{title}, characters {start} to {min(end, len(text))} of {len(text)}:\n"
    page += text[start:end]
    if end < len(text):
        page += f"\n[Continue with start={end}]"
    return page


def format_date(timestamp: str | None) -> str:
    """Convert a UTC timestamp from Hack'n'Plan into a date in the user's time zone."""
    if not timestamp:
        return ""
    moment = datetime.datetime.fromisoformat(timestamp[:19])
    local_time = moment.replace(tzinfo=datetime.timezone.utc).astimezone()
    return local_time.date().isoformat()


def format_period(item: dict) -> str:
    """Describe the start and due date of an item, or return an empty text."""
    start = format_date(item.get("startDate"))
    due = format_date(item.get("dueDate"))
    if not (start or due):
        return ""
    return f"{start or '...'} to {due or '...'}"
