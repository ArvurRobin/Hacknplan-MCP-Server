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
STAGES = {1: "Planned", 2: "Completed"}  # tasks in the second one are done
BOARDS = {1: "Sprint", 2: "Release"}
ELEMENT_TYPES = {1: "Object", 2: "System"}
DATE = "2026-12-23T12:00:00Z"

# Fields that a request sends as an id, and that an answer contains as an object
LINKS = {
    "categoryId": ("category", "categories"),
    "designElementTypeId": ("type", "designelementtypes"),
    "importanceLevelId": ("importanceLevel", "importancelevels"),
    "stageId": ("stage", "stages"),
}
# Names in a search -> names in a task
TASK_FILTERS = {
    "parentStoryId": "parentId",
    "boardId": "boardId",
    "stageId": "stageId",
    "designElementId": "designElementId",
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
        self.boards = {
            key: {"boardId": key, "name": name, "milestoneId": None}
            for key, name in BOARDS.items()
        }
        self.attachments: list[dict] = []
        self.entries: dict[str, list[dict]] = {}  # comments and logged time, by address
        self.events: list[dict] = []
        self.project: dict = {"description": "A game", "generalInfo": None}
        self.queries: list[tuple[str, dict]] = []
        self.members: list[dict] = []
        level = {"importanceLevelId": 1, "name": "Normal", "isDefault": True}
        self.lists = {
            "categories": _names(CATEGORIES, "categoryId"),
            "stages": [_show_stage(key) for key in STAGES],
            "designelementtypes": _names(ELEMENT_TYPES, "designElementTypeId"),
            "importancelevels": [level],
            "roles": [],
        }
        self.design_access = _access(3, "Game design model", False)
        self.category_access = [
            {"categoryId": key, "canRead": True, "canUpdate": False, "canWrite": False}
            for key in CATEGORIES
        ]
        self.sections = [_access(1, "Boards", True), _access(2, "Storage", False)]
        self.milestones: dict[int, dict] = {}
        self.new_projects: list[dict] = []
        self.stubborn_moves = 0  # so many moves of subtasks end at the bottom
        self.saves_changes = True
        self._last_id = 0
        self._query: dict = {}
        self._routes = {  # addresses, and who answers them
            r"tags(?:/(\d+))?": self._answer_tags,
            r"workitems/(\d+)/tags(?:/(\d+))?": self._answer_task_tags,
            r"workitems/(\d+)/users(?:/(\d+))?": self._answer_task_users,
            r"workitems/(\d+)/subtasks(?:/(\d+))?": self._answer_subtasks,
            r"workitems/(\d+)/dependencies(?:/(\d+))?": self._answer_dependencies,
            r"\w+/\d+/attachments(?:/(\d+))?": self._answer_attachments,
            r"(\w+/\d+/(?:comments|worklogs))(?:/(\d+))?": self._answer_entries,
            r"milestones(?:/(\d+))?": self._answer_milestones,
            r"boards/default": self._answer_default_board,
            r"boards(?:/(\d+)(/closure)?)?": self._answer_boards,
            f"({'|'.join(self.lists)})(?:/(\\d+))?": self._answer_lists,
            r"users/(\d+)": self._answer_members,
            r"(/projects(?:/1)?)": self._answer_projects,
            r"designelements/\d+/metrics": self._answer_metrics,
            r"workitems(?:/(\d+))?": self._answer_tasks,
            r"designelements(?:/(\d+))?": self._answer_elements,
        }

    def request(self, method: str, path: str, body: object = None):
        """Answer the way the real API does, errors included."""
        address, _, query = path.partition("?")
        address = address.replace("/projects/1/", "")
        self.queries.append((address, dict(parse_qsl(query))))
        status, answer = self._answer(method, address, dict(parse_qsl(query)), body)
        return _decode_answer(status, json.dumps(answer).encode())

    def upload(self, path: str, name: str, file_type: str, data: bytes):
        """Attach a file. If its name is taken, it gets a number, like in Hack'n'Plan.

        The answer isn't used.
        """
        names = [entry["file"]["name"] for entry in self.attachments]
        if name in names:
            stem, dot, ending = name.rpartition(".")
            name = f"{stem}({names.count(name)}){dot}{ending}"
        file = {"name": name, "size": len(data) // 1024, "url": file_type}
        self.attach(file)

    def attach(self, file: dict) -> int:
        """Attach a file to all tasks and design elements."""
        entry = {
            "attachmentId": self._new_id(),
            "file": file,
            "isCardPicture": False,
            "creationDate": DATE,
        }
        self.attachments.append(entry)
        return entry["attachmentId"]

    def add_entry(self, address: str, author: str = "anna", **fields) -> int:
        """Put a comment or logged time somewhere: 'workitems/1/comments'."""
        id_field = "commentId" if address.endswith("comments") else "workLogId"
        entry = {id_field: self._new_id(), "creationDate": DATE, **fields}
        entry["user"] = {"id": len(author), "username": author}
        self.entries.setdefault(address, []).append(entry)
        return entry[id_field]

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

    def add_board(self, name: str, **fields) -> int:
        """Put a board into the project."""
        board_id = self._new_id() + 100  # the first ones exist from the beginning
        self.boards[board_id] = {
            "boardId": board_id,
            "name": name,
            "milestoneId": None,
            **fields,
        }
        return board_id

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
            "users": self.members,
            "metrics": self.metrics,
            "boards/1/metrics": self.metrics,
            "/projects/1": {"id": 1, "name": "Test", **self.project},
            "/users/me": {"id": 5, "username": "robin"},
            "events": self.events,
        }
        if method == "GET" and path in lists:
            return 200, lists[path]
        self._query = query
        for pattern, answer in self._routes.items():
            match = re.fullmatch(pattern, path)
            if match:
                return answer(method, *match.groups(), body)
        raise AssertionError(f"The imitation doesn't know {method} {path}")

    def _answer_projects(self, method, path, body) -> tuple:
        """Create a project or change the only one."""
        if path == "/projects":
            assert method == "POST"
            self.new_projects.append(body)
            return 201, {"id": 100 + len(self.new_projects), **body}
        assert method == "PATCH"
        self.project.update(body)
        return 200, None

    def _answer_members(self, method, user_id, body) -> tuple:
        """Give a member another role."""
        assert (method, list(body)) == ("PATCH", ["roleId"])
        (role,) = [r for r in self.lists["roles"] if r["roleId"] == body["roleId"]]
        for member in self.members:
            if member["user"]["id"] == int(user_id):
                member["role"] = role
        return 200, None

    def _answer_lists(self, method, name, entry_id, body) -> tuple:
        """Answer requests about stages, categories, roles and so on."""
        entries = self.lists[name]
        if method == "GET":
            assert entry_id is None
            return 200, entries
        id_field = next(field for field in entries[0] if field.endswith("Id"))
        if method == "POST":
            if name == "stages" and not (body.get("color") and body.get("icon")):
                return 500, None
            entries.append({id_field: self._new_id() + 1000, **body})
            return 201, entries[-1]
        (entry,) = [e for e in entries if e[id_field] == int(entry_id)]
        if method == "DELETE":
            entries.remove(entry)
            return 200, None
        if name == "designelementtypes" and method == "PATCH":
            return 405, None
        if body.get("isDefault"):
            for other in entries:
                other["isDefault"] = False
        permissions = body.pop("permissions", None)
        entry.update(body)
        return 200, self._change_role(permissions) if name == "roles" else entry

    def _change_role(self, permissions: dict | None) -> dict:
        """All roles share the same rights here. Only this answer shows them."""
        if permissions:
            assert set(permissions) == {
                "categoryPermissions",
                "gameDesignModelPermissions",
                "featurePermissions",
            }
            self.category_access = permissions["categoryPermissions"]
            self.design_access = permissions["gameDesignModelPermissions"]
            self.sections = permissions["featurePermissions"]
        return {
            "categoryAccess": self.category_access,
            "designAccess": self.design_access,
            "featureAccess": self.sections,
        }

    def _answer_metrics(self, _method, _body) -> tuple:
        """The numbers of design elements are chosen by the test, like all others."""
        return 200, self.metrics

    def _answer_attachments(self, method, attachment_id, _body) -> tuple:
        """The same request chooses a card picture and takes it off again."""
        if method == "GET":
            return 200, self.attachments
        chosen = int(attachment_id)
        if method == "DELETE":
            self.attachments = [
                entry for entry in self.attachments if entry["attachmentId"] != chosen
            ]
        for entry in self.attachments:
            is_chosen = entry["attachmentId"] == chosen
            entry["isCardPicture"] = is_chosen and not entry["isCardPicture"]
        return 200, None

    def _answer_entries(self, method, address, entry_id, body) -> tuple:
        """Answer requests about comments and logged time."""
        # The address for deleting comments of design elements lacks an 's'
        address = address.replace("designelement/", "designelements/")
        entries = self.entries.setdefault(address, [])
        if method == "GET":
            return 200, entries
        if method == "POST":
            fields = body if isinstance(body, dict) else {"text": body}
            self.add_entry(address, "robin", **fields)
            return 201, entries[-1]
        if method == "PUT":
            (entry,) = [e for e in entries if e.get("commentId") == int(entry_id)]
            entry["text"] = body
            return 200, None
        assert method == "DELETE"
        self.entries[address] = [
            e
            for e in entries
            if int(entry_id) not in (e.get("commentId"), e.get("workLogId"))
        ]
        return 200, None

    def _answer_dependencies(self, method, task_id, required_id, body) -> tuple:
        """An answer has the tasks that must be done first, never the ones that wait."""
        required_ids = self.tasks[int(task_id)].setdefault("dependencyIds", [])
        if method == "GET":
            return 200, [{"workItem": self._show_task(key)} for key in required_ids]
        if method == "POST":
            required_ids.append(body)
        else:
            required_ids.remove(int(required_id))
        return 200, None

    def _answer_default_board(self, method, body) -> tuple:
        """Choose another default board."""
        assert method == "POST"
        for board_id, board in self.boards.items():
            board["isDefault"] = board_id == body
        return 200, None

    def _answer_boards(self, method, board_id, closure, body) -> tuple:
        """Answer requests about boards. Their tasks stay when a board is deleted."""
        if board_id is None and method == "GET":
            return 200, list(self.boards.values())
        if board_id is None:
            if body.get("milestoneId") and body["milestoneId"] not in self.milestones:
                return 400, {"message": "The milestone does not exist."}
            return 201, self.boards[self.add_board(**body)]
        board = self.boards.get(int(board_id))
        if board is None:
            return 404, None
        if closure:
            assert body in (None, {"closeTasks": False})
            board["closingDate"] = DATE if method == "POST" else None
        elif method == "DELETE":
            del self.boards[int(board_id)]
            # Whichever board was deleted, the first one is the default board now
            self._answer_default_board("POST", next(iter(self.boards), None))
        elif method != "GET":
            board.update(body)
        return 200, board

    def _answer_milestones(self, method, milestone_id, body) -> tuple:
        """Answer requests about milestones. The id of a deleted one is used again."""
        if milestone_id is None and method == "GET":
            return 200, list(self.milestones.values())
        if milestone_id is None:
            new_id = max(self.milestones, default=0) + 1
            self.milestones[new_id] = {"milestoneId": new_id, **body}
            return 201, self.milestones[new_id]
        milestone = self.milestones.get(int(milestone_id))
        if milestone is None:
            return 404, None
        if method == "DELETE":
            del self.milestones[int(milestone_id)]
        elif method != "GET":
            milestone.update(body)
        return 200, milestone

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

    def _answer_task_users(self, method, task_id, user_id, body) -> tuple:
        """Assign a member to a task or take the member off."""
        members = self.tasks[int(task_id)].setdefault("assignedUsers", [])
        if method == "POST":
            members.append({"user": {"id": body, "username": f"user {body}"}})
        else:
            members[:] = [m for m in members if m["user"]["id"] != int(user_id)]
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

    def _answer_tasks(self, method, task_id, body) -> tuple:
        """Answer requests about tasks. Deleting a story deletes its tasks."""
        query = self._query
        if task_id is None and method == "GET":
            tasks = [
                self._show_task(key)
                for key, task in self.tasks.items()
                if all(
                    (task.get(field) or 0) == int(query[name])
                    for name, field in TASK_FILTERS.items()
                    if name in query
                )
            ]
            # Sorting by the last change sorts by the number instead
            tasks.sort(
                key=lambda task: task["workItemId"],
                reverse=query.get("sortMode") == "desc",
            )
            offset = int(query.get("offset", 0))
            return 200, tasks[offset : offset + int(query.get("limit", 20))]
        if task_id is None:
            return self._create_task(body)
        task_id = int(task_id)
        if task_id not in self.tasks:
            return 404, None
        if method == "DELETE":
            for key in [k for k, t in self.tasks.items() if t["parentId"] == task_id]:
                del self.tasks[key]
            del self.tasks[task_id]
            for task in self.tasks.values():
                if task_id in task.get("dependencyIds", []):
                    task["dependencyIds"].remove(task_id)
        elif method != "GET":
            return self._change_task(task_id, body)
        return 200, self._show_task(task_id) if method == "GET" else None

    def _create_task(self, body: dict) -> tuple:
        """The board and the story of a new task have to exist."""
        for field, items in (("parentId", self.tasks), ("boardId", self.boards)):
            if body.get(field) and body[field] not in items:
                return 400, {"message": f"{field} does not exist."}
        return 200, self._show_task(self.add_task(**self._with_place(body)))

    def _change_task(self, task_id: int, body: dict) -> tuple:
        """Stories need a category, and converting one doesn't change it.

        If the board or the design element of a story changes, its tasks follow.
        """
        task = self.tasks[task_id]
        if body.get("stageId", task["stageId"]) != task["stageId"]:
            for required_id in task.get("dependencyIds", []):
                if self.tasks[required_id]["stageId"] != len(STAGES):
                    return 400, {"message": "The work item is blocked."}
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
        """Answer requests about design elements."""
        if element_id is None and method == "GET":
            return 200, self._show_elements_in(None)
        if element_id is None:
            if body.get("parentId", 0) not in (0, *self.elements):
                return 500, None
            return 200, self._show_element(self.add_element(**body))
        return self._answer_element(method, int(element_id), body)

    def _answer_element(self, method, element_id, body) -> tuple:
        """Without a description, changes are saved, but the answer is error 500."""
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

    def _show_elements_in(self, parent_id: int | None) -> list[dict]:
        """Return the elements inside of another one, together with their contents."""
        return [
            {**self._show_element(key), "children": self._show_elements_in(key)}
            for key, element in self.elements.items()
            if element["parentId"] == parent_id
        ]

    def _show_task(self, task_id: int) -> dict:
        task = self._with_links(self.tasks[task_id])
        board = self.boards.get(task.get("boardId"))  # tests can create new ones
        task["board"] = board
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
            "hasDependencies": bool(task.get("dependencyIds")),
        }

    def _with_links(self, item: dict) -> dict:
        """Replace ids by objects."""
        links = {}
        for id_field, (key, list_name) in LINKS.items():
            for entry in self.lists[list_name]:
                if entry[id_field] == item.get(id_field):
                    links[key] = entry
        return {"creationDate": DATE, **item, **links}

    def _show_element(self, element_id: int) -> dict:
        element = self._with_links(self.elements[element_id])
        parent = {"designElementId": element["parentId"]}
        tasks = [
            t for t in self.tasks.values() if t.get("designElementId") == element_id
        ]
        return {
            **element,
            "designElementId": element_id,
            "parent": parent,
            "totalWorkItemCount": len(tasks),
        }


def _access(section_id: int, name: str, can_write: bool) -> dict:
    """Return the rights for a section of the project that can be read."""
    return {"id": section_id, "name": name, "canRead": True, "canWrite": can_write}


def _show_stage(stage_id: int) -> dict:
    """Return a stage. Only the last one closes tasks."""
    status = "closed" if stage_id == len(STAGES) else "created"
    return {
        "stageId": stage_id,
        "name": STAGES[stage_id],
        "status": status,
        "icon": "check" if status == "closed" else "calendar",
    }


def _names(names: dict[int, str], id_field: str) -> list[dict]:
    """Build a list of categories, stages and so on."""
    return [{id_field: key, "name": name} for key, name in names.items()]
