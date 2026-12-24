"""Reads and changes tasks, boards, milestones, design elements, tags and so on.

All of them are called items here, and most functions work with every kind. The 'kind'
is one of the keys of ITEM_KINDS, for example "board". An item itself is a dictionary,
just as Hack'n'Plan has sent it.
"""

from __future__ import annotations

from collections import namedtuple

from hacknplan_mcp.errors import NotFoundError, ServerError
from hacknplan_mcp.project import Project
from hacknplan_mcp.text import format_date, nested
from hacknplan_mcp.type_hints import Any

# What Hack'n'Plan calls a kind of item, and where it's found. 'area' is an area of
# [permissions] in config.ini. 'closing_body' and 'deletion_body' tell Hack'n'Plan to
# leave everything alone that is inside of the item. This server only closes and deletes
# items that are empty anyway.
ItemKind = namedtuple(
    "ItemKind",
    "area path id_field name_field closing_body deletion_body",
    defaults=(None, None),
)

ITEM_KINDS = {
    "task": ItemKind("tasks", "workitems", "workItemId", "title"),
    "board": ItemKind(
        "boards", "boards", "boardId", "name", closing_body={"closeTasks": False}
    ),
    "milestone": ItemKind(
        "milestones",
        "milestones",
        "milestoneId",
        "name",
        closing_body={"closeBoards": False, "closeTasks": False},
    ),
    "design element": ItemKind(
        "design_model",
        "designelements",
        "designElementId",
        "name",
        deletion_body={"deleteWorkItems": False},
    ),
    "tag": ItemKind("tasks", "tags", "tagId", "name"),
    "stage": ItemKind("project_settings", "stages", "stageId", "name"),
    "category": ItemKind("project_settings", "categories", "categoryId", "name"),
    "importance level": ItemKind(
        "project_settings", "importancelevels", "importanceLevelId", "name"
    ),
    "design element type": ItemKind(
        "project_settings", "designelementtypes", "designElementTypeId", "name"
    ),
    "role": ItemKind("roles", "roles", "roleId", "name"),
}
# Hack'n'Plan can't return a single tag. The other lists are short as well, so their
# entries are looked up in the list, too
KINDS_IN_SHORT_LISTS = (
    "tag",
    "stage",
    "category",
    "importance level",
    "design element type",
    "role",
)

# Fields with the same name in an answer and in a change (see current_fields)
DATES = ("startDate", "dueDate")
PLAIN_FIELDS = {
    "task": ("title", "description", "boardIndex", "designElementIndex", *DATES),
    "board": ("name", "description", "generalInfo", "milestoneId", *DATES),
    "milestone": ("name", "generalInfo", *DATES),
    "design element": ("name", "description", "index", *DATES),
    "tag": ("name", "color", "icon", "displayIconOnly"),
    "stage": ("name", "color", "icon", "status", "isUnblocker"),
    "category": ("name", "color", "icon"),
    "importance level": ("name", "color", "icon", "isDefault"),
    "design element type": ("name",),
    "role": ("name",),
}

FIELD_LABELS = {
    "title": "title",
    "name": "name",
    "description": "description",
    "generalInfo": "description",
    "estimatedCost": "estimate",
    "startDate": "start date",
    "dueDate": "due date",
    "stageId": "stage",
    "boardId": "board",
    "categoryId": "category",
    "importanceLevelId": "importance",
    "milestoneId": "milestone",
    "designElementTypeId": "type",
    "designElementId": "design element",
    "parentId": "parent",
    "isStory": "user story",
    "color": "color",
    "status": "status",
    "isUnblocker": "unblocks other tasks",
    "isDefault": "preselected",
}

# Fields that contain an id, and the list in which its name can be found
NAMED_FIELDS = {
    "stageId": "stage",
    "boardId": "board",
    "categoryId": "category",
    "importanceLevelId": "importance level",
    "milestoneId": "milestone",
    "designElementTypeId": "design element type",
    "designElementId": "design element",
}

# What a task takes over from its story, see stories.py
SHARED_WITH_STORY = ("boardId", "designElementId")


def id_of_item(kind: str, item: dict) -> int:
    """Return the id of an item. Hack'n'Plan has a different field for every kind."""
    return item[ITEM_KINDS[kind].id_field]


def item_path(project: Project, kind: str, *parts: int | str) -> str:
    """Return the address of an item, of something inside of it, or of the whole list.

    item_path(project, "task")                    /projects/1/workitems
    item_path(project, "task", 17)                /projects/1/workitems/17
    item_path(project, "task", 17, "comments")    /projects/1/workitems/17/comments
    """
    return "/".join([project.path, ITEM_KINDS[kind].path, *map(str, parts)])


def read_item(project: Project, kind: str, item_id: int) -> dict:
    """Read one item."""
    if kind in KINDS_IN_SHORT_LISTS:
        project.forget(kind)
        for entry in project.entries(kind):
            if id_of_item(kind, entry) == item_id:
                return entry
        raise NotFoundError(f"There is no {kind} #{item_id} in {project.name}.")
    try:
        return project.api.get(item_path(project, kind, item_id))
    except NotFoundError:
        raise NotFoundError(
            f"There is no {kind} #{item_id} in {project.name}."
        ) from None


def create_item(project: Project, kind: str, fields: dict) -> dict:
    """Create an item and return it. Fields without a value are left out."""
    body = {field: value for field, value in fields.items() if value not in (None, [])}
    item = project.api.post(item_path(project, kind), body)
    project.forget(kind)
    return item


def item_label(kind: str, item: dict) -> str:
    """Name an item in a way that everybody recognizes: 'task #17 Double jump'."""
    name = item.get(ITEM_KINDS[kind].name_field)
    return f"{kind} #{id_of_item(kind, item)} {name}"


def current_fields(project: Project, kind: str, item: dict) -> dict:
    """Return the fields that can be changed, named the way a change needs them.

    Hack'n'Plan answers with complete objects, but expects ids when something changes.
    """
    fields = {field: item.get(field) for field in PLAIN_FIELDS[kind]}
    if kind == "task":
        fields.update(
            isStory=bool(item.get("isStory")),
            parentId=item.get("parentStoryId"),
            estimatedCost=item.get("estimatedCost") or 0,
            categoryId=nested(item, "category", "categoryId"),
            importanceLevelId=nested(item, "importanceLevel", "importanceLevelId"),
            boardId=nested(item, "board", "boardId"),
            designElementId=nested(item, "designElement", "designElementId"),
            stageId=nested(item, "stage", "stageId"),
        )
    elif kind == "design element":
        fields["designElementTypeId"] = nested(item, "type", "designElementTypeId")
        fields["parentId"] = project.design_element(item["designElementId"]).parent_id
    return fields


def find_differences(
    project: Project, kind: str, item: dict, wanted: dict
) -> tuple[dict, dict]:
    """Return the old and the new values of all fields that really change.

    'wanted' has the new values by field, for example {"stageId": 3}. If a task joins a
    story, its board and design element always count as changed, because Hack'n'Plan
    replaces them.
    """
    current = current_fields(project, kind, item)
    new = {
        field: value
        for field, value in wanted.items()
        if not is_same_value(field, current.get(field), value)
    }
    if _joins_story(kind, new):
        new.update({f: wanted[f] for f in SHARED_WITH_STORY if f in wanted})
    return {field: current.get(field) for field in new}, new


def write_fields(project: Project, kind: str, item_id: int, new: dict) -> None:
    """Change fields of an item.

    Hack'n'Plan ignores the category while a story becomes a task, and the board and the
    design element while a task joins a story. So these two steps come first, and
    everything else follows in another request.
    """
    first_field = ""
    if kind == "task" and new.get("isStory") is False:
        first_field = "isStory"
    elif _joins_story(kind, new) and new.keys() & set(SHARED_WITH_STORY):
        first_field = "parentId"
    if first_field and len(new) > 1:
        write_fields(project, kind, item_id, {first_field: new[first_field]})
        new = {field: value for field, value in new.items() if field != first_field}
    try:
        _send_fields(project, kind, item_id, new)
    except ServerError:
        # Hack'n'Plan answers with error 500 whenever a design element without a
        # description is changed, but it saves the change
        if not _is_saved(project, kind, item_id, new):
            raise
    finally:
        project.forget(kind)


def _joins_story(kind: str, new: dict) -> bool:
    """Return whether these changes put a task into a story."""
    return kind == "task" and bool(new.get("parentId"))


def _send_fields(project: Project, kind: str, item_id: int, new: dict) -> None:
    """Send the new values of an item to Hack'n'Plan."""
    path = item_path(project, kind, item_id)
    if None in new.values() or kind == "design element type":
        # A field can only be emptied by sending the complete item, and types can't be
        # changed in another way at all. The item is read once more, because somebody
        # could have changed other fields in the meantime
        item = read_item(project, kind, item_id)
        project.api.put(path, _complete_item(current_fields(project, kind, item), new))
    else:
        project.api.patch(path, new)


def _is_saved(project: Project, kind: str, item_id: int, new: dict) -> bool:
    """Read an item again and return whether it has the new values."""
    project.forget(kind)
    item = read_item(project, kind, item_id)
    current = current_fields(project, kind, item)
    return all(
        is_same_value(field, current.get(field), value) for field, value in new.items()
    )


def set_closed(project: Project, kind: str, item: dict, should_be_closed: bool) -> None:
    """Close or reopen a board or milestone. This has an address of its own."""
    path = item_path(project, kind, id_of_item(kind, item), "closure")
    if should_be_closed:
        project.api.post(path, ITEM_KINDS[kind].closing_body)
    else:
        project.api.delete(path)
    project.forget(kind)


def _complete_item(current: dict, new: dict) -> dict:
    """Combine old and new values. Positions don't apply any more after a move."""
    complete = {field: value for field, value in current.items() if value is not None}
    if "boardId" in new or "stageId" in new:
        complete.pop("boardIndex", None)
    if "designElementId" in new:
        complete.pop("designElementIndex", None)
    return {**complete, **new}


def is_same_value(field: str, first: Any, second: Any) -> bool:
    """Compare two values of a field. No text and an empty text are the same."""
    if field.endswith("Date"):
        return format_date(first) == format_date(second)
    if field == "color":  # '#FF0000' and '#ff0000' are the same
        return (first or "").lower() == (second or "").lower()
    return (first or None) == (second or None)


def field_label(kind: str, field: str) -> str:
    """Return what people call a field. Boards have a description and general info."""
    if kind == "board" and field == "generalInfo":
        return "general info"
    return FIELD_LABELS[field]


def describe_field(project: Project, kind: str, field: str, value: object) -> str:
    """Put a field and its new value in words, for example 'stage: In progress'."""
    label = field_label(kind, field)
    if field == "isStory":
        return "converted to a user story" if value else "converted to a task"
    if field in ("description", "generalInfo"):  # usually too long to be repeated
        return f"{label} changed" if value else f"{label} emptied"
    if field == "parentId" and kind == "task":
        label = "story"
    return f"{label}: {_describe_value(project, kind, field, value)}"


def _describe_value(project: Project, kind: str, field: str, value: Any) -> str:
    """Write a value the way people know it: names instead of ids."""
    if field == "estimatedCost":
        return project.effort(value)
    if isinstance(value, bool):
        return "yes" if value else "no"
    if not value:
        return "backlog" if field == "boardId" else "none"
    if field.endswith("Date"):
        return format_date(value)
    if field == "parentId":
        if kind == "task":
            return f"#{value}"
        return project.name_of("design element", value)
    if field in NAMED_FIELDS:
        return project.name_of(NAMED_FIELDS[field], value)
    return str(value)
