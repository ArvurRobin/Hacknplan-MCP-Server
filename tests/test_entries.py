"""Comments, logged time and attachments of a task."""

from __future__ import annotations

import base64
import http.server
import threading
import unittest

from hacknplan_mcp.api_client import HackNPlanApi
from hacknplan_mcp.errors import InvalidInputError
from tests.tool_test import ToolTest


class DeletionTest(ToolTest):
    """Deletes single comments and time entries."""

    def setUp(self):
        super().setUp()
        self.context.settings.delete_mode = "yes"
        self.task = self.api.add_task("Dragon")
        self.comments = f"workitems/{self.task}/comments"
        self.logs = f"workitems/{self.task}/worklogs"

    def delete(self, kind: str, entry: int, **place) -> str:
        """Delete a comment or a time entry."""
        return self.run_tool("delete_item", kind=kind, item_id=entry, **place)

    def test_comment(self):
        kept = self.api.add_entry(self.comments, text="Keep this")
        comment = self.api.add_entry(self.comments, text="Too large")
        self.delete("comment", comment, in_task=self.task)
        (left,) = self.api.entries[self.comments]
        self.assertEqual(left["commentId"], kept)
        self.run_tool("undo_change")
        restored = self.api.entries[self.comments][-1]
        self.assertRegex(restored["text"], r"^\(anna, 2026-12-23\) Too large$")

    def test_long_comment_comes_back_in_parts(self):
        comment = self.api.add_entry(self.comments, text="x" * 5000)
        self.delete("comment", comment, in_task=self.task)
        self.run_tool("undo_change")
        lengths = [len(entry["text"]) for entry in self.api.entries[self.comments]]
        self.assertEqual(lengths, [5000, len("(anna, 2026-12-23) ")])

    def test_comment_of_a_design_element(self):
        element = self.api.add_element("Rifle")
        address = f"designelements/{element}/comments"
        comment = self.api.add_entry(address, text="Louder")
        self.delete("comment", comment, in_design_element="Rifle")
        self.assertEqual(self.api.entries[address], [])

    def test_time_entry(self):
        entry = self.api.add_entry(self.logs, value=2, comment="Wings")
        self.delete("time_entry", entry, in_task=self.task)
        self.assertEqual(self.api.entries[self.logs], [])
        self.run_tool("undo_change")
        (restored,) = self.api.entries[self.logs]
        self.assertEqual(restored["value"], 2)
        self.assertIn("Wings", restored["comment"])

    def test_comment_of_a_time_entry(self):
        entry = self.api.add_entry(self.logs, value=2, comment="Wings")
        log = {"workLogId": entry}
        self.api.add_entry(self.comments, text="Wings", workLog=log)
        self.delete("time_entry", entry, in_task=self.task)
        self.assertEqual(self.api.entries[self.comments], [])

    def test_time_entry_without_comment(self):
        entry = self.api.add_entry(self.logs, value=2, comment=None)
        self.delete("time_entry", entry, in_task=self.task)
        self.run_tool("undo_change")
        (restored,) = self.api.entries[self.logs]
        self.assertEqual(restored["comment"], "(anna, 2026-12-23)")

    def test_first_author_stays(self):
        comment = self.api.add_entry(self.comments, text="Too large")
        for _ in range(2):
            self.delete("comment", comment, in_task=self.task)
            self.run_tool("undo_change")
            (restored,) = self.api.entries[self.comments]
            comment = restored["commentId"]
        self.assertEqual(restored["text"], "(anna, 2026-12-23) Too large")

    def test_mistakes(self):
        log = {"workLogId": 7}
        comment = self.api.add_entry(self.comments, text="1 h", workLog=log)
        with self.assertRaisesRegex(InvalidInputError, "time entry 7"):
            self.delete("comment", comment, in_task=self.task)
        with self.assertRaisesRegex(InvalidInputError, "no comment 999"):
            self.delete("comment", 999, in_task=self.task)
        with self.assertRaisesRegex(InvalidInputError, "in_design_element"):
            self.delete("comment", comment)
        with self.assertRaisesRegex(InvalidInputError, "in_task"):
            self.delete("time_entry", 7)


class CardPictureTest(ToolTest):
    """Chooses which image is on the card of a task."""

    def setUp(self):
        super().setUp()
        self.task = self.api.add_task("Dragon")
        self.api.attach({"name": "a.png", "isImage": True})
        self.api.attach({"name": "b.png", "isImage": True})
        self.api.attach({"name": "c.txt", "isImage": False})

    def picture(self) -> list[str]:
        """Return the name of the picture on the card."""
        entries = self.api.attachments
        return [entry["file"]["name"] for entry in entries if entry["isCardPicture"]]

    def choose(self, name: str) -> str:
        """Choose a picture."""
        return self.run_tool("set_card_picture", task=self.task, attachment=name)

    def test_choose_change_and_undo(self):
        self.choose("a.png")
        self.assertEqual(self.picture(), ["a.png"])
        self.choose("b.png")
        self.assertEqual(self.picture(), ["b.png"])
        self.run_tool("undo_change")
        self.assertEqual(self.picture(), ["a.png"])
        self.choose("")
        self.assertEqual(self.picture(), [])
        self.assertIn("already", self.choose(""))

    def test_only_images(self):
        with self.assertRaises(InvalidInputError):
            self.choose("c.txt")


class UploadTest(ToolTest):
    """Attaches files. Everything in them comes from the AI."""

    def setUp(self):
        super().setUp()
        self.task = self.api.add_task("Dragon")
        self.context.settings.permissions["attachments"] = "write"

    def upload(self, name: str, **content) -> str:
        """Attach a file to the task."""
        return self.run_tool("upload_attachment", task=self.task, name=name, **content)

    def test_upload_and_undo(self):
        self.api.attach({"name": "notes.md"})
        answer = self.upload("notes.md", text="Größe")
        self.assertIn("Attached notes(1).md", answer)
        self.assertEqual(len(self.api.attachments), 2)
        self.run_tool("undo_change")
        self.assertEqual(len(self.api.attachments), 1)
        self.upload("a.png", base64=base64.b64encode(b"\x89PNG").decode())
        self.assertEqual(len(self.api.attachments), 2)

    def test_refused_files(self):
        for name in (
            "page.html",
            "image.svg",
            "game.exe",
            ".md",
            "notes",
            "../notes.md",
            'a"; filename="b.exe.md',
            "a\r\nX-Header: b.md",
            "x" * 200 + ".md",
        ):
            with self.subTest(name), self.assertRaises(InvalidInputError):
                self.upload(name, text="Text")
        for content in ({}, {"text": "a", "base64": "YQ=="}, {"base64": "a%b"}):
            with self.subTest(content), self.assertRaises(InvalidInputError):
                self.upload("notes.md", **content)
        with self.assertRaises(InvalidInputError):
            self.upload("a.png", text="Text")
        self.assertEqual(self.api.attachments, [])

    def test_request(self):
        """This is what arrives at Hack'n'Plan."""
        received = {}

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                size = int(self.headers["Content-Length"])
                received["type"] = self.headers["Content-Type"]
                received["body"] = self.rfile.read(size)
                self.send_response(201)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"{}")

            def log_message(self, *_arguments):
                pass

        with http.server.HTTPServer(("127.0.0.1", 0), Handler) as server:
            threading.Thread(target=server.handle_request, daemon=True).start()
            api = HackNPlanApi(f"http://127.0.0.1:{server.server_port}/v0", "key")
            self.assertEqual(api.upload("/x", "ä.md", "text/markdown", b"Hi\n"), {})
            api.close()
        content_type, _, boundary = received["type"].partition("; boundary=")
        self.assertEqual(content_type, "multipart/form-data")
        self.assertEqual(
            received["body"].decode(),
            f"--{boundary}\r\n"
            'Content-Disposition: form-data; name="file"; filename="ä.md"\r\n'
            "Content-Type: text/markdown\r\n\r\n"
            f"Hi\n\r\n--{boundary}--\r\n",
        )


if __name__ == "__main__":
    unittest.main()
