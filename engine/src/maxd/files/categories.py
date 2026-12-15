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

#: The file tools, by exact name: a future tool or connector named ``file_*``
#: still goes through the risk classifier.
FILE_TOOLS: frozenset[str] = frozenset(
    {
        "file_read",
        "file_list",
        "file_write",
        "file_edit",
        "file_trash",
        "file_undo",
        # The office tools act on a path as the file tools do (task 616).
        "office_read",
        "office_create",
        "office_edit",
    }
)


def is_file_tool(tool: str) -> bool:
    return tool in FILE_TOOLS


def file_category(action: str) -> CategoryId | None:
    """The category a file tool action asks under; None for reads and workspace writes."""
    return _CATEGORIES.get(action)
