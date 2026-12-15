"""Breaking differences the lead accepted against one baseline tag (task 561).

The contract gate (task 365) excuses a new response value only through
the open-fields list read from the baseline tag itself. A field the
tag's list does not name, but whose type in the tag's build already
decodes an unknown value without failing the row, has no other way
through short of an API bump. ``engine/accepted-contract-exceptions.json``
records each such difference once, with the tag it holds against and a
reason naming the task and the tag-side proof (file:line).

The rules keep it narrow. An entry names one breaking difference exactly
(its tag, its pair and the classifier's detail line). It never excuses an
unclassified difference, nor one against another tag. An entry for the
baseline tag that matches no breaking difference fails the gate, so the
list cannot carry stale excuses. Entries for an older tag are ignored once
a newer tag is the baseline.
"""

import json
from dataclasses import dataclass
from pathlib import Path

from maxd.json_types import JsonValue
from support.api_compat import Difference

EXCEPTIONS_PATH = "engine/accepted-contract-exceptions.json"
_KEYS = frozenset({"tag", "pair", "detail", "reason"})


@dataclass(frozen=True)
class GateException:
    tag: str
    pair: str
    detail: str
    reason: str


def parse(raw: JsonValue) -> tuple[GateException, ...]:
    """The entries, each exactly the four keys, all nonempty strings.

    The reason must name a task, so every excuse says who decided it.
    """
    assert isinstance(raw, list), f"{EXCEPTIONS_PATH} must be a JSON list"
    entries: list[GateException] = []
    for item in raw:
        assert isinstance(item, dict) and set(item) == _KEYS, (
            f"{EXCEPTIONS_PATH} entry must have exactly {sorted(_KEYS)}: {item!r}"
        )
        values = {key: item[key] for key in _KEYS}
        assert all(isinstance(value, str) and value.strip() for value in values.values()), (
            f"{EXCEPTIONS_PATH} entry values must be nonempty strings: {item!r}"
        )
        reason = str(values["reason"])
        assert "task " in reason, f"{EXCEPTIONS_PATH} reason must name a task: {item!r}"
        entries.append(
            GateException(str(values["tag"]), str(values["pair"]), str(values["detail"]), reason)
        )
    return tuple(entries)


def load(repo: Path) -> tuple[GateException, ...]:
    """HEAD's entries: the excuse is this tree's decision, like a bump."""
    parsed: JsonValue = json.loads((repo / EXCEPTIONS_PATH).read_text(encoding="utf-8"))
    return parse(parsed)


def excuse(
    differences: list[Difference], tag: str, entries: tuple[GateException, ...]
) -> list[Difference]:
    """``differences`` without the breaking ones an entry for ``tag`` names exactly."""
    listed = {(entry.pair, entry.detail) for entry in entries if entry.tag == tag}
    return [
        item
        for item in differences
        if not (item.verdict == "breaking" and (item.pair, item.detail) in listed)
    ]


def stale(differences: list[Difference], tag: str, entries: tuple[GateException, ...]) -> list[str]:
    """A failure per entry for ``tag`` that matches no breaking difference."""
    found = {(item.pair, item.detail) for item in differences if item.verdict == "breaking"}
    return [
        f"{EXCEPTIONS_PATH} lists ({entry.pair}) {entry.detail} against {tag}, "
        "which the gate no longer reports; drop the entry"
        for entry in entries
        if entry.tag == tag and (entry.pair, entry.detail) not in found
    ]
