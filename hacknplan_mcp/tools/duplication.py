"""Tools that copy tasks, boards and design elements."""

from __future__ import annotations

from hacknplan_mcp.changes import ChangeSet
from hacknplan_mcp.errors import InvalidInputError
from hacknplan_mcp.items import current_fields, item_path, read_item
from hacknplan_mcp.project import Project
from hacknplan_mcp.rendering import describe_task
from hacknplan_mcp.schema import boolean, integer, string
from hacknplan_mcp.tools.inputs import (
    DATE,
    DESIGN_ELEMENT,
    check_name_is_free,
    find_design_element,
    translate_details,
)
from hacknplan_mcp.tools.registry import Tool
from hacknplan_mcp.tools.subtasks import subtasks_of
from hacknplan_mcp.tools.task_fields import fields_for_copy

MAX_COPIED_TASKS = 100  # each of them takes two or three requests
MAX_COPIED_ELEMENTS = 50


@Tool(
    title="Duplicate a task",
    access="write",
    areas=("tasks.tasks",),
    inputs={
        "task": integer("Number of the task or story"),
        "title": string("Default: the old title with '(copy)'"),
        "include_tasks": boolean("For a story: copy its tasks as well. Default: true"),
    },
    required=("task",),
    only_adds=True,
)
def duplicate_task(
    project: Project, task: int, title: str = "", include_tasks: bool = True
) -> str:
    """Copy a task, or a user story together with its tasks.

    The copy has the same description, estimate, board, tags, members, subtasks and
    dependencies, as far as config.ini lets you add them. It starts in the first stage,
    without comments, logged time and attachments.
    """
    original = read_item(project, "task", task)
    tasks = [original]
    if original.get("isStory") and include_tasks:
        tasks += project.tasks(MAX_COPIED_TASKS + 1, parentStoryId=task)
    copier = TaskCopier(project, tasks)
    copier.fields[task]["title"] = title.strip() or f"{original['title']} (copy)"
    with ChangeSet(project) as change:
        copies = copier.create_copies(change)
    return change.report(*(f"Created {describe_task(project, new)}" for new in copies))


@Tool(
    title="Duplicate a board",
    access="write",
    areas=("planning.boards",),
    inputs={
        "board": string("Name or id"),
        "name": string("Name of the copy"),
        "start_date": DATE,
        "due_date": DATE,
        "include_tasks": boolean("Copy its tasks as well. Default: true"),
    },
    required=("board", "name"),
    only_adds=True,
)
def duplicate_board(
    project: Project, board: str, name: str, include_tasks: bool = True, **dates: str
) -> str:
    """Copy a board with its tasks, for example to use it as a template for sprints.

    The copy is in the same milestone. All of its tasks start in the first stage. Dates,
    comments, logged time and attachments aren't copied.
    """
    original = read_item(project, "board", project.id_of("board", board))
    check_name_is_free("board", name, [e["name"] for e in project.entries("board")])
    fields = current_fields(project, "board", original)
    fields.update(startDate=None, dueDate=None)
    fields.update(translate_details("board", {"name": name, **dates}))

    tasks: list[dict] = []
    if include_tasks:
        project.settings.require_write("tasks.tasks")
        board_id = original["boardId"]
        tasks = list(project.tasks(MAX_COPIED_TASKS + 1, boardId=board_id))
    copier = TaskCopier(project, tasks)
    with ChangeSet(project) as change:
        copy = change.create("board", fields)
        for task_fields in copier.fields.values():
            task_fields.update(boardId=copy["boardId"], startDate=None, dueDate=None)
        copies = copier.create_copies(change)
    return change.report(
        f"Created board {copy['name']} (id {copy['boardId']}), tasks: {len(copies)}"
    )


@Tool(
    title="Duplicate a design element",
    access="write",
    areas=("design_model.design_elements",),
    inputs={
        "element": DESIGN_ELEMENT,
        "name": string("Name of the copy"),
        "parent": string("Where the copy goes. Default: next to the original"),
        "include_tasks": boolean("Copy the linked tasks as well. Default: false"),
    },
    required=("element", "name"),
    only_adds=True,
)
def duplicate_design_element(
    project: Project,
    element: str,
    name: str,
    parent: str | None = None,
    include_tasks: bool = False,
) -> str:
    """Copy a design element with everything inside of it.

    Copied tasks are on the same boards as the originals, with the same dates, and start
    in the first stage. Comments, logged time and attachments aren't copied.
    """
    element_id = find_design_element(project, element)
    branch = project.design_branch(element_id)
    if len(branch) > MAX_COPIED_ELEMENTS:
        raise InvalidInputError(
            f"There are {len(branch)} design elements in it, but only "
            f"{MAX_COPIED_ELEMENTS} can be copied at once. Copy its parts one by one."
        )
    kind = "design element"
    # Everything is read first, because the new elements could be inside of the old ones
    originals = {
        entry.id: current_fields(project, kind, read_item(project, kind, entry.id))
        for entry in branch
    }
    for fields in originals.values():
        del fields["index"]
    originals[element_id].update(translate_details(kind, {"name": name}))
    if parent is not None:
        originals[element_id]["parentId"] = project.design_element_id(parent)
    copier = TaskCopier(project, _tasks_of(project, branch) if include_tasks else [])

    new_ids: dict[int, int] = {}  # the id of the original -> the id of its copy
    with ChangeSet(project) as change:
        for old_id, fields in originals.items():
            fields["parentId"] = new_ids.get(fields["parentId"], fields["parentId"])
            new_ids[old_id] = change.create(kind, fields)["designElementId"]
        for task_fields in copier.fields.values():
            task_fields["designElementId"] = new_ids[task_fields["designElementId"]]
        copies = copier.create_copies(change)
    return change.report(
        f"Created {name} (id {new_ids[element_id]}), design elements: {len(new_ids)}, "
        f"tasks: {len(copies)}"
    )


def _tasks_of(project: Project, elements: list) -> list[dict]:
    """Return the tasks that are linked to these design elements."""
    project.settings.require_write("tasks.tasks")
    tasks: list[dict] = []
    for element in elements:
        if element.total_tasks and len(tasks) <= MAX_COPIED_TASKS:
            tasks += project.tasks(MAX_COPIED_TASKS + 1, designElementId=element.id)
    return tasks


class TaskCopier:
    """Copies tasks that belong together.

    If a story and its tasks are copied, the new tasks belong to the new story. If tasks
    depend on each other, the copies depend on the copies.
    """

    def __init__(self, project: Project, tasks: list[dict]) -> None:
        """Read everything that is needed. 'fields' can still be changed afterwards."""
        if len(tasks) > MAX_COPIED_TASKS:
            raise InvalidInputError(
                f"There are more than {MAX_COPIED_TASKS} tasks. Copy it without them "
                "(include_tasks=false) and create the ones that you need."
            )
        # Stories come first, and new cards are added at the bottom of their column
        in_order = sorted(
            tasks,
            key=lambda task: (not task.get("isStory"), task.get("boardIndex") or 0),
        )
        self.fields = {
            task["workItemId"]: _plan_copy(project, task) for task in in_order
        }

    def create_copies(self, change: ChangeSet) -> list[dict]:
        """Create all copies and return them."""
        copies: dict[int, dict] = {}  # the number of the original -> its copy
        for old_id, fields in self.fields.items():
            wanted = fields["dependencyIds"]
            others = [task_id for task_id in wanted if task_id not in self.fields]
            new_fields = {**fields, "dependencyIds": others}
            if fields["parentId"] in copies:
                new_fields["parentId"] = copies[fields["parentId"]]["workItemId"]
            copies[old_id] = change.create("task", new_fields)

        project = change.project
        for old_id, fields in self.fields.items():
            copy_id = copies[old_id]["workItemId"]
            for task_id in fields["dependencyIds"]:
                if task_id in copies:
                    path = item_path(project, "task", copy_id, "dependencies")
                    project.api.post(path, copies[task_id]["workItemId"])
        return list(copies.values())


def _plan_copy(project: Project, task: dict) -> dict:
    """Return the fields for a copy of a task.

    A copy must not be a way around config.ini. So it has no members or subtasks if the
    AI couldn't add them itself.
    """
    fields = fields_for_copy(project, task)
    if not project.settings.can_write("tasks.assigned_members"):
        fields["assignedUserIds"] = []
    if project.settings.can_write("tasks.subtasks"):
        subtasks = subtasks_of(project, task["workItemId"]).read()
        fields["subTasks"] = [subtask["title"] for subtask in subtasks]
    return fields
