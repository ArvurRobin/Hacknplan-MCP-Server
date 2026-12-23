"""The tool that brings the cards of a board into a new order."""

from __future__ import annotations

from hacknplan_mcp.errors import InvalidInputError
from hacknplan_mcp.items import item_path, read_item
from hacknplan_mcp.ordering import Position, apply_order, complete_order, is_in_order
from hacknplan_mcp.project import Project
from hacknplan_mcp.schema import array, integer, string
from hacknplan_mcp.text import nested
from hacknplan_mcp.tools.registry import tool
from hacknplan_mcp.undo import undoes

MAX_CARDS = 1000


class Column:
    """All cards of a board that are in the same stage."""

    def __init__(self, project: Project, board_id: int | None, stage_id: int) -> None:
        """Remember which column it is. Without a board it's a part of the backlog."""
        self._project = project
        self.board_id = board_id
        self.stage_id = stage_id

    @property
    def name(self) -> str:
        """Return a name that people recognize: 'Sprint 1, In progress'."""
        board = "backlog"
        if self.board_id is not None:
            board = self._project.name_of("board", self.board_id)
        return f"{board}, {self._project.name_of('stage', self.stage_id)}"

    def read_positions(self) -> list[Position]:
        """Return the task numbers and their indexes from top to bottom."""
        tasks = self._project.tasks(
            MAX_CARDS, boardId=self.board_id or 0, stageId=self.stage_id
        )
        positions = [
            Position(task["workItemId"], task.get("boardIndex") or 0)
            for task in tasks
            if not task.get("parentStoryId")  # these are inside of the card of a story
        ]
        return sorted(positions, key=lambda position: position.index)

    def reorder(self, new_order: list[int]) -> None:
        """Bring the cards into a new order."""
        apply_order(self.read_positions, self._move, new_order)

    def _move(self, task_id: int, index: int) -> None:
        """Give a card a new index."""
        path = item_path(self._project, "task", task_id)
        self._project.api.patch(path, {"boardIndex": index})


@tool(
    title="Reorder cards",
    access="write",
    areas=("tasks",),
    inputs={
        "tasks": array(integer(), "Task numbers in their new order"),
        "place": string("Default: top", choices=("top", "bottom")),
    },
    required=("tasks",),
)
def order_cards(project: Project, tasks: list[int], place: str = "top") -> str:
    """Bring cards of a board into a new order.

    All of them must be on the same board and in the same stage. They are put at the top
    or the bottom of their column, and the other cards keep their order. To see the
    current order, use find_tasks with a board and sort=position.
    """
    first_task = read_item(project, "task", tasks[0])
    board_id = nested(first_task, "board", "boardId")
    column = Column(project, board_id, first_task["stage"]["stageId"])
    old_order = [position.entry_id for position in column.read_positions()]
    wanted = list(dict.fromkeys(tasks))
    missing = [f"#{task_id}" for task_id in wanted if task_id not in old_order]
    if missing:
        raise InvalidInputError(
            f"No card in this column ({column.name}): {', '.join(missing)}. Cards can "
            "only be sorted within one board and stage, and tasks of a story have no "
            "card of their own."
        )

    if place == "bottom":
        others = [task_id for task_id in old_order if task_id not in wanted]
        new_order = [*others, *wanted]
    else:
        new_order = complete_order(wanted, old_order)
    if new_order == old_order:
        return f"The cards are already in this order ({column.name})."

    with project.start_change() as change:
        column.reorder(new_order)
        text = f"Reordered the cards in {column.name}"
        change.record(
            f"task {wanted[0]}",
            text,
            {
                "card_order": [column.board_id, column.stage_id],
                "old": old_order,
                "new": new_order,
            },
        )
    numbers = ", ".join(f"#{task_id}" for task_id in new_order[:30])
    return change.report(f"{text}, from the top: {numbers}")


@undoes("card_order")
def _restore_order(project: Project, step: dict, text: str) -> str:
    """Go back to the old order, unless somebody has changed it since."""
    column = Column(project, *step["card_order"])
    positions = column.read_positions()
    if not is_in_order(positions, step["new"]):
        return f"Left alone because it was changed since: {text}"
    existing_ids = [position.entry_id for position in positions]
    old_order = [task_id for task_id in step["old"] if task_id in existing_ids]
    column.reorder(complete_order(old_order, existing_ids))
    return f"Taken back: {text}"
