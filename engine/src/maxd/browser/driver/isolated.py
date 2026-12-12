"""One function call in an isolated world of a frame, over CDP (task 310).

The fill runs its script in an isolated world so page script cannot
intercept it; this module is the CDP half of that: find the frame by
its URL, create the world, call the function. It knows nothing about
secrets: the caller passes the function and its arguments, and reads
the by-value result back.
"""

from collections.abc import Awaitable, Callable
from typing import cast

from playwright.async_api import CDPSession

from maxd.json_types import JsonObject, JsonValue

type _Send = Callable[[str, JsonObject], Awaitable[JsonObject]]


class IsolatedWorldError(Exception):
    """The isolated world could not be set up or called."""


def _frame_href(frame: dict[str, object]) -> str:
    """A CDP frame's full href: its URL plus its fragment, if any.

    CDP reports the frame URL without its fragment, so a plain URL
    comparison misses every ``/login#signin`` page; the fragment is
    part of the href the element's frame reported.
    """
    url = frame.get("url")
    fragment = frame.get("urlFragment")
    if not isinstance(url, str):
        return ""
    if not isinstance(fragment, str) or not fragment:
        return url
    if fragment.startswith("#"):
        return url + fragment
    return url + "#" + fragment


def frame_id_for_url(tree: JsonObject, url: str) -> str | None:
    """The id of the frame at ``url`` in a CDP frame tree, or ``None`` when ambiguous.

    The match is on the full href (URL plus fragment), so two frames
    at one URL with different fragments resolve to their own frame,
    and two frames at exactly the same URL stay ambiguous.
    """
    found: list[str] = []

    def walk(node: JsonObject) -> None:
        frame = node.get("frame")
        if isinstance(frame, dict):
            if _frame_href(cast(dict[str, object], frame)) == url and isinstance(
                frame.get("id"), str
            ):
                found.append(cast(str, frame["id"]))
            children = node.get("childFrames")
            if isinstance(children, list):
                for child in children:
                    if isinstance(child, dict):
                        walk(cast(JsonObject, child))

    walk(tree)
    return found[0] if len(found) == 1 else None


async def create_isolated_world(cdp: CDPSession, frame_url: str) -> int:
    """The isolated world's execution context id for the frame at ``frame_url``.

    Raises :class:`IsolatedWorldError` when the frame cannot be
    found, is ambiguous, or the world cannot be created.
    """
    send = cast(_Send, cdp.send)
    tree = await send("Page.getFrameTree", {})
    frame_tree = tree.get("frameTree")
    if not isinstance(frame_tree, dict):
        raise IsolatedWorldError
    frame_id = frame_id_for_url(frame_tree, frame_url)
    if frame_id is None:
        raise IsolatedWorldError
    world = await send(
        "Page.createIsolatedWorld",
        {"frameId": frame_id, "worldName": "max-fill"},
    )
    context_id = world.get("executionContextId")
    if not isinstance(context_id, int) or isinstance(context_id, bool):
        raise IsolatedWorldError
    return context_id


async def call_in_isolated_world(
    cdp: CDPSession,
    context_id: int,
    function_declaration: str,
    arguments: list[JsonObject],
) -> object | None:
    """The function's by-value result, or ``None`` when it threw or is malformed."""
    send = cast(_Send, cdp.send)
    payload: JsonObject = {
        "functionDeclaration": function_declaration,
        "arguments": cast(JsonValue, arguments),
        "executionContextId": context_id,
        "returnByValue": True,
    }
    called = await send("Runtime.callFunctionOn", payload)
    if "exceptionDetails" in called:
        return None
    result = called.get("result")
    if not isinstance(result, dict):
        return None
    return result.get("value")


__all__ = [
    "IsolatedWorldError",
    "call_in_isolated_world",
    "create_isolated_world",
    "frame_id_for_url",
]
