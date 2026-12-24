"""The undo log: remembers how every change can be taken back.

The file changes.jsonl has one line per step. All steps of one tool call share the same
number. Lines are only added, so a crash or a power cut can't damage the older ones:

    {"n": 12, "time": 1798020000, "project": 1, "item": "task 17",
     "text": "Changed task #17 Double jump: stage: Done",
     "steps": [{"set": "task", "id": 17, "old": {...}, "new": {...}}]}
    {"n": 12, "undone": true}

When a deleted item is created again, it gets a new id. A line of its own remembers it:

    {"n": 12, "project": 1, "item": "board 5", "new_id": 9}

"steps" has to be done to take the change back. The first key of a step names its type,
and undo.py knows what to do with it.

Steps contain old and new texts, so they are nearly all of the file. Only the change
that is taken back needs them, so the steps of all others are forgotten right away.
"""

from __future__ import annotations

import itertools
import json
import os
import time
from collections.abc import Iterator

from hacknplan_mcp.errors import UserFacingError
from hacknplan_mcp.permissions import areas_of_entry
from hacknplan_mcp.settings import BASE_FOLDER

# systemd sets the variable to /var/lib/hacknplan-mcp
DATA_FOLDER = os.environ.get("STATE_DIRECTORY", os.path.join(BASE_FOLDER, "data"))
SPARE_CHANGES = 50  # the log only gets shortened when it's this much too long


class RecordedChange:
    """One change from the log, with an entry for everything that was changed."""

    def __init__(self, change_number: int) -> None:
        """Start without entries. They are added line by line."""
        self.number = change_number
        self.timestamp = 0
        self.project_id = 0
        self.entries: list[dict] = []
        self.is_undone = False

    def add_line(self, line: dict) -> None:
        """Take over one line of the log, but not its steps (see read_entries).

        The steps show which areas of config.ini the line is about, so that is kept.
        """
        if "steps" not in line:
            self.is_undone = self.is_undone or "undone" in line
            return
        self.timestamp = line["time"]
        self.project_id = line["project"]
        self.entries.append({**line, "steps": [], "areas": areas_of_entry(line)})


class UndoLog:
    """Reads and writes the file with all changes."""

    def __init__(self, remembered_changes: int) -> None:
        """Nothing is read before it's needed."""
        self._path = os.path.join(DATA_FOLDER, "changes.jsonl")
        self._remembered_changes = remembered_changes
        self._newest_number: int | None = None

    def read_changes(self) -> list[RecordedChange]:
        """Return all changes without their steps, the oldest one first."""
        changes: dict[int, RecordedChange] = {}
        for line in self._read_lines():
            number = line["n"]
            if number not in changes:
                changes[number] = RecordedChange(number)
            changes[number].add_line(line)
        return [change for _, change in sorted(changes.items()) if change.entries]

    def read_entries(self, number: int) -> list[dict]:
        """Return the entries of one change with the steps that take it back."""
        lines = (line for line in self._read_lines() if line["n"] == number)
        return [line for line in lines if "steps" in line]

    def read_new_ids(self, project_id: int, step: dict) -> list[tuple[str, int]]:
        """Return which items got a new id since this step, for example ('board 5', 9).

        The oldest one comes first. What happened before the step doesn't count, because
        Hack'n'Plan uses some ids again: 'milestone 1' may have been another one then.
        """
        lines_since_step = itertools.dropwhile(
            lambda line: step not in line.get("steps", []), self._read_lines()
        )
        return [
            (line["item"], line["new_id"])
            for line in lines_since_step
            if "new_id" in line and line["project"] == project_id
        ]

    def prepare(self) -> None:
        """Make sure that the log can be written, before anything is changed."""
        try:
            os.makedirs(DATA_FOLDER, mode=0o700, exist_ok=True)
            if self._newest_number is None:
                numbers = sorted({line["n"] for line in self._read_lines()})
                self._newest_number = numbers[-1] if numbers else 0
                if len(numbers) > self._remembered_changes + SPARE_CHANGES:
                    self._keep_only(set(numbers[-self._remembered_changes :]))
            self._complete_last_line()
        except OSError as error:
            raise UserFacingError(
                f"The undo log can't be written ({error}), so nothing was changed."
            ) from error

    def next_number(self) -> int:
        """Return the number for a new change."""
        self._newest_number = (self._newest_number or 0) + 1
        return self._newest_number

    def add_entry(
        self, number: int, project_id: int, item: str, text: str, steps: tuple
    ) -> None:
        """Remember one step of a change and how to take it back."""
        self._write(
            {
                "n": number,
                "time": int(time.time()),
                "project": project_id,
                "item": item,
                "text": text,
                "steps": steps,
            }
        )

    def mark_undone(self, number: int) -> None:
        """Remember that a change was taken back."""
        self._write({"n": number, "undone": True})

    def remember_new_id(self, project_id: int, old_item: str, new_id: int) -> None:
        """Remember that a deleted item exists again, for example 'board 5' as 9."""
        self.prepare()
        line = {"n": self._newest_number, "project": project_id, "item": old_item}
        self._write({**line, "new_id": new_id})

    def _read_lines(self) -> Iterator[dict]:
        """Read the log line by line, without the damaged ones."""
        try:
            with open(self._path, encoding="utf-8") as log_file:
                yield from filter(None, map(_parse_line, log_file))
        except FileNotFoundError:
            pass  # nothing was changed yet

    def _write(self, line: dict) -> None:
        """Add one line to the file."""
        try:
            with open(self._path, "a", encoding="utf-8") as log_file:
                log_file.write(json.dumps(line, ensure_ascii=False) + "\n")
        except OSError as error:
            raise UserFacingError(
                f"The last step was saved in Hack'n'Plan, but not in the undo log "
                f"({error})."
            ) from error

    def _complete_last_line(self) -> None:
        """End a line that a power cut has torn off, to keep the next one intact."""
        with open(self._path, "a+b") as log_file:
            if log_file.tell() == 0:
                return
            log_file.seek(-1, os.SEEK_END)
            if log_file.read(1) != b"\n":
                log_file.write(b"\n")

    def _keep_only(self, numbers: set[int]) -> None:
        """Remove old changes. The new file replaces the old one in a single step."""
        new_path = self._path + ".new"
        with open(self._path, encoding="utf-8") as old_file, open(
            new_path, "w", encoding="utf-8"
        ) as new_file:
            for row in old_file:
                line = _parse_line(row)
                if line and line["n"] in numbers:
                    new_file.write(row)
        os.replace(new_path, self._path)


def _parse_line(row: str) -> dict | None:
    """Decode a line, or return None if a power cut has damaged it."""
    try:
        line = json.loads(row)
    except ValueError:
        return None
    if not isinstance(line, dict) or not isinstance(line.get("n"), int):
        return None
    has_all_fields = all(key in line for key in ("time", "project", "steps"))
    is_note = "undone" in line or "new_id" in line
    return line if is_note or has_all_fields else None
