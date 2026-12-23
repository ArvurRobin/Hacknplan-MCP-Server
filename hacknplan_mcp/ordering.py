"""Brings subtasks and cards into a new order.

Every entry has an index, but the API reference doesn't say how Hack'n'Plan counts, or
what happens to the other entries when one of them is moved. So the first attempt
assumes that the others make room, which takes the fewest requests. If the result turns
out to be wrong, every entry gets an index of its own.

That is enough for cards, but not for subtasks that were never moved before. They end up
in some other order. Starting again from there works, usually in the second round.
"""

from __future__ import annotations

from collections import namedtuple

from hacknplan_mcp.errors import ApiError

Position = namedtuple("Position", "entry_id index")

MAX_ROUNDS = 6  # tests with the real Hack'n'Plan took up to four


class SortableList:
    """A list in Hack'n'Plan whose entries can be moved."""

    def read_positions(self) -> list[Position]:
        """Return all entries from first to last."""
        raise NotImplementedError

    def move(self, entry_id: int, index: int) -> None:
        """Give an entry a new index."""
        raise NotImplementedError

    def reorder(self, new_order: list[int]) -> None:
        """Move entries until they are in the new order."""
        positions = self.read_positions()
        for _ in range(MAX_ROUNDS):
            if _is_in_order(positions, new_order):
                return
            self._move_one_by_one(positions, new_order)
            if _is_in_order(self.read_positions(), new_order):
                return
            self._number_all(positions, new_order)
            positions = self.read_positions()
        if not _is_in_order(positions, new_order):
            raise ApiError(
                "Hack'n'Plan didn't accept the new order. The entries may be in a "
                "different order than before, so check them."
            )

    def restore_order(self, step: dict, text: str) -> str:
        """Take a new order back, unless somebody has changed it since."""
        positions = self.read_positions()
        if not _is_in_order(positions, step["new"]):
            return f"Left alone because it was changed since: {text}"
        existing_ids = [position.entry_id for position in positions]
        old_order = [entry_id for entry_id in step["old"] if entry_id in existing_ids]
        self.reorder(complete_order(old_order, existing_ids))
        return f"Taken back: {text}"

    def _move_one_by_one(self, positions: list[Position], new_order: list[int]) -> None:
        """Go from first to last and only move what isn't in the right place yet."""
        ids = [position.entry_id for position in positions]
        indexes = [position.index for position in positions]
        for place, entry_id in enumerate(new_order):
            if ids[place] == entry_id:
                continue
            old_place = ids.index(entry_id)
            self.move(entry_id, indexes[place])
            # It takes the place of another entry. That one and the next ones move down:
            # when D moves to the top of A B C D, then A, B and C get the next index
            ids.insert(place, ids.pop(old_place))
            moved_down = [index + 1 for index in indexes[place:old_place]]
            indexes[place + 1 : old_place + 1] = moved_down

    def _number_all(self, positions: list[Position], new_order: list[int]) -> None:
        """Give every entry an index of its own.

        From last to first, so that no move can disturb the entries that are done.
        """
        indexes = sorted({position.index for position in positions})
        if len(indexes) < len(new_order):  # some entries share the same index
            indexes = list(range(indexes[0], indexes[0] + len(new_order)))
        for entry_id, index in zip(reversed(new_order), reversed(indexes)):
            self.move(entry_id, index)


def complete_order(wanted: list[int], current: list[int]) -> list[int]:
    """Let everything that isn't mentioned follow in its old order."""
    mentioned = set(wanted)
    return [*wanted, *(entry_id for entry_id in current if entry_id not in mentioned)]


def _is_in_order(positions: list[Position], order: list[int]) -> bool:
    """Compare the order of all entries that both lists have in common."""
    known_ids = set(order)
    found = [entry.entry_id for entry in positions if entry.entry_id in known_ids]
    existing_ids = set(found)
    return found == [entry_id for entry_id in order if entry_id in existing_ids]
