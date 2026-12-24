"""Tests for what keeps the server small: it sleeps, and it doesn't read needlessly."""

from __future__ import annotations

import os
import socket
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from hacknplan_mcp import http_server, undo_log
from hacknplan_mcp.file_reader import BLOCK_SIZE, read_text
from hacknplan_mcp.undo_log import UndoLog

KEY = "only-for-tests-" + "x" * 20
PING = b'{"jsonrpc": "2.0", "id": 1, "method": "ping"}'
TRICKY_TEXT = 'Changed "a", "steps": [{"x": 1}]} \\'


class SleepTest(unittest.TestCase):
    """The server goes to sleep when the AI doesn't need it any more."""

    def time_awake(self, key: str, calls: int) -> float:
        """Call the server every 0.1 s. It may sleep after 0.6 s without the AI."""
        settings = SimpleNamespace(secret_key=KEY, sleep_after_minutes=0.01)
        application = SimpleNamespace(settings=settings, refresh=lambda: None)
        listener = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(listener.close)
        request = (
            f"POST /mcp HTTP/1.1\r\nX-API-Key: {key}\r\nContent-Length: {len(PING)}"
        ).encode()

        def call() -> None:
            for _ in range(calls):
                with socket.create_connection(listener.getsockname(), 5) as connection:
                    connection.sendall(request + b"\r\n\r\n" + PING)
                    connection.settimeout(0.1)
                    try:
                        connection.recv(1000)
                    except OSError:
                        return  # it sleeps
                time.sleep(0.1)

        thread = threading.Thread(target=call)
        started_at = time.monotonic()
        with mock.patch.object(
            http_server, "_open_port", lambda _: (listener, True)
        ), mock.patch.object(http_server, "log"):
            thread.start()
            http_server.serve(application)
        duration = time.monotonic() - started_at
        thread.join()
        return duration

    def test_ai_keeps_the_server_awake(self):
        self.assertGreater(self.time_awake(KEY, 12), 1.5)

    def test_strangers_do_not_keep_the_server_awake(self):
        self.assertLess(self.time_awake("wrong", 30), 1.5)


class UndoLogTest(unittest.TestCase):
    """The steps of a change are only read when they are needed."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patch = mock.patch.object(undo_log, "DATA_FOLDER", folder.name)
        patch.start()
        self.addCleanup(patch.stop)
        self.path = os.path.join(folder.name, "changes.jsonl")
        self.log = UndoLog(remembered_changes=2)
        self.steps = ({"set": "task", "old": {"title": TRICKY_TEXT}},)

    def add(self, number: int, text: str = TRICKY_TEXT, steps: tuple = ()) -> None:
        self.log.add_entry(number, 1, "task 5", text, steps or self.steps)

    def test_steps_come_late(self):
        self.add(1)
        self.add(2)
        self.add(2, "second entry")
        self.log.mark_undone(1)
        first, second = self.log.read_changes()
        self.assertTrue(first.is_undone)
        self.assertFalse(second.is_undone)
        self.assertEqual(second.entries[0]["text"], TRICKY_TEXT)
        self.assertEqual([entry["steps"] for entry in second.entries], [[], []])

        entries = self.log.read_entries(2)
        self.assertEqual([entry["steps"] for entry in entries], [[*self.steps]] * 2)
        self.assertEqual(len(self.log.read_entries(1)), 1)
        self.assertEqual(self.log.read_entries(3), [])

    def test_change_without_steps(self):
        self.log.add_entry(1, 1, "member a@b.de", "Invited", ())
        self.assertEqual(self.log.read_changes()[0].entries[0]["text"], "Invited")
        self.assertEqual(self.log.read_entries(1)[0]["steps"], [])

    def test_torn_off_line_is_ignored(self):
        """Wherever a power cut hits, the complete lines before it still count."""
        self.add(1)
        size = os.path.getsize(self.path)
        self.add(2)
        with open(self.path, "rb") as file:
            complete = file.read()
        for end in range(size + 1, len(complete) - 2):
            with open(self.path, "wb") as file:
                file.write(complete[:end])
            self.assertEqual([c.number for c in self.log.read_changes()], [1], end)
            self.assertEqual(self.log.read_entries(2), [], end)

    def test_shortening_keeps_complete_lines(self):
        for number in range(1, 60):
            self.add(number)
        self.log.prepare()
        self.assertEqual([c.number for c in self.log.read_changes()], [58, 59])
        self.assertEqual(self.log.read_entries(59)[0]["steps"], [*self.steps])
        self.assertEqual(self.log.next_number(), 60)


class BinaryFileTest(unittest.TestCase):
    """Files are looked at block by block."""

    def test_binary_byte_in_any_block(self):
        text = b"x" * (2 * BLOCK_SIZE)
        self.assertEqual(read_text(text), text.decode())
        self.assertEqual(read_text(b""), "")
        for position in (0, BLOCK_SIZE - 1, BLOCK_SIZE, len(text) - 1):
            data = bytearray(text)
            data[position] = 0
            self.assertIsNone(read_text(bytes(data)), position)


if __name__ == "__main__":
    unittest.main()
