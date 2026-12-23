"""Describes the input of a tool (JSON Schema) and checks what Claude sends."""

from __future__ import annotations

import json

from hacknplan_mcp.errors import InvalidInputError

MAX_LIST_LENGTH = 50
MAX_NUMBER = 2**31 - 1  # the largest id that Hack'n'Plan can have


# Describing inputs


def string(description: str = "", choices: tuple[str, ...] = (), max_length: int = 0):
    """Describe a text, optionally one of several choices."""
    schema = _describe("string", description)
    if choices:
        schema["enum"] = list(choices)
    if max_length:
        schema["maxLength"] = max_length
    return schema


def integer(description: str = "", maximum: int = 0) -> dict:
    """Describe a whole number."""
    schema = _describe("integer", description)
    if maximum:
        schema["maximum"] = maximum
    return schema


def number(description: str = "") -> dict:
    """Describe a number that can have decimals."""
    return _describe("number", description)


def boolean(description: str = "") -> dict:
    """Describe a yes or no."""
    return _describe("boolean", description)


def array(items: dict, description: str = "", max_items: int = 0) -> dict:
    """Describe a list."""
    schema = _describe("array", description)
    schema["items"] = items
    if max_items:
        schema["maxItems"] = max_items
    return schema


def record(properties: dict, required: tuple[str, ...] = ()) -> dict:
    """Describe an object with named fields."""
    return {
        "type": "object",
        "properties": properties,
        "required": list(required),
        "additionalProperties": False,
    }


def _describe(value_type: str, description: str) -> dict:
    """Return the part that all descriptions have in common."""
    schema = {"type": value_type}
    if description:
        schema["description"] = description
    return schema


# Checking inputs


def check_input(schema: dict, value: object, location: str = ""):
    """Check a value against its description and return it in the right type.

    Harmless differences are corrected: "42" or "#42" instead of 42, a single value
    instead of a list, or a list that was packed into a text.
    """
    check = _CHECKS[schema["type"]]
    return check(schema, value, location)


def _check_object(schema: dict, value: object, location: str) -> dict:
    """Check every field of an object."""
    value = _unpack_json(value)
    subject = location or "The input"
    if not isinstance(value, dict):
        raise InvalidInputError(f"{subject} must be an object with named fields.")

    properties = schema["properties"]
    checked = {}
    for name, part in value.items():
        if name not in properties:
            raise InvalidInputError(
                f"{subject} has an unknown field '{name}'. "
                f"Known fields: {', '.join(properties)}."
            )
        if part is not None:  # null means 'not given', an empty text empties a field
            part_location = f"{location}.{name}" if location else name
            checked[name] = check_input(properties[name], part, part_location)

    for name in schema["required"]:
        if checked.get(name) in (None, "", []):
            raise InvalidInputError(f"{subject} needs '{name}'.")
    return checked


def _check_array(schema: dict, value: object, location: str) -> list:
    """Check every entry of a list."""
    value = _unpack_json(value)
    entries = value if isinstance(value, list) else [value]
    max_items = schema.get("maxItems", MAX_LIST_LENGTH)
    if len(entries) > max_items:
        raise InvalidInputError(
            f"{location} can have at most {max_items} entries per call. Split it up."
        )
    return [
        check_input(schema["items"], entry, f"{location}[{position}]")
        for position, entry in enumerate(entries)
    ]


def _check_string(schema: dict, value: object, location: str) -> str:
    """Check a text. Numbers are fine too, because names can look like numbers."""
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise InvalidInputError(f"{location} must be a text.")
    text = str(value)
    choices = schema.get("enum")
    if choices:
        text = text.lower()
        if text not in choices:
            raise InvalidInputError(f"{location} must be one of {', '.join(choices)}.")
    max_length = schema.get("maxLength")
    if max_length and len(text) > max_length:
        raise InvalidInputError(
            f"{location} can have at most {max_length} characters, not {len(text)}."
        )
    return text


def _check_number(schema: dict, value: object, location: str) -> int | float:
    """Check a number. Ids and amounts can't be negative."""
    must_be_whole = schema["type"] == "integer"
    maximum = schema.get("maximum", MAX_NUMBER)
    checked = _parse_number(value)
    if (
        checked is None
        or not 0 <= checked <= maximum
        or (must_be_whole and not checked.is_integer())
    ):
        kind = "whole number" if must_be_whole else "number"
        raise InvalidInputError(f"{location} must be a {kind} from 0 to {maximum}.")
    return int(checked) if checked.is_integer() else checked


def _parse_number(value: object) -> float | None:
    """Read numbers like 42, "#42" or "2,5". Return None for everything else."""
    try:
        return float(str(value).lstrip("#").replace(",", "."))
    except ValueError:
        return None


def _check_boolean(_schema: dict, value: object, location: str) -> bool:
    """Check a yes or no."""
    text = str(value).lower()
    if text not in ("true", "false"):
        raise InvalidInputError(f"{location} must be true or false.")
    return text == "true"


def _unpack_json(value: object):
    """Decode a list or an object that arrived as text."""
    if isinstance(value, str) and value.lstrip()[:1] in ("[", "{"):
        try:
            return json.loads(value)
        except (ValueError, RecursionError):
            pass  # it's an ordinary text that starts with a bracket
    return value


_CHECKS = {
    "object": _check_object,
    "array": _check_array,
    "string": _check_string,
    "integer": _check_number,
    "number": _check_number,
    "boolean": _check_boolean,
}
