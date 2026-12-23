"""Names, descriptions and dates of boards, milestones and design elements."""

from __future__ import annotations

from hacknplan_mcp.errors import InvalidInputError
from hacknplan_mcp.schema import string
from hacknplan_mcp.text import parse_date

DETAIL_INPUTS = {
    "name": string("New name"),
    "description": string("Markdown"),
    "start_date": string("YYYY-MM-DD"),
    "due_date": string("YYYY-MM-DD"),
}


def translate_details(kind: str, details: dict) -> dict:
    """Translate these inputs into what Hack'n'Plan expects.

    Only what Claude has sent is included. An empty text empties a field.
    """
    fields = {}
    if "name" in details:
        if not details["name"].strip():
            raise InvalidInputError(f"A {kind} needs a name.")
        fields["name"] = details["name"]
    if "description" in details:
        # Hack'n'Plan calls the text of a milestone 'general info'
        field = "generalInfo" if kind == "milestone" else "description"
        fields[field] = details["description"]
    if "start_date" in details:
        fields["startDate"] = parse_date(details["start_date"])
    if "due_date" in details:
        fields["dueDate"] = parse_date(details["due_date"])
    return fields
