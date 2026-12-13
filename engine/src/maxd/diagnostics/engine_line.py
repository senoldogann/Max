"""One sink line judged against the type its own dataclass declares (task 366).

The export projects a line back to the fields of its kind, and then checks every
kept value: a closed set (a ``Literal``, ``ErrorCode``, ``ApprovalCategory`` or
``ApprovalResolution``) keeps a value that is in it, a number keeps a number
(``True`` is not one), ``None`` is kept only where the field allows it, and a
string goes through the field's pattern from
:mod:`maxd.diagnostics.manifest`.

So a damaged, hand-edited or newer writer's value never leaves the Mac as it
is: the field keeps its place with ``<other>``, and ``engine-lines.jsonl`` and
``errors.json`` agree on an unknown code.
"""

import types
from collections.abc import Callable
from typing import Literal, TypeAliasType, Union, get_args, get_origin, get_type_hints

from maxd.diagnostics.lines import LINES
from maxd.diagnostics.manifest import (
    OTHER,
    identifier,
    model_name,
    provider_name,
    route,
    run_id,
    tool_name,
)
from maxd.diagnostics.sink import kind_name

type Line = dict[str, object]
"""One sink line with its ``at`` and ``kind``, and the fields of its kind."""

type Checker = object
"""A field's declared type, as :func:`typing.get_type_hints` reads it."""

STRING_CHECKS: dict[str, Callable[[str | None], str]] = {
    "request_id": identifier,
    "run_id": run_id,
    "route": route,
    "tool": tool_name,
    "provider": provider_name,
    "model": model_name,
}
"""The pattern each string field is judged by; a field beside them keeps no string."""

LINE_FIELDS: dict[str, frozenset[str]] = {
    kind_name(kind): frozenset(get_type_hints(kind)) for kind in LINES
}
"""The fields each line kind writes; a field beside them is not copied."""


def _resolve(annotation: object) -> object:
    """The type behind a ``type`` alias such as ``RunID`` or ``StepOutcome``."""
    while isinstance(annotation, TypeAliasType):
        annotation = annotation.__value__
    return annotation


FIELD_TYPES: dict[str, dict[str, Checker]] = {
    kind_name(kind): {name: _resolve(read) for name, read in get_type_hints(kind).items()}
    for kind in LINES
}
"""The declared type of each field of each line kind, aliases resolved."""


def _literal(annotation: object) -> tuple[object, ...] | None:
    """The values of a ``Literal`` annotation, or ``None`` when it is not one."""
    if get_origin(annotation) is Literal:
        return get_args(annotation)
    return None


def _number(annotation: object, value: object) -> bool:
    """Whether ``value`` is a number of ``annotation``'s kind; a bool is never one."""
    if isinstance(value, bool):
        return False
    if annotation is int:
        return isinstance(value, int)
    if annotation is float:
        return isinstance(value, (int, float))
    return False


def _allowed_multiple(annotation: object, value: object) -> bool:
    """Whether ``value`` fits one of a union's members; ``None`` fits its member."""
    if value is None:
        return type(None) in get_args(annotation)
    return any(_allowed(member, value) for member in get_args(annotation))


def _is_union(annotation: object) -> bool:
    """Whether ``annotation`` is ``A | B`` or ``typing.Optional[A]``."""
    return isinstance(annotation, types.UnionType) or get_origin(annotation) is Union


def _allowed(annotation: object, value: object) -> bool:
    """Whether ``value`` fits the declared type ``annotation``."""
    if _is_union(annotation):
        return _allowed_multiple(annotation, value)
    literal = _literal(annotation)
    if literal is not None:
        return value in literal
    if annotation is str:
        return isinstance(value, str)
    return _number(annotation, value)


def _checked(field: str, annotation: object, value: object) -> object:
    """``value`` when it fits its field, and ``<other>`` when it does not."""
    if annotation is str:
        check = STRING_CHECKS.get(field)
        if check is None or not isinstance(value, str):
            return OTHER
        return check(value)
    return value if _allowed(annotation, value) else OTHER


def project(line: Line) -> Line | None:
    """``line`` with only the fields its kind names and every value checked."""
    kind = line.get("kind")
    if not isinstance(kind, str):
        return None
    names = LINE_FIELDS.get(kind)
    if names is None:
        return None
    types = FIELD_TYPES[kind]
    kept = {name: _checked(name, types[name], line[name]) for name in names if name in line}
    return {"at": line.get("at"), "kind": kind, **kept}
