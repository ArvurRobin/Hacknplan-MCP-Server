"""Reads and sends HTTP messages: requests from Claude and answers from Hack'n'Plan.

Python's own http.client could do this too, but it also loads everything that is needed
for emails. That would take 2 MB more memory and make every start slower.
"""

from __future__ import annotations

import functools
import os
import select
import socket
from io import BufferedReader

MAX_LINE_LENGTH = 65536
MAX_HEADERS = 100
TIMEOUT = 30  # seconds


class HttpError(OSError):
    """The other side hung up too early or doesn't follow the rules of HTTP."""

    status = 400  # what this server answers if the mistake was in a request


class TooLargeError(HttpError):
    """The content is larger than allowed."""

    status = 413


class HttpConnection:
    """A connection to another server that can be used for several requests."""

    def __init__(self, scheme: str, host: str) -> None:
        """Connect to a host like 'example.com' or 'localhost:8080'."""
        name, _, port = host.partition(":")
        is_encrypted = scheme == "https"
        address = (name, int(port or (443 if is_encrypted else 80)))
        self._host = host
        self._socket = socket.create_connection(address, TIMEOUT)
        if is_encrypted:
            context = _tls_context()
            self._socket = context.wrap_socket(self._socket, server_hostname=name)
        self._stream = self._socket.makefile("rb")
        self._is_open = True

    def exchange(
        self, method: str, path: str, headers: dict, body: bytes | None, max_size: int
    ) -> tuple[int, dict[str, str], bytes]:
        """Send a request. Return the status, the headers and the content."""
        headers = {"Host": self._host, "Accept-Encoding": "identity", **headers}
        if body or method in ("POST", "PUT", "PATCH"):
            headers["Content-Length"] = len(body or b"")
        send_message(self._socket, f"{method} {path} HTTP/1.1", headers, body or b"")

        status = 100
        while 100 <= status < 200:  # these only announce the real answer
            first_line, answer_headers = read_head(self._stream)
            if len(first_line) < 2 or not first_line[1].isdigit():
                raise HttpError("the answer isn't HTTP")
            status = int(first_line[1])

        connection_header = answer_headers.get("connection", "").lower()
        # Old servers (HTTP/1.0) hang up after every answer
        stays_open = first_line[0] == "HTTP/1.1" and "close" not in connection_header
        if status in (204, 304):  # these never have a content
            content = b""
        elif answer_headers.keys() & {"content-length", "transfer-encoding"}:
            content = read_body(self._stream, answer_headers, max_size)
        else:  # it ends when the other side hangs up
            stays_open = False
            content = self._stream.read(max_size + 1)
            if len(content) > max_size:
                raise TooLargeError("the content is too large")
        if not stays_open:
            self.close()
        return status, answer_headers, content

    def is_usable(self) -> bool:
        """Return whether another request can be sent.

        Nothing should arrive without a request. If something does, the other side is
        hanging up.
        """
        if not self._is_open:
            return False
        has_news, _, _ = select.select([self._socket], [], [], 0)
        return not has_news

    def close(self) -> None:
        """Hang up."""
        self._is_open = False
        self._stream.close()
        self._socket.close()


@functools.lru_cache
def _tls_context():
    """Prepare the encryption. This takes several MB, so it waits until it's needed.

    Linux has a folder with about 150 certificates. If OpenSSL may look into it by
    itself, it only reads the one that it needs, instead of all of them.
    """
    import ssl

    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)  # this checks who answers
    folder = ssl.get_default_verify_paths().capath
    if folder and any(name.endswith(".0") for name in os.listdir(folder)):
        context.load_verify_locations(capath=folder)
    else:  # some systems only have one large file
        context.load_default_certs()
    return context


def send_message(
    connection: socket.socket, first_line: str, headers: dict, body: bytes
) -> None:
    """Send a request or an answer."""
    lines = [first_line, *(f"{name}: {value}" for name, value in headers.items())]
    connection.sendall("\r\n".join([*lines, "", ""]).encode("latin-1") + body)


def read_head(stream: BufferedReader) -> tuple[list[str], dict[str, str]]:
    """Return the words of the first line and the headers, their names in lower case."""
    first_line = _read_line(stream).split(None, 2)
    headers: dict[str, str] = {}
    for _ in range(MAX_HEADERS):
        line = _read_line(stream)
        if not line:
            return first_line, headers
        name, _, value = line.partition(":")
        headers.setdefault(name.strip().lower(), value.strip())
    raise HttpError("too many headers")


def read_body(stream: BufferedReader, headers: dict[str, str], max_size: int) -> bytes:
    """Read the content of a message. Its size is in the headers or in every chunk."""
    if "chunked" not in headers.get("transfer-encoding", "").lower():
        return _read_exactly(stream, headers.get("content-length") or "0", 10, max_size)
    body = bytearray()
    while True:
        size = _read_line(stream).partition(";")[0]
        chunk = _read_exactly(stream, size, 16, max_size - len(body))
        if not chunk:
            break
        body += chunk
        _read_line(stream)  # the line break after each chunk
    while _read_line(stream):  # more headers may follow, up to an empty line
        pass
    return bytes(body)


def _read_exactly(
    stream: BufferedReader, size_text: str, base: int, max_size: int
) -> bytes:
    """Read as many bytes as the other side has announced."""
    try:
        size = int(size_text, base)
    except ValueError:
        size = -1
    if size < 0:
        raise HttpError("the size of the content is missing")
    if size > max_size:
        raise TooLargeError("the content is too large")
    data = stream.read(size)
    if len(data) < size:
        raise HttpError("the connection was cut off")
    return data


def _read_line(stream: BufferedReader) -> str:
    """Read one line without its line break."""
    line = stream.readline(MAX_LINE_LENGTH)
    if not line.endswith(b"\n"):
        raise HttpError("the connection was cut off")
    return line.decode("latin-1").strip()
