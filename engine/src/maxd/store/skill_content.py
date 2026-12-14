"""Validation and exact-content identity for reviewed plain-text skills."""

import hashlib
import json
import re
import unicodedata

_SLUG = re.compile(r"[a-z0-9][a-z0-9-]{0,30}[a-z0-9]", re.ASCII)
_RESERVED = frozenset(
    {
        "clear",
        "compact",
        "config",
        "context",
        "cost",
        "doctor",
        "exit",
        "help",
        "init",
        "login",
        "logout",
        "memory",
        "model",
        "permissions",
        "quit",
        "reset",
        "resume",
        "rewind",
        "skills",
        "status",
        "tasks",
    }
)
# Catch recognizable credential syntax, not every possible secret. Admission must
# separately enforce source provenance and must never treat this filter as authority.
_SECRET = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----"
    r"|\b(?:api[_ -]?key|access[_ -]?token|password|client[_ -]?secret)\s*[:=]\s*\S+"
    r"|\b(?:sk-[a-zA-Z0-9_-]{20,}|gh[pousr]_[a-zA-Z0-9]{20,}|xox[baprs]-[a-zA-Z0-9-]{15,})"
    r"|\bBearer\s+[A-Za-z0-9._~+/-]{16,}",
    re.IGNORECASE | re.ASCII,
)


class SkillError(Exception):
    """Expected, content-free failure safe to send to a trusted caller."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


def _forbidden_characters(text: str, *, multiline: bool = False) -> bool:
    return any(
        unicodedata.category(char) in {"Cc", "Cf", "Cs", "Zl", "Zp"}
        and not (multiline and char == "\n")
        for char in text
    )


def validate_body(title: object, instructions: object) -> None:
    if (
        not isinstance(title, str)
        or not isinstance(instructions, str)
        or not title.strip()
        or len(title) > 80
        or not instructions.strip()
        or len(instructions) > 4096
        or _forbidden_characters(title)
        or _forbidden_characters(instructions, multiline=True)
        or len(instructions.encode("utf-8")) > 4096
        or _SECRET.search(title)
        or _SECRET.search(instructions)
    ):
        raise SkillError("skill_invalid")


def content_digest(slug: object, title: str, instructions: str) -> str:
    if not isinstance(slug, str) or not _SLUG.fullmatch(slug) or slug in _RESERVED:
        raise SkillError("skill_invalid")
    validate_body(title, instructions)
    fields = json.dumps([slug, title, instructions], ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(fields.encode("utf-8")).hexdigest()
