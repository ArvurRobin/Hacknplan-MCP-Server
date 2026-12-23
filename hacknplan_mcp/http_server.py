"""A small web server that answers one request after the other.

That's enough for one person, and it needs much less memory than a framework. The web
server in front of it (nginx, Apache or Caddy) takes care of the encryption.

systemd keeps the port open and starts this program when somebody connects. After some
quiet minutes the program ends, and systemd waits for the next connection.
"""

from __future__ import annotations

import json
import os
import re
import socket

from hacknplan_mcp.application import Application, log, log_exception
from hacknplan_mcp.http_messages import HttpError, read_body, read_head, send_message
from hacknplan_mcp.protocol import PARSE_ERROR, Reply, failure, handle_message
from hacknplan_mcp.settings import DEFAULT_PORT, DEFAULT_QUIET_MINUTES

try:  # the function behind hmac.compare_digest, which would load 2 MB of OpenSSL
    from _operator import _compare_digest as compare_digest
except ImportError:
    from hmac import compare_digest

ENDPOINT = "/mcp"
MAX_REQUEST_SIZE = 1024 * 1024
REQUEST_TIMEOUT = 20  # seconds
SYSTEMD_SOCKET = 3  # systemd always hands over the open port under this number
ALLOWED_WEBSITES = (
    r"\w+://([^/]+\.)?(claude\.ai|claude\.com|localhost|127\.0\.0\.1)(:\d+)?"
)


def serve(application: Application) -> None:
    """Answer requests until nothing has happened for a while."""
    listener, was_woken_up = _open_port(application)
    while True:
        settings = application.settings
        quiet_minutes = (
            settings.sleep_after_minutes if settings else DEFAULT_QUIET_MINUTES
        )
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
            first_line, headers = read_head(stream)
            body = read_body(stream, headers, MAX_REQUEST_SIZE)
            method, path, _ = first_line
        except (HttpError, ValueError) as error:
            _send_reply(connection, Reply(getattr(error, "status", 400), None))
            # The other side only sees the answer after it has sent everything
            connection.shutdown(socket.SHUT_WR)
            connection.settimeout(2)
            stream.read(2 * MAX_REQUEST_SIZE)
            return

    try:
        application.refresh()
        reply = _refuse(application, method, path, headers)
        reply = reply or _answer(application, headers, body)
    except Exception:  # a mistake in this program must not stop it
        log_exception()
        reply = Reply(500, None)
    _send_reply(connection, reply)


def _answer(application: Application, headers: dict[str, str], body: bytes) -> Reply:
    """Pass a message on to the part that understands it."""
    try:
        data = json.loads(body)
    except (ValueError, RecursionError):
        return Reply(400, failure(None, PARSE_ERROR, "This is not valid JSON."))
    return handle_message(application, headers, data)


def _refuse(
    application: Application, method: str, path: str, headers: dict[str, str]
) -> Reply | None:
    """Return the answer for everybody who isn't Claude, or None if it is Claude."""
    if path.split("?")[0].rstrip("/") != ENDPOINT:
        return Reply(404, None)
    if application.settings is None:
        text = "config.ini needs attention. On the server, run: python3 server.py check"
        return Reply(503, {"error": text})
    if not _has_secret_key(headers, application.settings.secret_key):
        return Reply(401, {"error": "Wrong or missing key."})
    # Only browsers send an origin. This stops other websites from using the server
    origin = headers.get("origin", "")
    if "://" in origin and not re.fullmatch(ALLOWED_WEBSITES, origin):
        return Reply(403, {"error": "This website may not use the server."})
    if method != "POST":
        return Reply(405, None)
    return None


def _has_secret_key(headers: dict[str, str], secret_key: str) -> bool:
    """Check the key without telling through the response time how much of it fits."""
    key = headers.get("authorization") or headers.get("x-api-key") or ""
    if key[:7].lower() == "bearer ":
        key = key[7:]
    return compare_digest(key.strip().encode(), secret_key.encode())


def _send_reply(connection: socket.socket, reply: Reply) -> None:
    """Send an answer."""
    body = b""
    headers = {"Connection": "close"}
    if reply.body is not None:
        text = json.dumps(reply.body, ensure_ascii=False, separators=(",", ":"))
        body = text.encode()
        headers["Content-Type"] = "application/json"
    if reply.status == 401:
        headers["WWW-Authenticate"] = 'Bearer realm="hacknplan"'
    if reply.status == 405:
        headers["Allow"] = "POST"
    headers["Content-Length"] = str(len(body))
    # A text after the status is optional, and nobody reads it
    send_message(connection, f"HTTP/1.1 {reply.status} ", headers, body)
