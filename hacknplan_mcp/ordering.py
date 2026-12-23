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
from collections.abc import Callable

from hacknplan_mcp.errors import ApiError

Position = namedtuple("Position", "entry_id index")

MAX_ROUNDS = 6  # tests with the real Hack'n'Plan took up to four


def complete_order(wanted: list[int], current: list[int]) -> list[int]:
    """Let everything that isn't mentioned follow in its old order."""
    mentioned = set(wanted)
    return [*wanted, *(entry_id for entry_id in current if entry_id not in mentioned)]


def apply_order(
    read_positions: Callable[[], list[Position]],
    move: Callable[[int, int], object],
    new_order: list[int],
) -> None:
    """Move entries until they are in the new order.

    'read_positions' returns all entries from first to last. 'move' gets the id of an
    entry and its new index.
    """
    positions = read_positions()
    for _ in range(MAX_ROUNDS):
        if is_in_order(positions, new_order):
            return
        _move_one_by_one(positions, move, new_order)
        if is_in_order(read_positions(), new_order):
            return
        _number_all(positions, move, new_order)
        positions = read_positions()
    if not is_in_order(positions, new_order):
        raise ApiError(
            "Hack'n'Plan didn't accept the new order. The entries may be in a "
            "different order than before, so check them."
        )


def is_in_order(positions: list[Position], order: list[int]) -> bool:
    """Compare the order of all entries that both lists have in common."""
    known_ids = set(order)
    found = [entry.entry_id for entry in positions if entry.entry_id in known_ids]
    existing_ids = set(found)
    return found == [entry_id for entry_id in order if entry_id in existing_ids]


def _move_one_by_one(
    positions: list[Position],
    move: Callable[[int, int], object],
    new_order: list[int],
) -> None:
    """Go from first to last and only move what isn't in the right place yet."""
    ids = [position.entry_id for position in positions]
    indexes = [position.index for position in positions]
    for place, entry_id in enumerate(new_order):
        if ids[place] == entry_id:
            continue
        old_place = ids.index(entry_id)
        move(entry_id, indexes[place])
        # It takes the place of another entry. That one and the next ones move down:
        # when D moves to the top of A B C D, then A, B and C get the next index
        ids.insert(place, ids.pop(old_place))
        moved_down = [index + 1 for index in indexes[place:old_place]]
        indexes[place + 1 : old_place + 1] = moved_down


def _number_all(
    positions: list[Position],
    move: Callable[[int, int], object],
    new_order: list[int],
) -> None:
    """Give every entry an index of its own.

    From last to first, so that no move can disturb the entries that are already done.
    """
    indexes = sorted({position.index for position in positions})
    if len(indexes) < len(new_order):  # some entries share the same index
        indexes = list(range(indexes[0], indexes[0] + len(new_order)))
    for entry_id, index in zip(reversed(new_order), reversed(indexes)):
        move(entry_id, index)
