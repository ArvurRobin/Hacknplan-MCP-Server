"""A small web server that answers one request after the other.

That's enough for one person, and it needs much less memory than a framework. The web
server in front of it (nginx, Apache or Caddy) takes care of the encryption.

systemd keeps the port open and starts this program when somebody connects. After some
quiet minutes the program ends, and systemd waits for the next connection.
"""

from __future__ import annotations

import io
import json
import os
import re
import socket
import time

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
REQUEST_TIMEOUT = 20  # seconds for the whole request, not for each part of it
HANG_UP_TIMEOUT = 0.5  # seconds to wait for the rest of a request that was refused
BLOCK_SIZE = 64 * 1024  # bytes of that rest that are read at once
SYSTEMD_SOCKET = 3  # systemd always hands over the open port under this number
LOCAL_ORIGIN = r"http://([^/]+\.)?(localhost|127\.0\.0\.1)(:\d+)?"


def serve(application: Application) -> None:
    """Answer requests until the AI hasn't needed anything for a while.

    Requests without the key don't count. Otherwise, strangers who try addresses all
    over the internet could keep the server awake and in the memory all day.
    """
    listener, was_woken_up = _open_port(application)
    last_used_at = time.monotonic()
    while True:
        settings = application.settings
        minutes = settings.sleep_after_minutes if settings else DEFAULT_QUIET_MINUTES
        time_left = None  # wait forever
        if was_woken_up and minutes > 0:
            time_left = last_used_at + minutes * 60 - time.monotonic()
        try:
            connection = _next_connection(listener, time_left)
        except socket.timeout:
            log("Nothing to do, going to sleep.")
            return
        except OSError:
            continue  # the other side hung up before it got an answer
        with connection:
            try:
                if _handle_connection(application, connection):
                    last_used_at = time.monotonic()
            except OSError as error:
                log(f"Lost a connection: {error or type(error).__name__}")


def _next_connection(listener: socket.socket, time_left: float | None) -> socket.socket:
    """Wait until somebody connects, or raise socket.timeout when the time is up."""
    if time_left is not None and time_left <= 0:
        raise socket.timeout
    listener.settimeout(time_left)
    connection, _ = listener.accept()
    return connection


def _open_port(application: Application) -> tuple[socket.socket, bool]:
    """Return the port and whether systemd has opened it."""
    if os.environ.get("LISTEN_PID") == str(os.getpid()):
        return socket.socket(fileno=SYSTEMD_SOCKET), True
    port = application.settings.port if application.settings else DEFAULT_PORT
    listener = socket.create_server(("127.0.0.1", port))
    log(f"Listening on port {port}. Without systemd there is no sleep mode.")
    return listener, False


class _TimedReader(io.RawIOBase):
    """Reads from a connection until the time is up.

    The time limit of a socket starts again with every byte that arrives. Somebody who
    sends one byte every few seconds could block the server for hours.
    """

    def __init__(self, connection: socket.socket, seconds: float) -> None:
        """Start the clock."""
        self._connection = connection
        self.allow(seconds)

    def allow(self, seconds: float) -> None:
        """Start the clock again with another limit."""
        self._deadline = time.monotonic() + seconds

    def readable(self) -> bool:
        """Tell BufferedReader that it can read from here."""
        return True

    def readinto(self, buffer: memoryview) -> int:  # type: ignore[override]
        """Fill the buffer with what arrives next. BufferedReader calls this."""
        remaining = self._deadline - time.monotonic()
        if remaining <= 0:
            raise socket.timeout("the request took too long")
        self._connection.settimeout(remaining)
        return self._connection.recv_into(buffer)


def _handle_connection(application: Application, connection: socket.socket) -> bool:
    """Read a request and answer it. Return whether it was a request from the AI.

    The key is checked before the content is read. Otherwise, strangers could keep the
    server busy with a content that arrives slowly.
    """
    reader = _TimedReader(connection, REQUEST_TIMEOUT)
    stream: io.BufferedReader = io.BufferedReader(reader)
    is_complete = False
    try:
        method, path, headers = _read_request_head(stream)
        application.refresh()
        reply = _refuse(application, method, path, headers)
        if reply is None:
            body = read_body(stream, headers, MAX_REQUEST_SIZE)
            is_complete = True
            reply = _answer(application, headers, body)
        elif reply.status == 401:
            _log_wrong_key(headers)
    except HttpError as error:
        reply = Reply(error.status, None)
    except OSError:  # nobody is there any more, or it took too long
        raise
    except Exception:  # a mistake in this program must not stop it
        log_exception()
        reply = Reply(500, None)

    connection.settimeout(REQUEST_TIMEOUT)
    _send_reply(connection, reply)
    if not is_complete:
        # Hanging up now could destroy the answer while the other side is still sending
        connection.shutdown(socket.SHUT_WR)
        reader.allow(HANG_UP_TIMEOUT)
        _ignore_rest(stream)
    return is_complete


def _read_request_head(stream: io.BufferedReader) -> tuple[str, str, dict[str, str]]:
    """Return the method, the path and the headers of a request."""
    first_line, headers = read_head(stream)
    if len(first_line) != 3:
        raise HttpError("the request isn't HTTP")
    method, path, _version = first_line
    return method, path, headers


def _ignore_rest(stream: io.BufferedReader) -> None:
    """Read what is still arriving, but not endlessly, and forget it immediately."""
    block = bytearray(BLOCK_SIZE)
    try:
        for _ in range(2 * MAX_REQUEST_SIZE // BLOCK_SIZE):
            if stream.readinto(block) < BLOCK_SIZE:
                return  # that was all
    except OSError:
        return  # the other side has hung up, or the time is up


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


def _log_wrong_key(headers: dict[str, str]) -> None:
    """Write down who was refused. Only the web server in front knows the address."""
    has_key = headers.get("authorization") or headers.get("x-api-key")
    # The web server adds the address at the end. What comes before it can be made up
    address = headers.get("x-forwarded-for", "").rpartition(",")[2].strip()
    if not re.fullmatch(r"[0-9A-Fa-f.:]{2,45}", address):
        address = "an unknown address"
    log(f"Refused {address}: {'wrong key' if has_key else 'no key'}")


def _send_reply(connection: socket.socket, reply: Reply) -> None:
    """Send an answer."""
    body = b""
    headers = {"Connection": "close"}
    if reply.body is not None:
        body = json.dumps(
            reply.body, ensure_ascii=False, separators=(",", ":")
        ).encode()
        headers["Content-Type"] = "application/json"
    if reply.status == 401:
        headers["WWW-Authenticate"] = 'Bearer realm="hacknplan"'
    if reply.status == 405:
        headers["Allow"] = "POST"
    headers["Content-Length"] = str(len(body))
    # A text after the status is optional, and nobody reads it
    send_message(connection, f"HTTP/1.1 {reply.status} ", headers, body)
