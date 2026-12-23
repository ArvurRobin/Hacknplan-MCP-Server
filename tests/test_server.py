"""Starts the real server and opens attachments through it, the way the AI does."""

from __future__ import annotations

import http.server
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request

from tests.documents import excel, paragraph, word

FOLDER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SECRET_KEY = "only-for-tests-" + "x" * 20
FILES = {
    "design.docx": word(paragraph("The dragon sleeps")),
    "bomb.xlsx": excel('<row><c r="ZZZZZZ1"><v>1</v></c></row>'),
    "notes.txt": b"Plain text",
}
CONFIG = """\
[hacknplan]
api_key = test
api_url = http://127.0.0.1:{api_port}/v0
[access]
secret_key = {secret_key}
[server]
port = {port}
"""


class FakeHackNPlan(http.server.BaseHTTPRequestHandler):
    """Answers the few requests that are needed to open an attachment."""

    def do_GET(self):  # noqa: N802 (the name is given by Python)
        path = self.path.split("?")[0]
        name = path.rpartition("/")[2]
        attachments = [
            {"attachmentId": number, "file": {"name": file, "url": f"/files/{file}"}}
            for number, file in enumerate(FILES, start=1)
        ]
        answers = {
            "/v0/projects": [{"id": 1, "name": "Test"}],
            "/v0/projects/1/workitems/5": {"workItemId": 5, "title": "Dragon"},
            "/v0/projects/1/workitems/5/attachments": attachments,
        }
        body = FILES.get(name) or json.dumps(answers.get(path)).encode()
        self.send_response(200 if name in FILES or path in answers else 404)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_arguments):
        """Keep the output of the tests short."""


def free_port() -> int:
    """Find a port that nobody uses."""
    with socket.create_server(("127.0.0.1", 0)) as listener:
        return listener.getsockname()[1]


class ServerTest(unittest.TestCase):
    """The way of a request: secret key, MCP message, tool, answer."""

    @classmethod
    def setUpClass(cls):
        cls.api = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeHackNPlan)
        threading.Thread(target=cls.api.serve_forever, daemon=True).start()
        cls.folder = tempfile.TemporaryDirectory()
        config_file = os.path.join(cls.folder.name, "config.ini")
        cls.port = free_port()
        with open(config_file, "w", encoding="utf-8") as file:
            file.write(
                CONFIG.format(
                    api_port=cls.api.server_port, port=cls.port, secret_key=SECRET_KEY
                )
            )
        environment = {
            **os.environ,
            "HACKNPLAN_MCP_CONFIG": config_file,
            "STATE_DIRECTORY": cls.folder.name,
        }
        cls.server = subprocess.Popen(
            [sys.executable, "-s", "-S", os.path.join(FOLDER, "server.py")],
            env=environment,
            cwd="/",
            stdout=subprocess.DEVNULL,
        )
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", cls.port)).close()
                return
            except OSError:
                time.sleep(0.1)
        raise RuntimeError("The server doesn't start.")

    @classmethod
    def tearDownClass(cls):
        cls.server.terminate()
        cls.server.wait()
        cls.api.shutdown()
        cls.api.server_close()
        cls.folder.cleanup()

    def send(self, method: str, params: dict, key: str = SECRET_KEY) -> dict:
        """Send an MCP message and return the result."""
        message = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/mcp",
            json.dumps(message).encode(),
            {"Authorization": f"Bearer {key}"},
        )
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(request, timeout=30) as response:
            return json.load(response)["result"]

    def open_attachment(self, name: str) -> tuple[str, bool]:
        """Open a file with the tool. Return the text and whether it's an error."""
        arguments = {"task": 5, "attachment": name}
        params = {"name": "read_attachment", "arguments": arguments}
        result = self.send("tools/call", params)
        return result["content"][0]["text"], result["isError"]

    def test_wrong_key_is_refused(self):
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.send("ping", {}, key="wrong")
        self.assertEqual(caught.exception.code, 401)
        caught.exception.close()

    def test_version_and_tools(self):
        info = self.send("initialize", {"protocolVersion": "2025-11-25"})
        self.assertEqual(info["serverInfo"]["version"], "1.5.0")
        names = [tool["name"] for tool in self.send("tools/list", {})["tools"]]
        self.assertIn("read_attachment", names)

    def test_documents(self):
        text, is_error = self.open_attachment("design.docx")
        self.assertIn("The dragon sleeps", text)
        self.assertFalse(is_error)
        text, is_error = self.open_attachment("notes.txt")
        self.assertIn("Plain text", text)
        self.assertFalse(is_error)

    def test_harmful_document_is_explained_and_the_server_survives(self):
        text, is_error = self.open_attachment("bomb.xlsx")
        self.assertIn("damaged", text)
        self.assertTrue(is_error)
        self.assertEqual(self.send("ping", {}), {})


if __name__ == "__main__":
    unittest.main()
