"""Tools that create and copy tasks."""

from __future__ import annotations

from collections import namedtuple

from hacknplan_mcp.changes import ChangeSet
from hacknplan_mcp.errors import InvalidInputError
from hacknplan_mcp.items import item_path, read_item
from hacknplan_mcp.project import Project
from hacknplan_mcp.rendering import describe_task
from hacknplan_mcp.schema import array, boolean, integer, record, string
from hacknplan_mcp.text import nested, normalize
from hacknplan_mcp.tools.registry import tool
from hacknplan_mcp.tools.subtasks import read_subtasks
from hacknplan_mcp.tools.task_fields import (
    SHARED_INPUTS,
    TASK_INPUTS,
    category_names,
    fields_for_copy,
    translate_fields,
)

MAX_NEW_TASKS = 25
MAX_COPIED_TASKS = 40

NEW_TASK_INPUT = record(
    {
        **TASK_INPUTS,
        "is_story": boolean(),
        "story": string("Number of a story, or title of one in this call"),
        "tags": array(string()),
        "assign": array(string("Member name or 'me'")),
        "subtasks": array(string()),
        "depends_on": array(integer(), "Numbers of tasks that must be done first"),
    },
    required=("title",),
)

# A task that is about to be created. If it belongs to a story from the same call,
# 'new_story' is the title of the story, because there is no number for it yet.
NewTask = namedtuple("NewTask", "fields stage_id new_story")


@tool(
    title="Create tasks",
    access="write",
    areas=("tasks",),
    inputs={
        **SHARED_INPUTS,
        "tasks": array(NEW_TASK_INPUT, max_items=MAX_NEW_TASKS),
    },
    required=("tasks",),
    only_adds=True,
)
def create_tasks(project: Project, tasks: list[dict], **shared_fields: str) -> str:
    """Create up to 25 tasks or user stories.

    Fields outside of 'tasks' apply to every task that doesn't set them itself. Tasks
    need a category. To build a story with tasks in one call, list the story first and
    use its title as 'story'.
    """
    # Everything is checked first, so that a typo doesn't leave half of the tasks behind
    plans: list[NewTask] = []
    for request in tasks:
        plans.append(_plan_task(project, {**shared_fields, **request}, plans))

    lines = []
    story_ids: dict[str, int] = {}
    with project.start_change() as change:
        for plan in plans:
            if plan.new_story:
                plan.fields["parentId"] = story_ids[plan.new_story]
            task = change.create("task", plan.fields)
            if plan.fields["isStory"]:
                story_ids[normalize(plan.fields["title"])] = task["workItemId"]
            line = f"Created {describe_task(project, task)}"
            if plan.stage_id is not None:
                line += _move_to_stage(project, task, plan.stage_id)
            lines.append(line)
    return change.report(*lines)


@tool(
    title="Duplicate a task",
    access="write",
    areas=("tasks",),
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
    dependencies. It starts in the first stage, without comments, logged time and
    attachments.
    """
    original = read_item(project, "task", task)
    child_ids = []
    if original.get("isStory") and include_tasks:
        children = project.tasks(MAX_COPIED_TASKS + 1, parentStoryId=task)
        child_ids = [child["workItemId"] for child in children]
    if len(child_ids) > MAX_COPIED_TASKS:
        raise InvalidInputError(
            f"This story has more than {MAX_COPIED_TASKS} tasks. Copy it without them "
            "(include_tasks=false) and create the ones that you need."
        )

    fields = _plan_copy(project, original)
    fields["title"] = title.strip() or f"{original['title']} (copy)"
    child_fields = {
        child_id: _plan_copy(project, read_item(project, "task", child_id))
        for child_id in child_ids
    }
    with project.start_change() as change:
        copy = change.create("task", fields)
        copies = [copy, *_copy_children(change, copy["workItemId"], child_fields)]
    return change.report(*(f"Created {describe_task(project, new)}" for new in copies))


def _move_to_stage(project: Project, new_task: dict, stage_id: int) -> str:
    """Move a new task, because Hack'n'Plan puts all of them into the first stage.

    Return a note about it, or an empty text if the task is in the right stage already.
    """
    if nested(new_task, "stage", "stageId") == stage_id:
        return ""
    path = item_path(project, "task", new_task["workItemId"])
    project.api.patch(path, {"stageId": stage_id})
    return f" | moved to {project.name_of('stage', stage_id)}"


def _plan_task(
    project: Project, request: dict, earlier_plans: list[NewTask]
) -> NewTask:
    """Check one task and translate it into what Hack'n'Plan expects."""
    is_story = request.get("is_story", False)
    fields = translate_fields(project, request)
    stage_id = fields.pop("stageId", None)
    fields["isStory"] = is_story
    fields.setdefault("estimatedCost", 0)
    fields.setdefault("importanceLevelId", _default_importance_id(project))
    if is_story:
        fields.pop("categoryId", None)
    elif "categoryId" not in fields:
        raise InvalidInputError(
            f"Task '{request['title']}' needs a category: {category_names(project)}."
        )
    fields["tagIds"] = [project.id_of("tag", name) for name in request.get("tags", [])]
    fields["assignedUserIds"] = [
        project.member_id(name) for name in request.get("assign", [])
    ]
    fields["subTasks"] = request.get("subtasks")
    fields["dependencyIds"] = request.get("depends_on")

    new_story = None
    if normalize(request.get("story", "")):
        fields["parentId"], new_story = _find_story(request, earlier_plans)
    return NewTask(fields, stage_id, new_story)


def _find_story(
    request: dict, earlier_plans: list[NewTask]
) -> tuple[int | None, str | None]:
    """Return the number of an existing story, or the title of one from this call."""
    if request.get("is_story"):
        raise InvalidInputError("A story can't be part of another story.")
    story = normalize(request["story"])
    if story in _titles_of_stories(earlier_plans):
        return None, story
    number = story.lstrip("#")
    if not number.isdigit():
        raise InvalidInputError(
            f"Story '{request['story']}' isn't in this call. List it before its tasks, "
            "or use the number of an existing story."
        )
    return int(number), None


def _titles_of_stories(plans: list[NewTask]) -> set[str]:
    """Return the titles of all stories that will be created."""
    return {normalize(plan.fields["title"]) for plan in plans if plan.fields["isStory"]}


def _default_importance_id(project: Project) -> int:
    """Return the preselected importance level, or else the one in the middle."""
    levels = project.entries("importance level")
    middle_level = levels[len(levels) // 2]
    default_level = next((level for level in levels if level.get("isDefault")), None)
    return (default_level or middle_level)["importanceLevelId"]


def _plan_copy(project: Project, task: dict) -> dict:
    """Return the fields for a copy of a task."""
    path = f"{item_path(project, 'task', task['workItemId'])}/subtasks"
    subtasks = read_subtasks(project.api, path)
    return {
        **fields_for_copy(project, task),
        "subTasks": [subtask["title"] for subtask in subtasks],
    }


def _copy_children(
    change: ChangeSet, story_id: int, child_fields: dict[int, dict]
) -> list[dict]:
    """Create the tasks of a copied story.

    If they depend on each other, the copies have to depend on the copies.
    """
    api = change.project.api
    copies = {}
    for old_id, fields in child_fields.items():
        copy_fields = {
            **fields,
            "parentId": story_id,
            "dependencyIds": [
                task_id
                for task_id in fields["dependencyIds"]
                if task_id not in child_fields
            ],
        }
        copies[old_id] = change.create("task", copy_fields)

    for old_id, fields in child_fields.items():
        path = item_path(change.project, "task", copies[old_id]["workItemId"])
        for task_id in fields["dependencyIds"]:
            if task_id in copies:
                api.post(f"{path}/dependencies", copies[task_id]["workItemId"])
    return list(copies.values())
