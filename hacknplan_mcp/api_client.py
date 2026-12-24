"""The connection to the Hack'n'Plan API."""

from __future__ import annotations

import json
import os
import time
from collections import deque
from collections.abc import Iterator

from hacknplan_mcp import __version__
from hacknplan_mcp.errors import ApiError, ConflictError, NotFoundError, ServerError
from hacknplan_mcp.http_messages import HttpConnection, TooLargeError
from hacknplan_mcp.type_hints import Any

REQUESTS_PER_PERIOD = 5  # Hack'n'Plan allows five requests per second
PERIOD = 1.05  # seconds, a little more because not every request travels equally fast
MAX_ATTEMPTS = 4  # for each request, the first one included
MAX_RETRY_DELAY = 20  # seconds
KEEP_ALIVE = 50  # seconds, many servers hang up after a minute without requests
PAGE_SIZE = 100  # the most that Hack'n'Plan returns at once
MAX_ANSWER_SIZE = 50 * 1024 * 1024  # bytes

MAX_REDIRECTS = 3
REDIRECTS = (301, 302, 303, 307, 308)  # "the file is somewhere else"
CHARACTERS_ALLOWED_IN_URLS = "/%:@!$&'()*+,;=~?"

# What people should know about an error, by its HTTP status
EXPLANATIONS = {
    401: "Hack'n'Plan doesn't accept the API key. Check api_key in config.ini.",
    403: (
        "Hack'n'Plan refused this. The API key or your role in the project doesn't "
        "allow it. Changing boards, milestones, members, roles and the project itself "
        "needs a key with 'Projects: Admin'."
    ),
    404: "Hack'n'Plan can't find this. The id may be wrong, or it was deleted.",
}


class HackNPlanApi:
    """Sends requests to Hack'n'Plan and decodes the answers.

    A path is an address inside of the API, for example '/projects/1/boards'. What the
    methods return is what Hack'n'Plan has answered: usually a dictionary with the
    fields of an item, or None if there was nothing to say.
    """

    def __init__(self, base_url: str, api_key: str) -> None:
        """Remember where to connect to. The first request opens the connection."""
        self._base_url = base_url
        self._scheme, _, address = base_url.partition("://")
        self._host, slash, path = address.partition("/")
        self._base_path = slash + path
        self._headers = {
            "Authorization": f"ApiKey {api_key}",
            "User-Agent": f"hacknplan-mcp/{__version__}",
            "Accept": "application/json",
        }
        self._connection: HttpConnection | None = None
        # When the latest requests were sent, the oldest one first
        never = float("-inf")
        self._sent_at = deque([never] * REQUESTS_PER_PERIOD, REQUESTS_PER_PERIOD)

    def get(self, path: str, **query: object) -> Any:
        """Read something. Keyword arguments become the query string."""
        if query:
            path += "?" + _encode_query(query)
        return self.request("GET", path)

    def get_list(self, path: str, **query: object) -> list:
        """Read a short list. Some arrive as they are, others wrapped in 'items'."""
        answer = self.get(path, **query)
        if isinstance(answer, dict):
            answer = answer.get("items")
        return answer or []

    def iterate_list(
        self, path: str, max_entries: int, **query: object
    ) -> Iterator[dict]:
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
        return self._request(method, path, payload, "application/json")

    def upload(self, path: str, name: str, file_type: str, data: bytes) -> Any:
        """Attach a file, the way a form in a browser does it.

        The name must not contain quotes or line breaks, see attachment_upload.py.
        """
        boundary = os.urandom(16).hex()  # a line that doesn't appear in the file
        head = (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="{name}"\r\n'
            f"Content-Type: {file_type}\r\n\r\n"
        )
        payload = head.encode() + data + f"\r\n--{boundary}--\r\n".encode()
        content_type = f"multipart/form-data; boundary={boundary}"
        return self._request("POST", path, payload, content_type)

    def _request(
        self, method: str, path: str, payload: bytes | None, content_type: str
    ) -> Any:
        """Send a request, again if necessary, and return the decoded answer."""
        is_reading = method == "GET"

        attempt = 0
        while True:
            attempt += 1
            can_try_again = attempt < MAX_ATTEMPTS
            self._respect_rate_limit()
            try:
                status, headers, answer = self._send(
                    method, path, payload, content_type
                )
            except OSError as error:
                self.close()
                if not (is_reading and can_try_again):
                    raise ApiError(_connection_problem(error, is_reading)) from error
                delay = attempt
            else:
                # 429 means "too many requests", and from 500 on it's a server problem
                is_busy = status == 429 or (status >= 500 and is_reading)
                if not (is_busy and can_try_again):
                    return _decode_answer(status, answer)
                wanted_delay = headers.get("retry-after", "")
                delay = int(wanted_delay) if wanted_delay.isdigit() else 0
            time.sleep(min(delay or attempt, MAX_RETRY_DELAY))

    def download(self, url: str, max_bytes: int) -> bytes:
        """Download an attached file from the address that Hack'n'Plan gave for it."""
        from urllib.parse import urljoin  # hardly ever needed

        address = urljoin(self._base_url + "/", url)
        try:
            for _ in range(MAX_REDIRECTS + 1):
                status, headers, data = self._fetch_file(address, max_bytes)
                if status == 200:
                    return data
                if status not in REDIRECTS:
                    raise ApiError(f"The file can't be downloaded (error {status}).")
                address = urljoin(address, headers.get("location", ""))
        except TooLargeError:
            raise ApiError("The file is too large to be opened here.") from None
        except (OSError, ValueError) as error:
            raise ApiError(f"The file can't be downloaded ({error}).") from error
        raise ApiError("The file can't be downloaded (too many redirects).")

    def close(self) -> None:
        """Close the connection. The next request opens a new one."""
        if self._connection:
            self._connection.close()
        self._connection = None

    def _respect_rate_limit(self) -> None:
        """Wait until Hack'n'Plan accepts the next request.

        The first five may follow each other directly. That's enough for most tools.
        """
        delay = self._sent_at[0] + PERIOD - time.monotonic()
        if delay > 0:
            time.sleep(delay)

    def _send(
        self, method: str, path: str, payload: bytes | None, content_type: str
    ) -> tuple[int, dict[str, str], bytes]:
        """Send one request, if possible through the connection that is still open."""
        is_old = time.monotonic() - self._sent_at[-1] > KEEP_ALIVE
        if is_old or self._connection is None or not self._connection.is_usable():
            self.close()
            self._connection = HttpConnection(self._scheme, self._host)
        self._sent_at.append(time.monotonic())
        path = self._base_path + path
        return self._connection.exchange(
            method,
            path,
            {**self._headers, "Content-Type": content_type},
            payload,
            MAX_ANSWER_SIZE,
        )

    def _fetch_file(
        self, address: str, max_bytes: int
    ) -> tuple[int, dict[str, str], bytes]:
        """Request a file. Only Hack'n'Plan itself gets the API key, no other server."""
        from urllib.parse import quote, urlsplit

        url = urlsplit(address)
        is_hacknplan = (url.scheme, url.netloc) == (self._scheme, self._host)
        if url.scheme != "https" and not is_hacknplan:
            raise ApiError("The file isn't stored at a secure address (https).")
        path = (url.path or "/") + (f"?{url.query}" if url.query else "")
        headers = {"User-Agent": self._headers["User-Agent"]}
        if is_hacknplan:
            headers["Authorization"] = self._headers["Authorization"]

        connection = HttpConnection(url.scheme, url.netloc)
        try:
            safe_path = quote(path, safe=CHARACTERS_ALLOWED_IN_URLS)
            return connection.exchange("GET", safe_path, headers, None, max_bytes)
        finally:
            connection.close()


def _encode_query(query: dict) -> str:
    """Build a query string. The API expects 'true' and 'false' in lower case."""
    parts = []
    for name, value in query.items():
        text = str(value).lower() if isinstance(value, bool) else str(value)
        if not (text.isascii() and text.isalnum()):
            from urllib.parse import quote_plus  # only a search for words needs this

            text = quote_plus(text)
        parts.append(f"{name}={text}")
    return "&".join(parts)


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

    if status in EXPLANATIONS:
        error_type = NotFoundError if status == 404 else ApiError
        raise error_type(EXPLANATIONS[status])
    details = str(content or "")
    if isinstance(content, dict):
        parts = (content.get("message"), content.get("modelState"))
        details = " ".join(str(part) for part in parts if part)
    if status == 409:
        text = f"Hack'n'Plan says that this isn't possible right now. {details}"
        raise ConflictError(text.strip())
    error_type = ServerError if status >= 500 else ApiError
    raise error_type(f"Hack'n'Plan answered with error {status}. {details}".strip())
