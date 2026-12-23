"""The running server: its settings and its tools."""

from __future__ import annotations

import os
import time

from hacknplan_mcp.context import Context
from hacknplan_mcp.errors import SettingsError, UserFacingError
from hacknplan_mcp.settings import Settings
from hacknplan_mcp.tools.registry import Tool, allowed_tools

MAX_ANSWER_LENGTH = 60_000  # characters

UNEXPECTED_ERROR = (
    "The server hit an unexpected error. If this was a change, list_changes shows what "
    "was saved. Details are in its log: journalctl -u hacknplan-mcp"
)


def log(message: str) -> None:
    """Write one line to the system journal (journalctl -u hacknplan-mcp)."""
    print(message, flush=True)


def log_exception() -> None:
    """Write down everything that is known about the current exception."""
    import traceback  # hardly ever needed, so it isn't loaded at every start

    log(traceback.format_exc())


class Application:
    """Holds the settings and runs the tools.

    config.ini is read again as soon as it has changed. Nobody has to restart anything.
    """

    def __init__(self, config_file: str) -> None:
        """Read the settings. If they have a mistake, the server still starts."""
        self.settings: Settings | None = None
        self._context: Context | None = None
        self._config_file = config_file
        self._config_time: int | None = None
        self._problem = ""
        self.refresh()

    def refresh(self) -> None:
        """Read config.ini again if somebody has changed it."""
        try:
            config_time = os.stat(self._config_file).st_mtime_ns
        except OSError:
            config_time = 0
        if config_time == self._config_time:
            return
        self._config_time = config_time

        try:
            settings = Settings(self._config_file)
        except SettingsError as error:
            # The old settings stay, but only to let the AI in and to tell about it
            self._problem = str(error)
            log(self._problem)
            return
        self._problem = ""
        self.settings = settings
        self._context = Context(settings)
        os.environ["TZ"] = settings.timezone
        time.tzset()

    def tools(self) -> dict[str, Tool]:
        """Return the tools that the AI may use."""
        return allowed_tools(self.settings) if self.settings else {}

    def run_tool(self, tool: Tool, arguments: object) -> tuple[list[dict], bool]:
        """Run a tool. Return the content of the answer and whether it's an error."""
        started_at = time.monotonic()
        is_error = True
        try:
            answer = tool.run(self._working_context(), arguments)
            is_error = False
        except UserFacingError as error:
            answer = str(error)
        except Exception:  # a mistake in a tool must not stop the server
            log_exception()
            answer = UNEXPECTED_ERROR

        result = "failed" if is_error else "ok"
        log(f"{tool.name}: {result}, {time.monotonic() - started_at:.1f} s")
        return _to_content(answer), is_error

    def _working_context(self) -> Context:
        """Return what the tools need, or explain why they can't work right now."""
        if self._problem or self._context is None:
            raise SettingsError(
                f"{self._problem} Nothing works until the user has fixed this."
            )
        return self._context


def _to_content(answer: str | list[dict]) -> list[dict]:
    """Pack an answer the way MCP wants it. Images are packed already."""
    if isinstance(answer, list):
        return answer
    if len(answer) > MAX_ANSWER_LENGTH:
        answer = (
            f"{answer[:MAX_ANSWER_LENGTH]}\n"
            "[Cut off here because it's too long. Ask for less at once.]"
        )
    return [{"type": "text", "text": answer}]
