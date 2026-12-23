"""A small imitation of Hack'n'Plan with the peculiarities that the real one has.

They were observed with the real API in December 2026. The imitation only knows the
requests that the tests need.
"""

from __future__ import annotations

import json
import re
from urllib.parse import parse_qsl

from hacknplan_mcp.api_client import HackNPlanApi, _decode_answer

STORY_CATEGORY = 1
CATEGORIES = {STORY_CATEGORY: "User story", 2: "Programming", 3: "Bug"}
STAGES = {1: "Planned", 2: "Completed"}
BOARDS = {1: "Sprint", 2: "Release"}
ELEMENT_TYPES = {1: "Object", 2: "System"}
DATE = "2026-12-23T12:00:00Z"

# Fields that a request sends as an id, and that an answer contains as an object
LINKS = {
    "categoryId": ("category", CATEGORIES),
    "stageId": ("stage", STAGES),
    "boardId": ("board", BOARDS),
    "designElementTypeId": ("type", ELEMENT_TYPES),
}


class FakeHackNPlan(HackNPlanApi):
    """Answers requests from memory instead of sending them."""

    def __init__(self) -> None:
        """Start with an empty project."""
        super().__init__("http://127.0.0.1", "test")
        self.tasks: dict[int, dict] = {}
        self.elements: dict[int, dict] = {}
        self.subtasks: dict[int, list[dict]] = {}
        self.tags: dict[int, dict] = {}
        self.metrics: dict = {}
        self.attachments: list[dict] = []
        self.stubborn_moves = 0  # so many moves of subtasks end at the bottom
        self.saves_changes = True
        self._last_id = 0

    def request(self, method: str, path: str, body: object = None):
        """Answer the way the real API does, errors included."""
        address, _, query = path.partition("?")
        address = address.replace("/projects/1/", "")
        status, answer = self._answer(method, address, dict(parse_qsl(query)), body)
        return _decode_answer(status, json.dumps(answer).encode())

    def add_task(self, title: str, **fields) -> int:
        """Put a task into the project, as if somebody did it in the browser."""
        values = {
            "categoryId": 2,
            "isStory": False,
            "parentId": None,
            "tagIds": [],
            **fields,
        }
        task_id = self._new_id()
        self.tasks[task_id] = {"title": title, "stageId": 1, **values}
        titles = values.pop("subTasks", [])
        self.subtasks[task_id] = [
            {"subTaskId": number, "title": name, "isCompleted": False}
            for number, name in enumerate(titles, start=1)
        ]
        return task_id

    def add_element(self, name: str, **fields) -> int:
        """Put a design element into the project."""
        element_id = self._new_id()
        self.elements[element_id] = {
            "name": name,
            "designElementTypeId": 1,
            "description": None,
            "parentId": None,
            **fields,
        }
        return element_id

    def subtask_titles(self, task_id: int) -> list[str]:
        """Return the titles from top to bottom."""
        return [subtask["title"] for subtask in self.subtasks[task_id]]

    def _new_id(self) -> int:
        self._last_id += 1
        return self._last_id

    def _answer(self, method: str, path: str, query: dict, body) -> tuple:
        """Choose who answers a request."""
        lists = {
            "/projects": [{"id": 1, "name": "Test", "costMetric": "hours"}],
            "categories": _names(CATEGORIES, "categoryId"),
            "stages": _names(STAGES, "stageId"),
            "designelementtypes": _names(ELEMENT_TYPES, "designElementTypeId"),
            "importancelevels": [{"importanceLevelId": 1, "name": "Normal"}],
            "users": [],
            "roles": [],
            "milestones": [],
            "boards": _names(BOARDS, "boardId"),
            "boards/1": {"boardId": 1, "name": "Sprint"},
            "boards/1/metrics": self.metrics,
        }
        if method == "GET" and path in lists:
            return 200, lists[path]
        match = re.fullmatch(r"tags(?:/(\d+))?", path)
        if match:
            return self._answer_tags(method, match.group(1), body)
        match = re.fullmatch(r"workitems/(\d+)/tags(?:/(\d+))?", path)
        if match:
            return self._answer_task_tags(method, *match.groups(), body)
        match = re.fullmatch(r"workitems/(\d+)/subtasks(?:/(\d+))?", path)
        if match:
            return self._answer_subtasks(method, *match.groups(), body)
        if re.fullmatch(r"workitems/\d+/attachments", path):
            return 200, self.attachments
        if re.fullmatch(r"workitems/\d+/(comments|dependencies)", path):
            return 200, {"commentId": 1} if method == "POST" else []
        match = re.fullmatch(r"(workitems|designelements)(?:/(\d+))?", path)
        assert match, f"The imitation doesn't know {method} {path}"
        kind, item_id = match.groups()
        if kind == "workitems":
            return self._answer_tasks(method, item_id, query, body)
        return self._answer_elements(method, item_id, body)

    def _answer_tags(self, method, tag_id, body) -> tuple:
        """There is no request for a single tag."""
        if tag_id is None and method == "GET":
            return 200, [{"tagId": key, **tag} for key, tag in self.tags.items()]
        if tag_id is None:
            new_id = self._new_id()
            self.tags[new_id] = {"color": None, "icon": None, **body}
            return 201, {"tagId": new_id, **self.tags[new_id]}
        assert method != "GET", "The real API doesn't know this request"
        tag_id = int(tag_id)
        if tag_id not in self.tags:
            return 404, None
        if method == "DELETE":
            del self.tags[tag_id]
            for task in self.tasks.values():
                task["tagIds"] = [key for key in task["tagIds"] if key != tag_id]
        elif method == "PUT":
            self.tags[tag_id] = {"color": None, "icon": None, **body}
        else:
            self.tags[tag_id].update(body)
        return 200, None

    def _answer_task_tags(self, method, task_id, tag_id, body) -> tuple:
        """Put a tag on a task or take it off."""
        if int(task_id) not in self.tasks:
            return 404, None
        tag_ids = self.tasks[int(task_id)]["tagIds"]
        if method == "POST":
            tag_ids.append(body)
        else:
            tag_ids.remove(int(tag_id))
        return 200, None

    def _answer_subtasks(self, method, task_id, subtask_id, body) -> tuple:
        """New subtasks are at the bottom. A deleted id is used again."""
        entries = self.subtasks[int(task_id)]
        if method == "GET":
            return 200, [
                {**entry, "index": index} for index, entry in enumerate(entries)
            ]
        if method == "POST":
            new_id = max((entry["subTaskId"] for entry in entries), default=0) + 1
            entries.append({"subTaskId": new_id, "title": body, "isCompleted": False})
            return 200, entries[-1]  # the reference promises a list
        entry = next(e for e in entries if e["subTaskId"] == int(subtask_id))
        if method == "DELETE":
            entries.remove(entry)
        elif "index" in body:
            entries.remove(entry)
            place = len(entries) if self.stubborn_moves > 0 else body["index"]
            self.stubborn_moves -= 1
            entries.insert(place, entry)
        else:
            entry.update(body)
        return 200, None

    def _answer_tasks(self, method, task_id, query, body) -> tuple:
        """Answer requests about tasks. Deleting a story deletes its tasks."""
        if task_id is None and method == "GET":
            story = int(query.get("parentStoryId", 0))
            tasks = [
                self._show_task(key)
                for key, task in self.tasks.items()
                if not story or task["parentId"] == story
            ]
            # Sorting by the last change sorts by the number instead
            tasks.sort(
                key=lambda task: task["workItemId"],
                reverse=query.get("sortMode") == "desc",
            )
            return 200, tasks[int(query.get("offset", 0)) :]
        if task_id is None:
            return 200, self._show_task(self.add_task(**self._with_place(body)))
        task_id = int(task_id)
        if task_id not in self.tasks:
            return 404, None
        if method == "DELETE":
            for key in [k for k, t in self.tasks.items() if t["parentId"] == task_id]:
                del self.tasks[key]
            del self.tasks[task_id]
        elif method != "GET":
            return self._change_task(task_id, body)
        return 200, self._show_task(task_id) if method == "GET" else None

    def _change_task(self, task_id: int, body: dict) -> tuple:
        """Stories need a category, and converting one doesn't change it.

        If the board or the design element of a story changes, its tasks follow.
        """
        task = self.tasks[task_id]
        if body.get("categoryId", 0) is None:
            return 400, {"message": "The category does not exist."}
        if body.get("isStory") is False and task["isStory"]:
            body = {k: v for k, v in body.items() if k != "categoryId"}
        if body.get("parentId") != task["parentId"]:
            body = self._with_place(body)
        for field in ("boardId", "designElementId"):
            if field in body and body[field] != task.get(field):
                for child in self._tasks_of(task_id):
                    child[field] = body[field]
        task.update(body)
        return 200, None

    def _tasks_of(self, story_id: int) -> list[dict]:
        return [task for task in self.tasks.values() if task["parentId"] == story_id]

    def _with_place(self, body: dict) -> dict:
        """Replace board and design element by those of the story, if there is one."""
        if not body.get("parentId"):
            return body
        story = self.tasks[body["parentId"]]
        place = {field: story.get(field) for field in ("boardId", "designElementId")}
        return {**body, **place}

    def _answer_elements(self, method, element_id, body) -> tuple:
        """Without a description, changes are saved, but the answer is error 500."""
        if element_id is None and method == "GET":
            return 200, [self._show_element(key) for key in self.elements]
        if element_id is None:
            return 200, self._show_element(self.add_element(**body))
        element_id = int(element_id)
        if element_id not in self.elements:
            return 404, None
        element = self.elements[element_id]
        if method == "DELETE":
            for key, entry in list(self.elements.items()):
                if entry["parentId"] == element_id:
                    self._answer_elements("DELETE", key, None)
            del self.elements[element_id]
        elif method != "GET":
            had_description = element["description"] is not None
            if self.saves_changes:
                element.update(body)
            if not had_description:
                return 500, None
        return 200, self._show_element(element_id) if method == "GET" else None

    def _show_task(self, task_id: int) -> dict:
        task = _with_links(self.tasks[task_id])
        tags = [{"tagId": key, **self.tags[key]} for key in task["tagIds"]]
        parent_id = task["parentId"]
        element_id = task.get("designElementId")
        element = self._show_element(element_id) if element_id else None
        return {
            **task,
            "workItemId": task_id,
            "parentStoryId": parent_id,
            "tags": tags,
            "designElement": element,
        }

    def _show_element(self, element_id: int) -> dict:
        element = _with_links(self.elements[element_id])
        parent = {"designElementId": element["parentId"]}
        return {**element, "designElementId": element_id, "parent": parent}


def _names(names: dict[int, str], id_field: str) -> list[dict]:
    """Build a list of categories, stages and so on."""
    return [{id_field: key, "name": name} for key, name in names.items()]


def _with_links(item: dict) -> dict:
    """Replace ids by objects."""
    links = {
        key: {field: item[field], "name": names[item[field]]}
        for field, (key, names) in LINKS.items()
        if item.get(field)
    }
    return {**item, **links, "creationDate": DATE}
