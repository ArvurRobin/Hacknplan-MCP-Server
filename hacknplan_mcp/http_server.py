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
from io import BufferedReader

from hacknplan_mcp.application import Application, log, log_exception
from hacknplan_mcp.http_messages import HttpError, read_body, read_head, send_message
from hacknplan_mcp.protocol import PARSE_ERROR, Reply, failure, handle_message
from hacknplan_mcp.settings import DEFAULT_PORT, DEFAULT_QUIET_MINUTES

try:  # the function behind hmac.compare_digest, which would load 2 MB of OpenSSL
    from _operator import _compare_digest as compare_digest
except ImportError:
    from hmac import compare_digest

ENDPOINT = "/mcp"  # the path in the address that the AI knows
MAX_REQUEST_SIZE = 1024 * 1024  # bytes
REQUEST_TIMEOUT = 20  # seconds
SYSTEMD_SOCKET = 3  # systemd always hands over the open port under this number
LOCAL_ORIGIN = r"http://([^/]+\.)?(localhost|127\.0\.0\.1)(:\d+)?"


def serve(application: Application) -> None:
    """Answer requests until nothing has happened for a while."""
    listener, was_woken_up = _open_port(application)
    while True:
        settings = application.settings
        minutes = settings.sleep_after_minutes if settings else DEFAULT_QUIET_MINUTES
        can_sleep = was_woken_up and minutes > 0
        listener.settimeout(minutes * 60 if can_sleep else None)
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
            method, path, headers, body = _read_request(stream)
        except HttpError as error:
            _send_reply(connection, Reply(error.status, None))
            # The other side only sees the answer after it has sent everything
            connection.shutdown(socket.SHUT_WR)
            connection.settimeout(2)
            stream.read(2 * MAX_REQUEST_SIZE)
            return

    try:
        application.refresh()
        reply = _refuse(application, method, path, headers)
        if reply is None:
            reply = _answer(application, headers, body)
    except Exception:  # a mistake in this program must not stop it
        log_exception()
        reply = Reply(500, None)
    _send_reply(connection, reply)


def _read_request(stream: BufferedReader) -> tuple[str, str, dict[str, str], bytes]:
    """Return the method, the path, the headers and the content of a request."""
    first_line, headers = read_head(stream)
    if len(first_line) != 3:
        raise HttpError("the request isn't HTTP")
    method, path, _version = first_line
    return method, path, headers, read_body(stream, headers, MAX_REQUEST_SIZE)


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
    """Return the answer for everybody who isn't the AI, or None if it is the AI."""
    if path.split("?")[0].rstrip("/") != ENDPOINT:
        return Reply(404, None)
    if application.settings is None:
        text = "config.ini needs attention. On the server, run: python3 server.py check"
        return Reply(503, {"error": text})
    if not _has_secret_key(headers, application.settings.secret_key):
        return Reply(401, {"error": "Wrong or missing key."})
    # The key already keeps strangers out, so any AI may come in. But browsers can be
    # tricked into calling a server in their own network by a website without encryption
    origin = headers.get("origin", "")
    if origin.startswith("http://") and not re.fullmatch(LOCAL_ORIGIN, origin):
        return Reply(403, {"error": "Websites without https may not use the server."})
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
