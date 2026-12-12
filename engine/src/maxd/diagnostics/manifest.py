"""The manifest of a diagnostics bundle: format 1, every string typed (task 366).

A manifest field is never plain text. Each string is one of the engine's own
values, judged against a pattern before it is written; a value that does not
match is written as ``<other>``, so the field keeps its type and the file says
that something was there that this format does not name.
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
_VERSION = re.compile(r"[0-9]{1,4}\.[0-9]{1,4}(?:\.[0-9]{1,4})?")
_BUILD = re.compile(r"[0-9a-f]{7,40}")
_OS = re.compile(r"[0-9]{1,2}(?:\.[0-9]{1,4}){1,2}")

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
    """A build id, or ``<other>``: the receipt's build id is these hex digits."""
    return checked(_BUILD, value)


def os_version(value: str | None) -> str:
    """An OS version, or ``<other>``."""
    return checked(_OS, value)


def report_id(value: str | None) -> str:
    """A report's UUID v4, or ``<other>``."""
    return checked(_UUID, value)


@dataclass(frozen=True, slots=True)
class Selection:
    """The window and the rule the engine lines were taken with."""

    kind: SelectionKind
    start: datetime
    end: datetime


@dataclass(frozen=True, slots=True)
class Manifest:
    """Everything the bundle says about itself; no field is free text."""

    created_at: datetime
    selection: Selection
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
                "from": self.selection.start.isoformat(),
                "to": self.selection.end.isoformat(),
            },
        }

    def encoded(self) -> bytes:
        """The manifest as one indented JSON member."""
        return (json.dumps(self.as_json(), indent=2) + "\n").encode()
