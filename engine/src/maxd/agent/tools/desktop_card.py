"""Show a tainted desktop approval's exact text without storing known secrets."""

import json
import unicodedata
from dataclasses import replace

from maxd.agent.run_context import RunContext
from maxd.agent.tools.gate import ToolTarget
from maxd.approvals.card_fit import EXCERPT_LIMIT
from maxd.hidden_text import is_hidden_character


def desktop_card_target(
    run: RunContext, tool: str, target: ToolTarget, tainted: bool
) -> ToolTarget | None:
    """Return a display-only copy, or None when the redacted content cannot fit."""
    if tool != "desktop_act" or not tainted:
        return target
    name = (
        "".join(char for char in target.name if not is_hidden_character(char))
        if target.name is not None
        else None
    )
    if target.text is None:
        return replace(target, name=name, tainted=True)
    # Redact before using escapes, so a hidden code point cannot split a known value.
    redacted = run.activity.redact(target.text)
    # JSON's quotes and escaped backslashes keep literal marker glyphs and
    # actual control characters distinguishable. Make invisible Unicode explicit.
    quoted = json.dumps(redacted, ensure_ascii=False)
    shown = "".join(
        _json_escape(char)
        if is_hidden_character(char) or unicodedata.category(char)[0] == "C"
        else char
        for char in quoted
    )
    if len(shown) > EXCERPT_LIMIT:
        return None
    return replace(
        target,
        name=name,
        tainted=True,
        reviewed_text=shown,
        text_was_redacted=redacted != target.text,
    )


def _json_escape(char: str) -> str:
    return json.dumps(char, ensure_ascii=True)[1:-1]
