"""Tests for reading HTTP, with a server that sends exactly what a test wants."""

import contextlib
import io
import socket
import threading
import time
import unittest
from unittest import mock

from hacknplan_mcp.api_client import HackNPlanApi
from hacknplan_mcp.errors import ApiError
from hacknplan_mcp.http_messages import HttpError, TooLargeError, read_body, read_head
from hacknplan_mcp.http_server import _TimedReader

OK = b"HTTP/1.1 200 OK\r\n"


class ScriptedServer:
    """Every connection gets a list of prepared answers, one for each request."""

    def __init__(self, *connections):
        self.requests = []
        self._connections = connections
        self._listener = socket.create_server(("127.0.0.1", 0))
        self.port = self._listener.getsockname()[1]
        self._thread = threading.Thread(target=self._serve, daemon=True)

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *_details):
        self._thread.join(5)
        self._listener.close()

    def _serve(self):
        for number, answers in enumerate(self._connections, start=1):
            connection, _ = self._listener.accept()
            with connection, connection.makefile("rb") as stream:
                for answer in answers:
                    first_line, headers = read_head(stream)
                    body = read_body(stream, headers, 1000)
                    self.requests.append((number, " ".join(first_line), headers, body))
                    connection.sendall(answer)


class AnswerTest(unittest.TestCase):
    """The client understands every kind of answer that HTTP allows."""

    def exchange(self, *connections, requests=1, method="POST"):
        """Send some requests and return the answers and what the server has seen."""
        with ScriptedServer(*connections) as server:
            api = HackNPlanApi(f"http://127.0.0.1:{server.port}/v0", "key")
            try:
                answers = [api.request(method, "/x", 1) for _ in range(requests)]
            finally:
                api.close()
        return answers, server.requests

    def test_request(self):
        """The request has everything that a server needs."""
        answer = OK + b"Content-Length: 1\r\n\r\n7"
        answers, [(_, first_line, headers, body)] = self.exchange([answer])
        self.assertEqual(answers, [7])
        self.assertEqual(first_line, "POST /v0/x HTTP/1.1")
        self.assertRegex(headers["host"], r"^127\.0\.0\.1:\d+$")
        self.assertEqual(headers["authorization"], "ApiKey key")
        self.assertEqual(body, b"1")

    def test_kinds_of_content(self):
        """The end of the content can be marked in three ways."""
        chunks = b"3;note=x\r\n[1,\r\n2\r\n2]\r\n0\r\nTrailer: x\r\n\r\n"
        examples = {
            "length": OK + b"content-length: 5\r\n\r\n[1,2]",
            "chunks": OK + b"Transfer-Encoding: Chunked\r\n\r\n" + chunks,
            "until the end": OK + b"\r\n[1,2]",
            "after a note": b"HTTP/1.1 100 Continue\r\n\r\n" + OK + b"\r\n[1,2]",
        }
        for name, answer in examples.items():
            with self.subTest(name):
                self.assertEqual(self.exchange([answer])[0], [[1, 2]])

    def test_connection_is_used_again(self):
        """Several requests share a connection as long as the server allows it."""
        empty = b"HTTP/1.1 204 No Content\r\n"
        chunks = OK + b"Transfer-Encoding: chunked\r\n\r\n1\r\n7\r\n0\r\n\r\n"
        _, seen = self.exchange([empty + b"\r\n", chunks, empty + b"\r\n"], requests=3)
        self.assertEqual([request[0] for request in seen], [1, 1, 1])

        for last_answer in (
            empty + b"Connection: Close\r\n\r\n",
            OK + b"Connection: close\r\nContent-Length: 1\r\n\r\n7",
            b"HTTP/1.0 200 OK\r\nContent-Length: 1\r\n\r\n7",
            OK + b"\r\n7",
        ):
            with self.subTest(last_answer):
                _, seen = self.exchange([last_answer], [last_answer], requests=2)
                self.assertEqual([request[0] for request in seen], [1, 2])

    def test_server_hangs_up_while_waiting(self):
        """If the server has closed the connection, a change still arrives."""
        answer = OK + b"Content-Length: 1\r\n\r\n7"
        with ScriptedServer([answer], [answer]) as server:
            api = HackNPlanApi(f"http://127.0.0.1:{server.port}", "key")
            self.assertEqual(api.post("/x", 1), 7)
            time.sleep(0.1)
            self.assertEqual(api.post("/x", 2), 7)
            api.close()
        self.assertEqual([request[0] for request in server.requests], [1, 2])

    def test_broken_answers(self):
        """A broken answer is an error, and a change is never sent twice."""
        for answer in (
            b"",
            b"SSH-2.0\r\n\r\n",
            b"HTTP/1.1 200 OK\r\nContent-",
            OK + b"Content-Length: 9\r\n\r\n[1,2]",
            OK + b"Content-Length: -5\r\n\r\n[1,2]",
            OK + b"Transfer-Encoding: chunked\r\n\r\n5\r\n[1,2]",
            OK + b"Transfer-Encoding: chunked\r\n\r\nx\r\n[1,2]",
        ):
            with self.subTest(answer), self.assertRaisesRegex(ApiError, "may or may"):
                self.exchange([answer])

    def test_download_limit(self):
        """A file that is too large is refused, however it arrives."""
        for answer in (
            OK + b"Content-Length: 5\r\n\r\n12345",
            OK + b"Transfer-Encoding: chunked\r\n\r\n3\r\n123\r\n2\r\n45\r\n0\r\n\r\n",
            OK + b"\r\n12345",
        ):
            for limit in (4, 5):
                with self.subTest(answer, limit=limit), ScriptedServer(
                    [answer]
                ) as server:
                    api = HackNPlanApi(f"http://127.0.0.1:{server.port}", "key")
                    if limit == 5:
                        self.assertEqual(api.download("/file", limit), b"12345")
                    else:
                        with self.assertRaisesRegex(ApiError, "too large"):
                            api.download("/file", limit)


class RateLimitTest(unittest.TestCase):
    """Hack'n'Plan allows five requests per second."""

    def test_rate_limit(self):
        """The first five go out at once, and there are never six within a second."""
        now = 1000.0
        sent_at = []

        def sleep(seconds):
            nonlocal now
            now += seconds

        def exchange(*_arguments):
            nonlocal now
            sent_at.append(now)
            now += 0.01
            return 200, {}, b""

        api = HackNPlanApi("http://127.0.0.1", "key")
        with mock.patch.multiple(
            "hacknplan_mcp.api_client.time", sleep=sleep, monotonic=lambda: now
        ), mock.patch("hacknplan_mcp.api_client.HttpConnection") as connection:
            connection.return_value.exchange = exchange
            for _ in range(23):
                api.get("/x")
        self.assertLess(sent_at[4] - sent_at[0], 0.1)
        for first, sixth in zip(sent_at, sent_at[5:]):
            self.assertGreater(sixth - first, 1.0)


class TimeLimitTest(unittest.TestCase):
    """The time limit counts for the whole request."""

    def test_slow_request(self):
        """Every single byte arrives in time, but all of them together don't."""
        server, client = socket.socketpair()
        with server, client:

            def send_slowly():
                with contextlib.suppress(OSError):
                    for _ in range(40):
                        client.sendall(b"x")
                        time.sleep(0.05)

            thread = threading.Thread(target=send_slowly)
            thread.start()
            started_at = time.monotonic()
            with self.assertRaises(socket.timeout):
                io.BufferedReader(_TimedReader(server, 0.4)).read(1000)
            self.assertLess(time.monotonic() - started_at, 1.5)
            server.close()
            thread.join()


class LimitTest(unittest.TestCase):
    """Nobody can fill the memory with a request."""

    def test_limits(self):
        """Too many headers, endless lines and large contents are refused."""
        many_headers = b"GET / HTTP/1.1\r\n" + b"a: b\r\n" * 200 + b"\r\n"
        for data in (many_headers, b"GET /" + b"x" * 100_000):
            with self.assertRaises(HttpError):
                read_head(io.BytesIO(data))
        with self.assertRaises(TooLargeError):
            read_body(io.BytesIO(b"x" * 20), {"content-length": "20"}, 10)


if __name__ == "__main__":
    unittest.main()
