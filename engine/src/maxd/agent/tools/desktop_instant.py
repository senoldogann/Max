"""How an instant chord (task 691) names the app it pressed keys in.

A chord acts on the front app, so an instant chord takes no ``desktop_look``
of its own. The act reads the front window internally to target it (nothing
from it reaches the run) and reports the front application's localized name,
taken from Launch Services metadata and never from screen content, on one
leading line the instant provider reads back for its reply.
"""

from dataclasses import replace

from maxd.agent.tools.registry import ToolResult

#: The leading line of an instant chord's act result.
FRONT_APP_PREFIX = "Front app: "


def with_front_app(result: ToolResult, name: str) -> ToolResult:
    """``result`` led by the front app's name; a failed result stays as it is."""
    if result.is_error:
        return result
    return replace(result, text=f"{FRONT_APP_PREFIX}{name}\n{result.text}")


def front_app_name(text: str) -> str | None:
    """The name on the leading ``Front app:`` line, or None when there is none."""
    first = text.splitlines()[0] if text else ""
    if not first.startswith(FRONT_APP_PREFIX):
        return None
    return first.removeprefix(FRONT_APP_PREFIX).strip() or None
