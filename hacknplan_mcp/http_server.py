"""A small web server that answers one request after the other.

That's enough for one person, and it needs much less memory than a framework. The web
server in front of it (nginx, Apache or Caddy) takes care of the encryption.

systemd keeps the port open and starts this program when somebody connects. After some
quiet minutes the program ends, and systemd waits for the next connection.
"""

from __future__ import annotations

import hmac
import http.client
import json
import os
import re
import socket
import urllib.parse
from collections import namedtuple
from io import BufferedReader

from hacknplan_mcp.application import Application
from hacknplan_mcp.log import log, log_exception
from hacknplan_mcp.protocol import PARSE_ERROR, Reply, failure, handle_message
from hacknplan_mcp.settings import DEFAULT_PORT

ENDPOINT = "/mcp"
MAX_LINE_LENGTH = 8192
MAX_REQUEST_SIZE = 1024 * 1024
REQUEST_TIMEOUT = 20  # seconds
SYSTEMD_SOCKET = 3  # systemd always hands over the open port under this number
ALLOWED_WEBSITES = re.compile(r"(^|\.)(claude\.ai|claude\.com|localhost|127\.0\.0\.1)$")

Request = namedtuple("Request", "method path headers body")


class BadRequestError(Exception):
    """The request isn't valid HTTP, or it's too large."""

    def __init__(self, status: int) -> None:
        """Remember the HTTP status for the answer."""
        super().__init__(status)
        self.status = status


def serve(application: Application) -> None:
    """Answer requests until nothing has happened for a while."""
    listener, was_woken_up = _open_port(application)
    while True:
        settings = application.settings
        quiet_minutes = settings.sleep_after_minutes if settings else 10
        can_sleep = was_woken_up and quiet_minutes > 0
        listener.settimeout(quiet_minutes * 60 if can_sleep else None)
        try:
            connection, _ = listener.accept()
        except socket.timeout:
            log("Nothing to do, going to sleep.")
            return
        except OSError:
            continue  # the other side hung up before it got an answer
        with connection:
            try:
                _handle_connection(application, connection)
            except OSError as error:
                log(f"Lost a connection: {error or type(error).__name__}")


def _open_port(application: Application) -> tuple[socket.socket, bool]:
    """Return the port and whether systemd has opened it."""
    if os.environ.get("LISTEN_PID") == str(os.getpid()):
        return socket.socket(fileno=SYSTEMD_SOCKET), True
    port = application.settings.port if application.settings else DEFAULT_PORT
    listener = socket.create_server(("127.0.0.1", port))
    log(f"Listening on port {port}. Without systemd there is no sleep mode.")
    return listener, False


def _handle_connection(application: Application, connection: socket.socket) -> None:
    """Read a request and answer it."""
    connection.settimeout(REQUEST_TIMEOUT)
    with connection.makefile("rb") as stream:
        try:
            request = _read_request(stream)
        except BadRequestError as error:
            _send_reply(connection, Reply(error.status, None))
            # The other side only sees the answer after it has sent everything
            connection.shutdown(socket.SHUT_WR)
            connection.settimeout(2)
            stream.read(2 * MAX_REQUEST_SIZE)
            return

    try:
        application.refresh()
        reply = _answer(application, request)
    except Exception:  # a mistake in this program must not stop it
        log_exception()
        reply = Reply(500, None)
    _send_reply(connection, reply)


def _read_request(stream: BufferedReader) -> Request:
    """Read a request from the connection."""
    line = stream.readline(MAX_LINE_LENGTH + 1)
    words = line.split()
    if len(line) > MAX_LINE_LENGTH or len(words) != 3:
        raise BadRequestError(400)
    try:
        headers = http.client.parse_headers(stream)
        body = _read_body(stream, headers)
    except (ValueError, http.client.HTTPException):
        raise BadRequestError(400) from None
    method, path = words[0].decode("latin-1"), words[1].decode("latin-1")
    return Request(method, path, headers, body)


def _read_body(stream: BufferedReader, headers: http.client.HTTPMessage) -> bytes:
    """Read the content of a request."""
    if "chunked" in (headers.get("Transfer-Encoding") or "").lower():
        return _read_chunks(stream)
    size = int(headers.get("Content-Length") or 0)
    if not 0 <= size <= MAX_REQUEST_SIZE:
        raise BadRequestError(413)
    body = stream.read(size)
    if len(body) < size:
        raise BadRequestError(400)
    return body


def _read_chunks(stream: BufferedReader) -> bytes:
    """Read a content that arrives in pieces. Each piece starts with its size."""
    body = b""
    while True:
        size = int(stream.readline(100).split(b";")[0], 16)
        if size == 0:
            return body
        if size < 0 or len(body) + size > MAX_REQUEST_SIZE:
            raise BadRequestError(413)
        body += stream.read(size)
        stream.readline(3)  # the line break after each piece


def _answer(application: Application, request: Request) -> Reply:
    """Pass a message on, if the sender may get in."""
    refusal = _refuse(application, request)
    if refusal:
        return refusal
    try:
        data = json.loads(request.body)
    except (ValueError, RecursionError):
        return Reply(400, failure(None, PARSE_ERROR, "This is not valid JSON."))
    return handle_message(application, request.headers, data)


def _refuse(application: Application, request: Request) -> Reply | None:
    """Return the answer for everybody who isn't Claude, or None if it is Claude."""
    if request.path.split("?")[0].rstrip("/") != ENDPOINT:
        return Reply(404, None)
    if application.settings is None:
        text = "config.ini needs attention. On the server, run: python3 server.py check"
        return Reply(503, {"error": text})
    if not _has_secret_key(request, application.settings.secret_key):
        return Reply(401, {"error": "Wrong or missing key."})
    # Only browsers send an origin. This stops other websites from using the server
    website = urllib.parse.urlsplit(request.headers.get("Origin") or "").hostname
    if website and not ALLOWED_WEBSITES.search(website):
        return Reply(403, {"error": "This website may not use the server."})
    if request.method != "POST":
        return Reply(405, None)
    return None


def _has_secret_key(request: Request, secret_key: str) -> bool:
    """Check the key without telling through the response time how much of it fits."""
    headers = request.headers
    key = headers.get("Authorization") or headers.get("X-Api-Key") or ""
    if key[:7].lower() == "bearer ":
        key = key[7:]
    return hmac.compare_digest(key.strip().encode(), secret_key.encode())


def _send_reply(connection: socket.socket, reply: Reply) -> None:
    """Send an answer."""
    body = b""
    if reply.body is not None:
        text = json.dumps(reply.body, ensure_ascii=False, separators=(",", ":"))
        body = text.encode()
    lines = [
        f"HTTP/1.1 {reply.status} {http.client.responses[reply.status]}",
        f"Content-Length: {len(body)}",
        "Connection: close",
    ]
    if body:
        lines.append("Content-Type: application/json")
    if reply.status == 401:
        lines.append('WWW-Authenticate: Bearer realm="hacknplan"')
    if reply.status == 405:
        lines.append("Allow: POST")
    head = "\r\n".join([*lines, "", ""]).encode()
    connection.sendall(head + body)
