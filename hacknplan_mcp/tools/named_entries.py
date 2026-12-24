"""Creates and changes entries of short lists: tags, stages, categories and so on.

Several tools use this, because all of these lists work the same way.
"""

from __future__ import annotations

import re

from hacknplan_mcp.changes import ChangeSet
from hacknplan_mcp.errors import InvalidInputError
from hacknplan_mcp.items import id_of_item
from hacknplan_mcp.project import Project
from hacknplan_mcp.text import summarize_changes
from hacknplan_mcp.tools.inputs import check_name_is_free

DEFAULT_COLOR = "#b3bac5"  # a neutral gray


class EntryPlan:
    """What should happen to one entry. 'item' is the existing one, if there is one."""

    def __init__(self, project: Project, kind: str, wanted: str, fields: dict) -> None:
        """Find the entry by its name or id, and check its new name and color."""
        self.kind = kind
        self.item: dict | None = None
        if wanted.strip():
            entry_id = project.id_of(kind, wanted)
            entries = project.entries(kind)
            self.item = next(e for e in entries if id_of_item(kind, e) == entry_id)
        self.fields = dict(fields)
        if "name" in fields or self.item is None:
            self.fields["name"] = fields.get("name", "").strip()
            if not self.fields["name"]:
                raise InvalidInputError(
                    f"A {kind} needs a 'name'. To change an existing one, name it as "
                    f"'{kind if kind == 'tag' else 'entry'}'."
                )
        if "color" in fields:
            self.fields["color"] = _checked_color(fields["color"])

    def carry_out(self, change: ChangeSet, defaults: dict) -> tuple[dict, str]:
        """Create or change the entry. Return it and say what has happened.

        'defaults' are the fields that a new entry gets if nothing else is wanted.
        """
        if self.item is None:
            item = change.create(self.kind, {**defaults, **self.fields})
            return item, f"Created {item['name']} (id {id_of_item(self.kind, item)})"
        notes = change.update(self.kind, self.item, self.fields)
        title = f"{self.item['name']} (id {id_of_item(self.kind, self.item)})"
        return self.item, summarize_changes(title, notes)


def check_names_are_unique(project: Project, kind: str, plans: list[EntryPlan]) -> None:
    """Two entries with the same name couldn't be told apart any more."""
    changed_ids = [id_of_item(kind, plan.item) for plan in plans if plan.item]
    if len(set(changed_ids)) < len(changed_ids):
        raise InvalidInputError(
            f"A {kind} is listed twice. Put its changes in one entry."
        )
    # The names as they are when an entry gets its turn. Earlier ones may be renamed
    names = [entry["name"] for entry in project.entries(kind)]
    for plan in plans:
        if "name" not in plan.fields:
            continue
        if plan.item is not None:
            names.remove(plan.item["name"])
        check_name_is_free(kind, plan.fields["name"], names)
        names.append(plan.fields["name"])


def _checked_color(text: str) -> str:
    """Return a color the way Hack'n'Plan writes it."""
    color = text.strip().lower().lstrip("#")
    if not re.fullmatch(r"[0-9a-f]{6}", color):
        raise InvalidInputError(f"'{text}' is not a color. Example: #e5484d")
    return f"#{color}"
