"""Groups everything that one tool call changes, and records how to take it back."""

from __future__ import annotations

from hacknplan_mcp.errors import UserFacingError
from hacknplan_mcp.items import (
    ITEM_KINDS,
    create_item,
    describe_field,
    find_differences,
    id_of_item,
    item_label,
    item_path,
    write_fields,
)
from hacknplan_mcp.project import Project
from hacknplan_mcp.stories import keep_own_place


class ChangeSet:
    """One change with its number in the undo log.

    Every step is recorded right after Hack'n'Plan has accepted it. If a later step
    fails, the error message says what was already done:

        with ChangeSet(project) as change:
            change.update("board", board, {"name": "Sprint 2"})
        return change.report("Renamed the board")
    """

    def __init__(self, project: Project) -> None:
        """Prepare a change. It gets its number with the first recorded step."""
        self.project = project
        self._undo_log = project.undo_log
        self._number: int | None = None
        self._finished_steps: list[str] = []
        self._can_be_undone = False

    def __enter__(self) -> ChangeSet:
        """Check that the undo log works. Otherwise nothing gets changed."""
        self._undo_log.prepare()
        return self

    def __exit__(
        self, _error_type: object, error: BaseException | None, _traceback: object
    ) -> None:
        """Add to an error message what was done before the error."""
        if self._finished_steps and isinstance(error, UserFacingError):
            steps = self.report(*self._finished_steps)
            raise UserFacingError(
                f"It stopped halfway: {error}\n\nAlready done:\n{steps}"
            ) from error

    def report(self, *lines: str) -> str:
        """Return the answer for Claude, with the number that undo_change needs."""
        text = "\n".join(lines)
        if self._number is None:
            return text
        hint = "undo_change can take it back"
        if not self._can_be_undone:
            hint = "It can't be taken back here"
        return f"{text}\nSaved as change {self._number}. {hint}."

    def record(self, item: str, text: str, *undo_steps: dict) -> None:
        """Write a finished step to the undo log.

        Args:
            item: What was changed, for example 'task 17'.
            text: The same in words, for people.
            undo_steps: How to take it back, see undo.py. Without any, it can't be
                taken back.
        """
        if self._number is None:
            self._number = self._undo_log.next_number()
        self._finished_steps.append(text)
        self._can_be_undone = self._can_be_undone or bool(undo_steps)
        self._undo_log.add_entry(self._number, self.project.id, item, text, undo_steps)

    def record_note(self, kind: str, item: dict, note: str, undo_step: dict) -> None:
        """Record a step in the form 'task #17 Double jump: subtasks reordered'."""
        text = f"{item_label(kind, item)}: {note}"
        self.record(f"{kind} {id_of_item(kind, item)}", text, undo_step)

    def create(self, kind: str, fields: dict) -> dict:
        """Create an item and return it."""
        item = create_item(self.project, kind, fields)
        item_id = id_of_item(kind, item)
        self.record(
            f"{kind} {item_id}",
            f"Created {item_label(kind, item)}",
            {
                "call": "DELETE",
                "path": item_path(self.project, kind, item_id),
                "body": ITEM_KINDS[kind].deletion_body,
                "deletes": True,
            },
        )
        return keep_own_place(self.project, kind, item, fields)

    def update(
        self, kind: str, item: dict, wanted: dict, *more_undo_steps: dict
    ) -> list[str]:
        """Change fields of an item and return in words what is different now.

        'item' is the item as it is now, and 'wanted' has the new values by field.
        Fields that already have the right value are left out. 'more_undo_steps' are for
        what changes together with the item.
        """
        old, new = find_differences(self.project, kind, item, wanted)
        if not new:
            return []
        notes = [
            describe_field(self.project, kind, field, value)
            for field, value in new.items()
        ]
        item_id = id_of_item(kind, item)
        write_fields(self.project, kind, item_id, new)
        self.record(
            f"{kind} {item_id}",
            f"Changed {item_label(kind, item)}: {', '.join(notes)}",
            {"set": kind, "id": item_id, "old": old, "new": new},
            *more_undo_steps,
        )
        return notes
