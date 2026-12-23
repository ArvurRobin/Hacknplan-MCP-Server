"""The connection to the Hack'n'Plan API."""

from __future__ import annotations

import contextlib
import http.client
import json
import ssl
import time
import urllib.parse
from collections.abc import Iterator

from hacknplan_mcp import __version__
from hacknplan_mcp.errors import ApiError, ConflictError, NotFoundError, ServerError

# Only for type checkers. Importing 'typing' would cost memory at every start.
TYPE_CHECKING = False
if TYPE_CHECKING:
    from typing import Any

SECONDS_BETWEEN_REQUESTS = 0.21  # Hack'n'Plan allows five requests per second
MAX_ATTEMPTS = 4
MAX_RETRY_DELAY = 20
TIMEOUT = 30
KEEP_ALIVE = 10  # the other side has probably closed an older connection
PAGE_SIZE = 100  # the most that Hack'n'Plan returns at once

MAX_REDIRECTS = 3
REDIRECTS = (301, 302, 303, 307, 308)
CHARACTERS_ALLOWED_IN_URLS = "/%:@!$&'()*+,;=~?"


class HackNPlanApi:
    """Sends requests to Hack'n'Plan and decodes the answers."""

    def __init__(self, base_url: str, api_key: str) -> None:
        """Remember where to connect to. The first request opens the connection."""
        self._base_url = urllib.parse.urlsplit(base_url)
        self._api_key = api_key
        self._user_agent = f"hacknplan-mcp/{__version__}"
        self._tls_context: ssl.SSLContext | None = None
        self._connection: http.client.HTTPConnection | None = None
        self._last_request_at = float("-inf")

    def get(self, path: str, **query) -> Any:
        """Read something. Keyword arguments become the query string."""
        if query:
            path += "?" + _encode_query(query)
        return self.request("GET", path)

    def get_list(self, path: str, **query) -> list:
        """Read a short list. Some arrive as they are, others wrapped in 'items'."""
        answer = self.get(path, **query)
        if isinstance(answer, dict):
            answer = answer.get("items")
        return answer or []

    def iterate_list(self, path: str, max_entries: int, **query) -> Iterator[dict]:
        """Read a long list page by page, and only as far as the caller needs it."""
        for offset in range(0, max_entries, PAGE_SIZE):
            limit = min(PAGE_SIZE, max_entries - offset)
            page = self.get_list(path, offset=offset, limit=limit, **query)
            yield from page
            if len(page) < limit:
                return

    def post(self, path: str, body: object = None) -> Any:
        """Create something."""
        return self.request("POST", path, body)

    def put(self, path: str, body: object) -> Any:
        """Replace something completely."""
        return self.request("PUT", path, body)

    def patch(self, path: str, body: dict) -> Any:
        """Change only the fields that are in the body."""
        return self.request("PATCH", path, body)

    def delete(self, path: str, body: object = None) -> Any:
        """Delete something."""
        return self.request("DELETE", path, body)

    def request(self, method: str, path: str, body: object = None) -> Any:
        """Send a request and return the decoded answer.

        If something goes wrong on the way, reading is tried again. Writing is not: the
        first attempt may have worked, and nobody wants to have the same task twice.
        """
        payload = None if body is None else json.dumps(body).encode()
        is_safe_to_repeat = method == "GET"
        attempt = 0

        while True:
            attempt += 1
            attempts_left = attempt < MAX_ATTEMPTS
            self._respect_rate_limit()
            try:
                status, answer, retry_after = self._send(method, path, payload)
            except (OSError, http.client.HTTPException) as error:
                self.close()
                if is_safe_to_repeat and attempts_left:
                    time.sleep(attempt)
                    continue
                raise ApiError(_connection_problem(error, is_safe_to_repeat)) from error

            is_busy = status == 429 or (status >= 500 and is_safe_to_repeat)
            if is_busy and attempts_left:
                time.sleep(min(retry_after or attempt, MAX_RETRY_DELAY))
                continue
            return _decode_answer(status, answer)

    def download(self, url: str, max_bytes: int) -> bytes:
        """Download an attached file from the address that Hack'n'Plan gave for it."""
        address = urllib.parse.urljoin(self._base_url.geturl() + "/", url)
        try:
            for _ in range(MAX_REDIRECTS + 1):
                data, new_address = self._download_or_redirect(address, max_bytes)
                if data is not None:
                    return data
                address = urllib.parse.urljoin(address, new_address)
        except (OSError, http.client.HTTPException) as error:
            raise ApiError(f"The file can't be downloaded ({error}).") from error
        raise ApiError("The file can't be downloaded (too many redirects).")

    def close(self) -> None:
        """Close the connection. The next request opens a new one."""
        if self._connection:
            self._connection.close()
        self._connection = None

    def _respect_rate_limit(self) -> None:
        """Wait until Hack'n'Plan accepts the next request."""
        next_request_at = self._last_request_at + SECONDS_BETWEEN_REQUESTS
        time.sleep(max(0.0, next_request_at - time.monotonic()))

    def _send(
        self, method: str, path: str, payload: bytes | None
    ) -> tuple[int, bytes, int]:
        """Send one request. Return status, answer and the delay the server asks for."""
        if time.monotonic() - self._last_request_at > KEEP_ALIVE:
            self.close()
        if self._connection is None:
            self._connection = self._connect(self._base_url)

        self._last_request_at = time.monotonic()
        headers = {
            "Authorization": f"ApiKey {self._api_key}",
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": self._user_agent,
        }
        self._connection.request(method, self._base_url.path + path, payload, headers)
        response = self._connection.getresponse()
        answer = response.read()
        retry_after = response.getheader("Retry-After") or ""
        return response.status, answer, int(retry_after) if retry_after.isdigit() else 0

    def _download_or_redirect(
        self, address: str, max_bytes: int
    ) -> tuple[bytes | None, str]:
        """Return the file, or None and the address where it can be found instead."""
        connection, response = self._open_download(address)
        with contextlib.closing(connection):
            if response.status in REDIRECTS:
                return None, response.getheader("Location") or ""
            if response.status != http.client.OK:
                raise ApiError(
                    f"The file can't be downloaded (error {response.status})."
                )
            data = response.read(max_bytes + 1)  # one more shows that it's too large
        if len(data) > max_bytes:
            raise ApiError("The file is too large to be opened here.")
        return data, ""

    def _open_download(
        self, address: str
    ) -> tuple[http.client.HTTPConnection, http.client.HTTPResponse]:
        """Request a file. Only Hack'n'Plan itself gets the API key, no other server."""
        url = urllib.parse.urlsplit(address)
        is_hacknplan = (url.scheme, url.netloc) == (
            self._base_url.scheme,
            self._base_url.netloc,
        )
        if url.scheme != "https" and not is_hacknplan:
            raise ApiError("The file isn't stored at a secure address (https).")

        path = url.path or "/"
        if url.query:
            path += f"?{url.query}"
        headers = {"User-Agent": self._user_agent}
        if is_hacknplan:
            headers["Authorization"] = f"ApiKey {self._api_key}"

        connection = self._connect(url)
        safe_path = urllib.parse.quote(path, safe=CHARACTERS_ALLOWED_IN_URLS)
        connection.request("GET", safe_path, headers=headers)
        return connection, connection.getresponse()

    def _connect(self, url: urllib.parse.SplitResult) -> http.client.HTTPConnection:
        """Prepare a connection. Without encryption only for tests on this machine."""
        if url.scheme != "https":
            return http.client.HTTPConnection(url.netloc, timeout=TIMEOUT)
        if self._tls_context is None:
            # This takes time and memory, so it doesn't happen before it's needed
            self._tls_context = ssl.create_default_context()
        return http.client.HTTPSConnection(
            url.netloc, timeout=TIMEOUT, context=self._tls_context
        )


def _encode_query(query: dict) -> str:
    """Build a query string. The API expects 'true' and 'false' in lower case."""
    return urllib.parse.urlencode(
        {
            name: str(value).lower() if isinstance(value, bool) else value
            for name, value in query.items()
        }
    )


def _connection_problem(error: Exception, was_reading: bool) -> str:
    """Explain a failed connection and whether something may have been changed."""
    message = f"Hack'n'Plan can't be reached ({error or type(error).__name__})."
    if was_reading:
        return message
    return (
        f"{message} The change may or may not have been saved, "
        "so check before repeating it."
    )


def _decode_answer(status: int, answer: bytes) -> Any:
    """Return the decoded answer, or raise an error that explains what went wrong."""
    try:
        content = json.loads(answer) if answer.strip() else None
    except ValueError:
        content = answer.decode("utf-8", "replace")[:300]
    if 200 <= status < 300:
        return content
    raise _explain_error(status, _error_details(content))


def _explain_error(status: int, details: str) -> ApiError:
    """Turn the HTTP status of a refused request into an error people understand."""
    if status == 401:
        return ApiError(
            "Hack'n'Plan doesn't accept the API key. Check api_key in config.ini."
        )
    if status == 403:
        return ApiError(
            "Hack'n'Plan refused this. The API key or your role in the project doesn't "
            "allow it. Changing boards, milestones and members needs a key with "
            "'Projects: Admin'."
        )
    if status == 404:
        return NotFoundError(
            "Hack'n'Plan can't find this. The id may be wrong, or it was deleted."
        )
    if status == 409:
        return ConflictError(
            f"Hack'n'Plan says that this isn't possible right now. {details}".strip()
        )
    error_type = ServerError if status >= 500 else ApiError
    return error_type(f"Hack'n'Plan answered with error {status}. {details}".strip())


def _error_details(content: object) -> str:
    """Pick the useful part out of an error message."""
    if isinstance(content, dict):
        parts = (content.get("message"), content.get("modelState"))
        return " ".join(str(part) for part in parts if part)
    return str(content or "")
