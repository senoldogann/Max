"""The permission category of each file tool action (docs/architecture/hands.md).

Writing in the workspace and every read have no category, so they never ask.
A write, an edit or an undo outside the workspace is ``run_commands``, and a
move to the Trash is ``delete`` wherever it is. The file tools set the action
from the path's class; the approval gate reads it here and never runs the
page-and-control classifier over a path, whose names ("delete-me.txt") say
nothing about the act.
"""

from maxd.store.policy import CategoryId

READ = "read"
LIST = "list"
WRITE_WORKSPACE = "write_workspace"
WRITE_OUTSIDE = "write_outside"
TRASH = "trash"

_CATEGORIES: dict[str, CategoryId] = {WRITE_OUTSIDE: "run_commands", TRASH: "delete"}


def is_file_tool(tool: str) -> bool:
    return tool.startswith("file_")


def file_category(action: str) -> CategoryId | None:
    """The category a file tool action asks under; None for reads and workspace writes."""
    return _CATEGORIES.get(action)
