"""Finds the entry that is meant by a name or an id."""

from __future__ import annotations

import re

from hacknplan_mcp.errors import InvalidInputError
from hacknplan_mcp.text import normalize

MAX_SUGGESTIONS = 60


def find_match(kind: str, candidates: list[tuple[int, str]], wanted: object) -> int:
    """Find the one candidate that is meant and return its id.

    Candidates are pairs of id and name. An exact name counts most, then an id, then
    whole words of a name: 'progress' finds 'In progress', but 'Sprint 1' never finds
    'Sprint 10'.
    """
    text = normalize(wanted)
    matches = [entry for entry in candidates if normalize(entry[1]) == text]
    if not matches and text.lstrip("#").isdigit():
        wanted_id = int(text.lstrip("#"))
        matches = [entry for entry in candidates if entry[0] == wanted_id]
    if not matches and text:
        words = re.compile(rf"(?<!\w){re.escape(text)}(?!\w)")
        matches = [entry for entry in candidates if words.search(normalize(entry[1]))]

    if len(matches) == 1:
        return matches[0][0]
    if matches:
        options = ", ".join(
            f"{name} (id {entry_id})" for entry_id, name in matches[:10]
        )
        raise InvalidInputError(
            f"More than one {kind} fits '{wanted}': {options}. Use the id."
        )
    options = ", ".join(name for _, name in candidates[:MAX_SUGGESTIONS]) or "none"
    raise InvalidInputError(f"There is no {kind} '{wanted}'. Available: {options}.")
