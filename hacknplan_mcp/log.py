"""Messages for the system journal (journalctl -u hacknplan-mcp)."""

from __future__ import annotations


def log(message: str) -> None:
    """Write one line. systemd adds the time."""
    print(message, flush=True)


def log_exception() -> None:
    """Write down everything that is known about the current exception."""
    import traceback  # hardly ever needed, so it isn't loaded at every start

    log(traceback.format_exc())
