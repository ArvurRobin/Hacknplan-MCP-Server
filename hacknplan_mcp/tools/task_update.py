"""The tool that changes tasks."""

from __future__ import annotations

from collections import namedtuple

from hacknplan_mcp.changes import ChangeSet
from hacknplan_mcp.errors import InvalidInputError
from hacknplan_mcp.items import item_path, read_item
from hacknplan_mcp.project import Project
from hacknplan_mcp.schema import array, boolean, integer, record, string
from hacknplan_mcp.stories import place_of_story, steps_for_tasks_of
from hacknplan_mcp.text import summarize_changes
from hacknplan_mcp.tools.comments import MAX_COMMENT_LENGTH, add_comment
from hacknplan_mcp.tools.registry import Tool
from hacknplan_mcp.tools.subtasks import SUBTASK_INPUTS, SubtaskChanges
from hacknplan_mcp.tools.task_fields import (
    TASK_INPUTS,
    category_names,
    story_category,
    translate_fields,
)

MAX_UPDATED_TASKS = 25

TASK_UPDATE_INPUT = record(
    {
        "id": integer("Task number"),
        **TASK_INPUTS,
        "story": integer("Number of the story, 0 for none"),
        "is_story": boolean("Converts a task to a user story, or a story to a task"),
        "add_tags": array(string()),
        "remove_tags": array(string()),
        "assign": array(string("Member name or 'me'")),
        "unassign": array(string()),
        "depends_on": array(integer(), "Add these dependencies"),
        "no_longer_depends_on": array(integer()),
        **SUBTASK_INPUTS,
        "comment": string("Adds a comment", max_length=MAX_COMMENT_LENGTH),
    },
    required=("id",),
)

# Tags, members and dependencies all work the same way: an id is added to a list of the
# task or removed from it
LinkInput = namedtuple("LinkInput", "label list_name is_added")
DEPENDENCY = "dependency on task"
LINK_INPUTS = {
    "add_tags": LinkInput("tag", "tags", is_added=True),
    "remove_tags": LinkInput("tag", "tags", is_added=False),
    "assign": LinkInput("member", "users", is_added=True),
    "unassign": LinkInput("member", "users", is_added=False),
    "depends_on": LinkInput(DEPENDENCY, "dependencies", is_added=True),
    "no_longer_depends_on": LinkInput(DEPENDENCY, "dependencies", is_added=False),
}


# Inputs that have an area of their own. All others belong to 'tasks.tasks'
AREA_OF_INPUT = {
    **dict.fromkeys(SUBTASK_INPUTS, "tasks.subtasks"),
    "assign": "tasks.assigned_members",
    "unassign": "tasks.assigned_members",
    "comment": "tasks.comments",
}


class Link(namedtuple("Link", "list_name linked_id is_added note")):
    """One id that has to be added or removed, and the note about it."""

    @property
    def is_old_dependency(self) -> bool:
        """Return whether the task doesn't have to wait for this one any more."""
        return self.list_name == "dependencies" and not self.is_added


@Tool(
    title="Change tasks",
    access="write",
    areas=("tasks.tasks", "tasks.subtasks", "tasks.assigned_members", "tasks.comments"),
    inputs={"tasks": array(TASK_UPDATE_INPUT, max_items=MAX_UPDATED_TASKS)},
    required=("tasks",),
)
def update_tasks(project: Project, tasks: list[dict]) -> str:
    """Change up to 25 tasks. Send only what should change.

    An empty text ('') empties a field. The board 'backlog' removes a task from its
    board.
    """
    # Everything is checked first, so that a typo doesn't leave half of the work done
    task_ids = [request["id"] for request in tasks]
    for task_id in task_ids:
        if task_ids.count(task_id) > 1:
            raise InvalidInputError(
                f"Task #{task_id} is listed twice. Put its changes into one entry."
            )
    for request in tasks:
        _check_permissions(project, request)
    updates = [TaskUpdate(project, request) for request in tasks]
    with ChangeSet(project) as change:
        lines = [update.apply(change) for update in updates]
    return change.report(*lines)


def _check_permissions(project: Project, request: dict) -> None:
    """Make sure that the AI may change everything that it wants to change."""
    for name in request.keys() - {"id"}:
        project.settings.require_write(AREA_OF_INPUT.get(name, "tasks.tasks"))
    if "delete_subtasks" in request:
        project.settings.require_delete("tasks.subtasks")


class TaskUpdate:
    """The changes to one task.

    All names are looked up at the beginning, so that a typo is noticed before anything
    has changed.
    """

    def __init__(self, project: Project, request: dict) -> None:
        """Read the task and translate what the AI wants to change."""
        self._project = project
        self._request = request
        self._task = read_item(project, "task", request["id"])
        self._path = item_path(project, "task", request["id"])
        self._fields = translate_fields(project, request)
        if "story" in request:
            self._fields["parentId"] = request["story"] or None
        self._plan_conversion()
        self._links = self._plan_links()
        self._subtasks = SubtaskChanges(project, self._task, request)

    def apply(self, change: ChangeSet) -> str:
        """Change the task and return in words what is different now."""
        story_id = self._fields.get("parentId")
        if story_id and story_id != self._task.get("parentStoryId"):
            place = place_of_story(self._project, story_id)
            self._fields = {"parentId": story_id, **place, **self._fields}
        steps = steps_for_tasks_of(self._project, self._task, self._fields)
        # A task that waits for others can't be moved to another stage, so old
        # dependencies are removed before that, and new ones are added afterwards
        first_links = [e for e in self._links if e.is_old_dependency]
        other_links = [e for e in self._links if not e.is_old_dependency]
        notes = self._apply_links(change, first_links)
        notes += change.update("task", self._task, self._fields, *steps)
        notes += self._apply_links(change, other_links)
        notes += self._subtasks.apply(change)
        if self._request.get("comment"):
            add_comment(change, "task", self._task, self._request["comment"])
            notes.append("comment added")
        title = f"#{self._task['workItemId']} {self._task['title']}"
        return summarize_changes(title, notes)

    def _plan_conversion(self) -> None:
        """Convert a task to a story or back. Stories can't be part of another story."""
        is_story = bool(self._task.get("isStory"))
        should_be_story = self._request.get("is_story", is_story)
        if should_be_story and not is_story:
            self._fields.update(isStory=True, parentId=None)
            self._fields.pop("categoryId", None)
            self._fields.update(story_category(self._project))
        elif is_story and not should_be_story:
            self._check_can_become_task()
            self._fields["isStory"] = False
        elif is_story and (
            self._fields.get("categoryId") or self._fields.get("parentId")
        ):
            raise InvalidInputError(
                f"#{self._task['workItemId']} is a user story. Stories have no "
                "category and can't be part of another story."
            )

    def _check_can_become_task(self) -> None:
        """Make sure that a story is empty and gets a category."""
        task_id = self._task["workItemId"]
        if any(self._project.tasks(1, parentStoryId=task_id)):
            raise InvalidInputError(
                f"Story #{task_id} still has tasks. Move them first."
            )
        if "categoryId" not in self._fields:
            raise InvalidInputError(
                f"To become a task, story #{task_id} needs a category: "
                f"{category_names(self._project)}."
            )

    def _plan_links(self) -> list[Link]:
        """Find out which tags, members and dependencies have to be added or removed."""
        links = []
        for input_name, (label, list_name, is_added) in LINK_INPUTS.items():
            wanted = self._request.get(input_name, [])
            existing_ids = self._linked_ids(list_name) if wanted else set()
            for name in wanted:
                linked_id = self._find_id(list_name, name)
                is_done_already = (linked_id in existing_ids) == is_added
                if not is_done_already:
                    note = f"{label} {name} {'added' if is_added else 'removed'}"
                    links.append(Link(list_name, linked_id, is_added, note))
        return links

    def _linked_ids(self, list_name: str) -> set[int]:
        """Return the ids of all tags, members or dependencies that the task has now."""
        if list_name == "tags":
            return {tag["tagId"] for tag in self._task.get("tags") or []}
        if list_name == "users":
            members = self._task.get("assignedUsers") or []
            return {member["user"]["id"] for member in members}
        dependencies = self._project.api.get_list(f"{self._path}/dependencies")
        return {entry["workItem"]["workItemId"] for entry in dependencies}

    def _find_id(self, list_name: str, wanted: str | int) -> int:
        """Translate the name of a tag or member. Dependencies are numbers already."""
        if list_name == "tags":
            return self._project.id_of("tag", wanted)
        if list_name == "users":
            return self._project.member_id(str(wanted))
        return int(wanted)

    def _apply_links(self, change: ChangeSet, links: list[Link]) -> list[str]:
        """Add or remove tags, members or dependencies, and return notes about it."""
        for link in links:
            self._apply_link(change, link)
        return [link.note for link in links]

    def _apply_link(self, change: ChangeSet, link: Link) -> None:
        """Add or remove one tag, member or dependency."""
        list_path = f"{self._path}/{link.list_name}"
        entry_path = f"{list_path}/{link.linked_id}"
        if link.is_added:
            self._project.api.post(list_path, link.linked_id)
            undo_step = {"call": "DELETE", "path": entry_path}
        else:
            self._project.api.delete(entry_path)
            undo_step = {"call": "POST", "path": list_path, "body": link.linked_id}
        change.record_note("task", self._task, link.note, undo_step)
