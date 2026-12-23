"""Everything Claude can do. Importing this package fills the list of tools."""

from hacknplan_mcp.tools import (
    attachments,
    cards,
    comments,
    deletion,
    design_model,
    history,
    members,
    overview,
    planning,
    tags,
    task_creation,
    task_search,
    task_update,
    time_tracking,
)

__all__ = [
    "attachments",
    "cards",
    "comments",
    "deletion",
    "design_model",
    "history",
    "members",
    "overview",
    "planning",
    "tags",
    "task_creation",
    "task_search",
    "task_update",
    "time_tracking",
]
