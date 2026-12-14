"""The skeleton of a web app's window reaches the regions inside its web area.

Found by the owner on 2026-12-14 with T3 Code (an Electron app): its window
holds one group, which holds one web area, which holds every element. The
skeleton stopped three levels down, at the web area, so Max saw a window with
one region and no content, and told the owner it could read only the window
buttons.
"""

from maxd.desktop.view import AxNode, Presentation, present
from unit.desktop.test_look import view_of


def _electron_window() -> AxNode:
    links = tuple(AxNode("AXLink", 100 + index, title=f"Thread {index}") for index in range(40))
    messages = tuple(
        AxNode(
            "AXGroup",
            1000 + index * 2,
            children=(
                AxNode(
                    "AXStaticText", 1001 + index * 2, value=f"Message number {index} of the chat"
                ),
            ),
        )
        for index in range(150)
    )
    web = AxNode(
        "AXWebArea",
        4,
        title="Working: a thread",
        children=(
            AxNode("AXGroup", 5, title="Threads", children=links),
            AxNode("AXGroup", 6, title="Conversation", children=messages),
        ),
    )
    controls = tuple(
        AxNode("AXButton", 10 + index, title=name)
        for index, name in enumerate(("close", "full screen", "minimise"))
    )
    return AxNode(
        "AXWindow",
        1,
        title="Working: a thread",
        children=(*controls, AxNode("AXGroup", 3, title="Working: a thread", children=(web,))),
    )


def test_the_skeleton_of_an_electron_window_shows_the_regions_inside_its_web_area() -> None:
    view, _refs = view_of(_electron_window())
    shown: Presentation = present(view, None, False, frozenset(), frozenset())
    assert shown.kind == "skeleton"
    assert '"Threads"' in shown.text
    assert '"Conversation"' in shown.text
    assert "Message number 42" not in shown.text
