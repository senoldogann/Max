"""A local, inert preview of exactly one explicitly selected skill file."""

import errno
import json
import os
import re
import stat
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

from maxd.store.skill_content import SkillError, content_digest, validate_body

PREVIEW_SKILL_IMPORT_FLAG = "--preview-skill-import"
MAX_SKILL_FILE_BYTES = 8192
_MAX_DESCRIPTION_CHARS = 256
_CONTROL_BYTES = re.compile(rb"[\x00-\x08\x0b-\x1f\x7f]")


class PreviewError(ValueError):
    """A fixed reason code; never contains a path or text from the file."""


@dataclass(frozen=True, slots=True)
class SkillPreview:
    slug: str
    description: str
    size_bytes: int


def _read_file(path: Path) -> bytes:
    if path.name != "SKILL.md":
        raise PreviewError("expected_skill_md")
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError as error:
        reason = "symlink_not_allowed" if error.errno == errno.ELOOP else "file_unreadable"
        raise PreviewError(reason) from None
    try:
        before = os.fstat(descriptor)
        if not stat.S_ISREG(before.st_mode):
            raise PreviewError("not_regular_file")
        if before.st_nlink != 1:
            raise PreviewError("hardlink_not_allowed")
        if before.st_size > MAX_SKILL_FILE_BYTES:
            raise PreviewError("file_too_large")
        with os.fdopen(descriptor, "rb", closefd=False) as file:
            raw = file.read(MAX_SKILL_FILE_BYTES + 1)
        if len(raw) > MAX_SKILL_FILE_BYTES:
            raise PreviewError("file_too_large")
        after = os.fstat(descriptor)
        if (before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (
            after.st_size,
            after.st_mtime_ns,
            after.st_ctime_ns,
        ):
            raise PreviewError("file_changed")
        return raw
    except OSError:
        raise PreviewError("file_unreadable") from None
    finally:
        os.close(descriptor)


def _literal(field: str) -> str:
    """One text scalar, not a YAML loader, tag, directive, or expansion."""
    value = field.strip()
    if not value:
        raise PreviewError("metadata_invalid")
    if value.startswith('"'):
        try:
            decoded: object = json.loads(value)
        except ValueError:
            raise PreviewError("metadata_invalid") from None
        if not isinstance(decoded, str):
            raise PreviewError("metadata_invalid")
        return decoded
    if value.startswith(("'", "[", "{", "!", "&", "*", "|", ">", "#")):
        raise PreviewError("metadata_invalid")
    return value


def _fields(text: str) -> tuple[str, str, str]:
    if not text.startswith("---\n"):
        raise PreviewError("metadata_invalid")
    header, separator, body = text[4:].partition("\n---\n")
    if not separator:
        raise PreviewError("metadata_invalid")
    fields: dict[str, str] = {}
    for line in header.split("\n"):
        key, colon, value = line.partition(":")
        if not colon or key not in {"name", "description"} or key in fields:
            raise PreviewError("metadata_invalid")
        fields[key] = _literal(value)
    if set(fields) != {"name", "description"}:
        raise PreviewError("metadata_invalid")
    return fields["name"], fields["description"], body


def preview_skill(path: Path) -> SkillPreview:
    """Read only the file named by the owner; never save or execute the result."""
    raw = _read_file(path)
    normalized = raw.replace(b"\r\n", b"\n")
    if _CONTROL_BYTES.search(normalized):
        raise PreviewError("not_text")
    try:
        text = normalized.decode("utf-8-sig")
    except UnicodeError:
        raise PreviewError("not_text") from None
    slug, description, body = _fields(text)
    if len(description) > _MAX_DESCRIPTION_CHARS or "\n" in description:
        raise PreviewError("metadata_invalid")
    try:
        # Use the same slug, text and credential-shape checks as a Max skill.
        # The slug is the default title only for this check; nothing is saved.
        _ = content_digest(slug, slug, body)
        validate_body(slug, description)
    except SkillError:
        raise PreviewError("skill_invalid") from None
    return SkillPreview(slug, description, len(raw))


def print_skill_preview(arguments: list[str]) -> int:
    if len(arguments) != 1 or arguments[0].startswith("-"):
        print("Usage: maxd --preview-skill-import PATH/TO/SKILL.md", file=sys.stderr)
        return 2
    try:
        result = preview_skill(Path(arguments[0]))
    except PreviewError as error:
        print(f"Cannot preview skill ({error}).", file=sys.stderr)
        return 1
    print(json.dumps(asdict(result)))
    return 0
