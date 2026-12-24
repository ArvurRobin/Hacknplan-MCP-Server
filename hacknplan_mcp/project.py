"""A Hack'n'Plan project, with everything in it that can be found by name."""

from __future__ import annotations

from collections import namedtuple
from collections.abc import Iterator

from hacknplan_mcp.cache import ExpiringCache
from hacknplan_mcp.design_tree import DesignElement, build_design_tree, find_branch
from hacknplan_mcp.errors import InvalidInputError
from hacknplan_mcp.matching import find_match
from hacknplan_mcp.permissions import AREA_OF_KIND
from hacknplan_mcp.text import format_amount, normalize

# Only for type checkers. At runtime, the two modules can't import each other.
TYPE_CHECKING = False
if TYPE_CHECKING:
    from hacknplan_mcp.context import Context

NameList = namedtuple("NameList", "path id_field")

# Everything that has a name and an id, and where Hack'n'Plan keeps it
NAME_LISTS = {
    "stage": NameList("stages", "stageId"),
    "category": NameList("categories", "categoryId"),
    "importance level": NameList("importancelevels", "importanceLevelId"),
    "tag": NameList("tags", "tagId"),
    "role": NameList("roles", "roleId"),
    "design element type": NameList("designelementtypes", "designElementTypeId"),
    "board": NameList("boards", "boardId"),
    "milestone": NameList("milestones", "milestoneId"),
}


class Project:
    """One project. Names of boards, stages and so on are remembered for a while."""

    def __init__(self, context: Context, data: dict) -> None:
        """Take over the answer of the API."""
        self.api = context.api
        self.settings = context.settings
        self.id = data["id"]
        self.name = data["name"]
        self.path = f"/projects/{self.id}"
        self.is_closed = bool(data.get("closingDate"))
        cost_metric = str(data.get("costMetric")).lower()
        # A project can also count in days, but those are only shown to people. The API
        # still has hours
        self.hours_per_day = data.get("hoursPerDay") if "day" in cost_metric else None
        self.counts_hours = "hour" in cost_metric or "day" in cost_metric
        self._unit = "h" if self.counts_hours else "pt"
        self.undo_log = context.undo_log
        self._cache = ExpiringCache()

    def effort(self, value: float | None) -> str:
        """Write an estimate or logged time with the unit of the project: '2.5 h'."""
        return f"{format_amount(value)} {self._unit}"

    # Names and ids

    def shows(self, kind: str) -> bool:
        """Return whether the AI may see the boards, tags, design elements and so on."""
        return self.settings.can_read(AREA_OF_KIND[kind])

    def entries(self, kind: str) -> list[dict]:
        """Return all stages, tags, boards and so on. Closed boards are included."""
        options = {"includeClosed": True} if kind in ("board", "milestone") else {}
        path = f"{self.path}/{NAME_LISTS[kind].path}"
        return self._cache.get(kind, lambda: self.api.get_list(path, **options))

    def id_of(self, kind: str, wanted: object) -> int:
        """Find the id of a stage, tag, board and so on by its name.

        If nothing fits, the error lists the names, so the AI must be allowed to see
        them.
        """
        self.settings.require_read(AREA_OF_KIND[kind])
        id_field = NAME_LISTS[kind].id_field
        entries = self.entries(kind)
        candidates = [(entry[id_field], entry.get("name") or "") for entry in entries]
        return find_match(kind, candidates, wanted)

    def name_of(self, kind: str, entry_id: int) -> str:
        """Find the name that belongs to an id. A hidden one is only a number."""
        if not self.shows(kind):
            return str(entry_id)
        if kind == "design element":
            names = {element.id: element.name for element in self.design_elements()}
        else:
            id_field = NAME_LISTS[kind].id_field
            names = {entry[id_field]: entry.get("name") for entry in self.entries(kind)}
        return names.get(entry_id) or str(entry_id)

    def board_id(self, wanted: str) -> int | None:
        """Find the id of a board. The backlog is not a board and has no id."""
        if normalize(wanted) in ("", "backlog"):
            return None
        return self.id_of("board", wanted)

    def boards_of(self, milestone_id: int) -> list[dict]:
        """Return the boards that belong to a milestone, closed ones included."""
        boards = self.entries("board")
        return [board for board in boards if board.get("milestoneId") == milestone_id]

    def default_board_id(self) -> int | None:
        """Return the board that Hack'n'Plan opens first."""
        for board in self.entries("board"):
            if board.get("isDefault"):
                return board["boardId"]
        return None

    # Members

    def members(self) -> list[dict]:
        """Return everybody in the project, guests included."""
        path = f"{self.path}/users"
        return self._cache.get(
            "members", lambda: self.api.get_list(path, includeGuests=True)
        )

    def member_id(self, wanted: str) -> int:
        """Find the id of a member by name. 'me' is the owner of the API key."""
        if normalize(wanted) == "me":
            return self.current_user_id()
        self.settings.require_read("members.members")
        users = [member["user"] for member in self.members()]
        candidates = [(user["id"], user.get("username") or "") for user in users]
        return find_match("member", candidates, wanted)

    def current_user_id(self) -> int:
        """Return the id of the user that the API key belongs to."""
        return self._cache.get("me", lambda: self.api.get("/users/me"))["id"]

    # Tasks

    def tasks(self, max_tasks: int, **query: object) -> Iterator[dict]:
        """Read tasks page by page. The query uses the parameter names of the API."""
        return self.api.iterate_list(f"{self.path}/workitems", max_tasks, **query)

    # Game design model

    def design_elements(self) -> list[DesignElement]:
        """Return the design model as a list in tree order."""
        path = f"{self.path}/designelements"
        return self._cache.get(
            "design element", lambda: build_design_tree(self.api.get(path))
        )

    def design_element(self, element_id: int) -> DesignElement:
        """Return one element with its place in the tree."""
        for element in self.design_elements():
            if element.id == element_id:
                return element
        raise InvalidInputError(f"There is no design element with the id {element_id}.")

    def design_branch(self, element_id: int) -> list[DesignElement]:
        """Return an element and everything inside of it, in the order of the tree."""
        return find_branch(self.design_elements(), element_id)

    def design_element_id(self, wanted: str) -> int | None:
        """Find an element by name, id or path, for example 'Weapons > Rifle'."""
        if not wanted.strip():
            return None
        self.settings.require_read("design_model.design_elements")
        elements = self.design_elements()
        path = [normalize(part) for part in wanted.split(">")]
        if len(path) > 1:
            matches = [
                element.id
                for element in elements
                if [normalize(name) for name in element.path[-len(path) :]] == path
            ]
            if len(matches) == 1:
                return matches[0]
        candidates = [(element.id, element.name) for element in elements]
        return find_match("design element", candidates, wanted)

    # Cache

    def forget(self, kind: str) -> None:
        """Read the names again next time, because something was changed."""
        self._cache.forget(kind)
