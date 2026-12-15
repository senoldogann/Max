"""Show a tainted desktop approval's exact text without storing known secrets."""

import json
import unicodedata
from dataclasses import replace

from maxd.agent.run_context import RunContext
from maxd.agent.tools.gate import ToolTarget
from maxd.approvals.card_fit import EXCERPT_LIMIT
from maxd.hidden_text import is_hidden_character

UNSHOWABLE_TEXT = "The full action does not fit the approval card. Ask the owner to do it by hand."


def desktop_card_target(
    run: RunContext, tool: str, target: ToolTarget, tainted: bool
) -> ToolTarget | None:
    """Return a display-only copy, or None when the redacted content cannot fit."""
    if tool != "desktop_act" or not tainted:
        return target
    name = _visible_only(_redact_display(run, target.name)[0]) if target.name is not None else None
    reviewed_menu = (
        " → ".join(_quote(_redact_display(run, item)[0]) for item in target.menu_path)
        if target.menu_path
        else None
    )
    if reviewed_menu is not None and len(reviewed_menu) > EXCERPT_LIMIT:
        return None
    shown = replace(target, name=name, tainted=True, reviewed_menu=reviewed_menu)
    if target.text is None:
        return shown
    text, masked = _redact_display(run, target.text)
    reviewed_text = _quote(text)
    if len(reviewed_text) > EXCERPT_LIMIT:
        return None
    return replace(shown, reviewed_text=reviewed_text, text_was_redacted=masked)


def _redact_display(run: RunContext, raw: str) -> tuple[str, bool]:
    """Check both raw and visible forms before escaping either for the card."""
    literal = run.activity.redact(raw)
    visible = _visible_only(literal)
    normalized = run.activity.redact(visible)
    if normalized != visible:
        # Keep the second mask. Escaping the original string could expose a
        # known value split by invisible code points.
        return normalized, True
    return literal, literal != raw


def _visible_only(text: str) -> str:
    return "".join(
        char
        for char in text
        if not is_hidden_character(char) and unicodedata.category(char) != "Cf"
    )


def _quote(text: str) -> str:
    """JSON quotes preserve backslashes; non-ASCII spaces and controls are visible as escapes."""
    quoted = json.dumps(text, ensure_ascii=False)
    return "".join(
        json.dumps(char, ensure_ascii=True)[1:-1]
        if is_hidden_character(char)
        or unicodedata.category(char)[0] == "C"
        or (char != " " and char.isspace())
        else char
        for char in quoted
    )
