"""Exact text verification in the same window, without examining protected fields."""

from maxd.desktop.view import AxNode


def visible_text_matches(root: AxNode, text: str) -> bool:
    expected = " ".join(text.split())
    if not expected:
        return False
    window = root.children[-1] if root.key == 0 and root.children else root
    viewport = window.frame
    pending = [window]
    while pending:
        node = pending.pop()
        if node.secure() or node.role in {"AXSecureTextField", "AXPasswordField"}:
            continue
        frame = node.frame
        visible = (
            frame is not None
            and frame.width > 0
            and frame.height > 0
            and (viewport is None or viewport.intersects(frame))
        )
        if visible and any(
            isinstance(value, str) and " ".join(value.split()) == expected
            for value in (node.title, node.description, node.value)
        ):
            return True
        pending.extend(node.children)
    return False
