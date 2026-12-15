"""Pure: a typed driver error as the one actionable line the model reads.

Moved out of ``adapter.py`` without changing a line of behaviour (task 615),
so the navigation half of the view shares it.
"""

_HINTS: dict[str, str] = {
    "stale_ref": "look again and use a ref from the new view",
    "secret_field": "ask the owner to type it themselves, or use a saved login",
    "target_not_actionable": "look again; the target may have moved, hidden or changed",
    "navigation_timeout": "check the URL, or try navigating again",
    "browser_error": "look again to see the current page",
}


def one_line(text: str) -> str:
    return " ".join(text.split())


def error_line(code: str, message: str) -> str:
    hint: str = _HINTS.get(code, _HINTS["browser_error"])
    return f"error [{code}]: {one_line(message)}; {hint}"
