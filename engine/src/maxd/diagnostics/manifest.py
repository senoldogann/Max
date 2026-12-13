"""The manifest of a diagnostics bundle: format 1, every string typed (task 366).

A manifest field is never plain text. Each string is one of the engine's own
values, judged against a pattern before it is written; a value that does not
match is written as ``<other>``, so the field keeps its type and the file says
that something was there that this format does not name.

The same patterns type the report's free-text fields (see
:mod:`maxd.diagnostics.report_view`) and the values of a sink line (see
:mod:`maxd.diagnostics.engine_line`), so the bundle follows one list.
"""

import json
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

FORMAT = 1
"""The only format this reader and writer know."""
OTHER = "<other>"
"""What a typed string becomes when its value does not match its pattern."""

_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}")
"""An app request id: the app's own ``X-Max-Request-Id``, a 36-character UUID."""
_HEX_ID = re.compile(r"[0-9a-f]{32}")
"""An id the engine makes itself: ``uuid.uuid4().hex``, 32 hex digits, no dashes."""
_VERSION = re.compile(r"[0-9]{1,4}\.[0-9]{1,4}(?:\.[0-9]{1,4})?")
_BUILD = re.compile(r"[0-9a-f]{64}")
_OS = re.compile(
    r"(?:[0-9]{1,2}(?:\.[0-9]{1,4}){1,2}"
    r"|Version [0-9]{1,2}(?:\.[0-9]{1,4}){1,2} \(Build [0-9A-Za-z]{1,16}\))"
)
"""An iOS version (``26.1``) or the Mac's own string (``Version 26.1 (Build 25B78)``)."""
_ROUTE = re.compile(r"/v1(?:/(?:[a-z_]+(?:-[a-z_]+)*|\{[a-z_]+\}))+")
"""A route template: word segments or ``{name}``, so no filled id, dot or query."""
_TOKEN = re.compile(r"[a-z0-9_]+(?:-[0-9]+)?")
"""A fixed lowercase token; ``url_-1009`` is the apps' own transport failure code."""
_TOOL = re.compile(r"[a-z][a-z0-9_]{0,39}")
"""A name from the engine's tool registry, or ``external``."""
_PROVIDER = re.compile(r"claude-subscription|opencode-go|scripted")
_MODEL = re.compile(r"custom|[a-z0-9][a-z0-9._-]{0,63}")
_DEVICE_MODEL = re.compile(r"[A-Za-z]+[0-9]+,[0-9]+")
_APP_BUILD = re.compile(r"[0-9]{1,4}(?:\.[0-9]{1,4}){0,2}")
_SCREEN = re.compile(r"[a-z][a-z0-9_]{0,39}(?:\.[a-z0-9_]{1,40})?")
"""A screen name such as ``chat`` or ``chat.messages``; one dot, never a host name."""
_TYPE_NAME = re.compile(r"(?:[A-Z][A-Za-z0-9_]*(?:<[A-Za-z0-9_<>, ]{0,120}>)?)?")
"""A Swift type name, generic forms included: ``Array<RunEvent>``, or empty."""
_CODING_PATH = re.compile(
    r"(?:[a-z_][A-Za-z0-9_]*|\[[0-9]{1,3}\])(?:\.[a-z_][A-Za-z0-9_]*|\[[0-9]{1,3}\])*"
)
"""A decoding path: empty, ``[2].title``, or ``events.email``."""
_DEVICE_ALIASES = frozenset({"arm64", "unknown"})

type SelectionKind = Literal["report", "last_hour"]
"""What the bundle's engine lines were selected by."""


def checked(pattern: re.Pattern[str], value: str | None) -> str:
    """``value`` when it matches ``pattern``; ``<other>`` for anything else."""
    if value is None:
        return OTHER
    return value if pattern.fullmatch(value) else OTHER


def version(value: str | None) -> str:
    """A version string, or ``<other>``."""
    return checked(_VERSION, value)


def build(value: str | None) -> str:
    """A build id, or ``<other>``: an engine build id is a SHA-256 digest."""
    return checked(_BUILD, value)


def os_version(value: str | None) -> str:
    """An OS version, or ``<other>``."""
    return checked(_OS, value)


def identifier(value: str | None) -> str:
    """A request id or report id, a UUID v4, or ``<other>``."""
    return checked(_UUID, value)


def report_id(value: str | None) -> str:
    """A report's UUID v4, or ``<other>``."""
    return identifier(value)


def hex_id(value: str | None) -> str:
    """An id the engine made: 32 hex digits, or ``<other>``."""
    return checked(_HEX_ID, value)


def conversation_id(value: str | None) -> str:
    """A conversation's id, made by the store, or ``<other>``."""
    return hex_id(value)


def run_id(value: str | None) -> str:
    """A run's id, made by the store, or ``<other>``."""
    return hex_id(value)


def route(value: str | None) -> str:
    """A route template, or ``<other>``: no filled path and no query string."""
    return checked(_ROUTE, value)


def token(value: str | None) -> str:
    """A fixed lowercase token, or ``<other>``: never a sentence or a name."""
    return checked(_TOKEN, value)


def tool_name(value: str | None) -> str:
    """A tool registry name or ``external``, or ``<other>``."""
    return checked(_TOOL, value)


def provider_name(value: str | None) -> str:
    """One of the engine's providers, or ``<other>``."""
    return checked(_PROVIDER, value)


def model_name(value: str | None) -> str:
    """A model name from the settings, or ``custom``; else ``<other>``."""
    return checked(_MODEL, value)


def device_model(value: str | None) -> str:
    """An Apple model identifier, ``arm64`` or ``unknown``; else ``<other>``."""
    if isinstance(value, str) and value in _DEVICE_ALIASES:
        return value
    return checked(_DEVICE_MODEL, value)


def app_build(value: str | None) -> str:
    """A bundle version made of digits and dots, or ``<other>``."""
    return checked(_APP_BUILD, value)


def screen(value: str | None) -> str:
    """A screen name, or ``<other>``: one dot is allowed, a host name is not."""
    return checked(_SCREEN, value)


def type_name(value: str | None) -> str:
    """A Swift type name, or ``<other>``: a space or a path cannot pass."""
    return checked(_TYPE_NAME, value)


def coding_path(value: str | None) -> str:
    """A decoding path of field names or indexes, or ``<other>``."""
    return checked(_CODING_PATH, value)


@dataclass(frozen=True, slots=True)
class LineCounts:
    """What the engine lines of this bundle are, and what was left out."""

    selected: int
    """How many lines the selection kept."""
    skipped: int
    """How many lines were unreadable, or had no usable ``at``."""
    dropped: int
    """How many lines named a kind this format does not know."""


@dataclass(frozen=True, slots=True)
class Selection:
    """The window and the rule the engine lines were taken with.

    A named report ignores the window, so both ends are ``None`` when its
    selection found no line to give a time; the counts still say what happened.
    """

    kind: SelectionKind
    start: datetime | None
    end: datetime | None


@dataclass(frozen=True, slots=True)
class Manifest:
    """Everything the bundle says about itself; no field is free text."""

    created_at: datetime
    selection: Selection
    lines: LineCounts
    report_id: str
    app_version: str
    engine_version: str
    build_id: str
    api_version: int
    os_version: str
    install_receipt: str

    def as_json(self) -> dict[str, object]:
        """The manifest as the file inside the zip, ready to encode."""
        return {
            "format": FORMAT,
            "created_at": self.created_at.isoformat(),
            "report_id": self.report_id,
            "app_version": self.app_version,
            "engine_version": self.engine_version,
            "build_id": self.build_id,
            "api_version": self.api_version,
            "os_version": self.os_version,
            "install_receipt": self.install_receipt,
            "selection": {
                "kind": self.selection.kind,
                "from": self.selection.start.isoformat() if self.selection.start else None,
                "to": self.selection.end.isoformat() if self.selection.end else None,
            },
            "lines": {
                "selected": self.lines.selected,
                "skipped": self.lines.skipped,
                "dropped": self.lines.dropped,
            },
        }

    def encoded(self) -> bytes:
        """The manifest as one indented JSON member."""
        return (json.dumps(self.as_json(), indent=2) + "\n").encode()
