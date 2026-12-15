"""Frame an engine-approved skill as ordinary user input, never a provider command."""

import json

_SKILL_HEADER = "Owner-approved skill input:\n"


def skill_user_input(instructions: str, user_text: str) -> str:
    """Label exact approved instructions and optional words for the current turn only.

    The caller must resolve authorization and the pinned revision before calling.
    JSON keeps arbitrary plain text in its own field, not in the framing.
    """
    fields = {"skill_instructions": instructions, "user_text": user_text}
    return _SKILL_HEADER + json.dumps(fields, ensure_ascii=False)


def has_skill_input(text: str) -> bool:
    """Diagnostic suppression is safe even if ordinary owner text resembles this frame."""

    return _SKILL_HEADER in text
