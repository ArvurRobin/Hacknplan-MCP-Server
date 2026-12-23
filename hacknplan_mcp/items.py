"""Reads and changes tasks, boards, milestones, design elements and tags."""

from __future__ import annotations

from collections import namedtuple

from hacknplan_mcp.errors import NotFoundError, ServerError
from hacknplan_mcp.text import format_amount, format_date, nested

# Only for type checkers. Importing 'typing' would cost memory at every start.
TYPE_CHECKING = False
if TYPE_CHECKING:
    from hacknplan_mcp.project import Project

# 'closing_body' and 'deletion_body' tell Hack'n'Plan to leave everything alone that is
# inside of the item. This server only closes and deletes items that are empty anyway.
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


def id_of_item(kind: str, item: dict) -> int:
    """Return the id of an item. Hack'n'Plan has a different field for every kind."""
    return item[ITEM_KINDS[kind].id_field]


def item_path(project: Project, kind: str, item_id: int | None = None) -> str:
    """Return the address of an item, or of the list that new items are added to."""
    path = f"{project.path}/{ITEM_KINDS[kind].path}"
    return path if item_id is None else f"{path}/{item_id}"


def read_item(project: Project, kind: str, item_id: int) -> dict:
    """Read one item."""
    if kind == "tag":
        return _read_tag(project, item_id)
    try:
        return project.api.get(item_path(project, kind, item_id))
    except NotFoundError:
        raise NotFoundError(
            f"There is no {kind} #{item_id} in {project.name}."
        ) from None


def _read_tag(project: Project, tag_id: int) -> dict:
    """Read one tag. Hack'n'Plan only hands out the whole list."""
    project.forget("tag")
    for tag in project.entries("tag"):
        if tag["tagId"] == tag_id:
            return tag
    raise NotFoundError(f"There is no tag #{tag_id} in {project.name}.")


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
    if kind == "task":
        return _task_fields(item)
    if kind == "design element":
        return _design_element_fields(project, item)
    if kind == "tag":
        return {
            "name": item.get("name"),
            "color": item.get("color"),
            "icon": item.get("icon"),
            "displayIconOnly": item.get("displayIconOnly"),
        }
    fields = {
        "name": item.get("name"),
        "generalInfo": item.get("generalInfo"),
        "startDate": item.get("startDate"),
        "dueDate": item.get("dueDate"),
    }
    if kind == "board":
        fields["description"] = item.get("description")
        fields["milestoneId"] = item.get("milestoneId")
    return fields


def _task_fields(task: dict) -> dict:
    """Return the fields of a task or user story that can be changed."""
    return {
        "title": task.get("title"),
        "description": task.get("description"),
        "isStory": bool(task.get("isStory")),
        "parentId": task.get("parentStoryId"),
        "categoryId": nested(task, "category", "categoryId"),
        "estimatedCost": task.get("estimatedCost") or 0,
        "importanceLevelId": nested(task, "importanceLevel", "importanceLevelId"),
        "boardId": nested(task, "board", "boardId"),
        "boardIndex": task.get("boardIndex"),
        "designElementId": nested(task, "designElement", "designElementId"),
        "designElementIndex": task.get("designElementIndex"),
        "stageId": nested(task, "stage", "stageId"),
        "startDate": task.get("startDate"),
        "dueDate": task.get("dueDate"),
    }


def _design_element_fields(project: Project, item: dict) -> dict:
    """Return the fields of a design element that can be changed."""
    return {
        "designElementTypeId": nested(item, "type", "designElementTypeId"),
        "name": item.get("name"),
        "description": item.get("description"),
        "parentId": project.design_element(item["designElementId"]).parent_id,
        "index": item.get("index"),
        "startDate": item.get("startDate"),
        "dueDate": item.get("dueDate"),
    }


def find_differences(
    project: Project, kind: str, item: dict, wanted: dict
) -> tuple[dict, dict]:
    """Return the old and the new values of all fields that really change."""
    current = current_fields(project, kind, item)
    new = {
        field: value
        for field, value in wanted.items()
        if not is_same_value(field, current.get(field), value)
    }
    return {field: current.get(field) for field in new}, new


def write_fields(project: Project, kind: str, item_id: int, new: dict) -> None:
    """Change fields of an item."""
    becomes_task = kind == "task" and new.get("isStory") is False
    if becomes_task and len(new) > 1:
        # While a story becomes a task, Hack'n'Plan ignores the category. So the
        # conversion comes first, and everything else follows in a second request
        write_fields(project, kind, item_id, {"isStory": False})
        new = {field: value for field, value in new.items() if field != "isStory"}
    try:
        _send_fields(project, kind, item_id, new)
    except ServerError:
        # Hack'n'Plan answers with error 500 whenever a design element without a
        # description is changed, but it saves the change
        if not _is_saved(project, kind, item_id, new):
            raise
    finally:
        project.forget(kind)


def _send_fields(project: Project, kind: str, item_id: int, new: dict) -> None:
    """Send the new values of an item to Hack'n'Plan."""
    path = item_path(project, kind, item_id)
    if None in new.values():
        # A field can only be emptied by sending the complete item. It's read once more,
        # because somebody could have changed other fields in the meantime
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
    path = f"{item_path(project, kind, id_of_item(kind, item))}/closure"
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


def is_same_value(field: str, first, second) -> bool:
    """Compare two values of a field. No text and an empty text are the same."""
    if field.endswith("Date"):
        return format_date(first) == format_date(second)
    if field == "color":  # '#FF0000' and '#ff0000' are the same
        return (first or "").lower() == (second or "").lower()
    return (first or None) == (second or None)


def describe_field(project: Project, kind: str, field: str, value: object) -> str:
    """Put a field and its new value in words, for example 'stage: In progress'."""
    label = FIELD_LABELS[field]
    if field == "isStory":
        return "converted to a user story" if value else "converted to a task"
    if field in ("description", "generalInfo"):  # usually too long to be repeated
        return f"{label} changed" if value else f"{label} emptied"
    if field == "parentId" and kind == "task":
        label = "story"
    return f"{label}: {_describe_value(project, kind, field, value)}"


def _describe_value(project: Project, kind: str, field: str, value) -> str:
    """Write a value the way people know it: names instead of ids."""
    if field == "estimatedCost":
        return f"{format_amount(value)} {project.unit}"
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
