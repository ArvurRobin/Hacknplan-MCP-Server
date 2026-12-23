"""Remembers values for a few minutes."""

from __future__ import annotations

import time
from collections.abc import Callable, Hashable

from hacknplan_mcp.type_hints import Any

LIFETIME = 300  # seconds


class ExpiringCache:
    """Keeps lists of names, so that they aren't requested again for every tool call.

    Only names belong in here. Tasks and progress are always read fresh.
    """

    def __init__(self) -> None:
        """Start with an empty cache."""
        self._entries: dict[Hashable, tuple[float, Any]] = {}  # when loaded, value

    def get(self, key: Hashable, load: Callable[[], Any]) -> Any:
        """Return the value for a key. If it's missing or too old, load it."""
        loaded_at, value = self._entries.get(key, (float("-inf"), None))
        if time.monotonic() - loaded_at > LIFETIME:
            value = load()
            self._entries[key] = (time.monotonic(), value)
        return value

    def forget(self, *keys: Hashable) -> None:
        """Drop single values because they changed."""
        for key in keys:
            self._entries.pop(key, None)

    def clear(self) -> None:
        """Drop everything."""
        self._entries.clear()
