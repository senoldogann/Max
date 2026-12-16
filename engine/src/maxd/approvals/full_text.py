"""Full-text approval rows and the capability that may receive them (task 361).

A memory write's ``Text``/``Adds``/``Removes`` text rides verbatim in
``full_text``, bounded by the stored field's maximum; ``details``
keeps the 280-character excerpt. Only a client declaring the
capability receives ``full_text`` — an older app would show the whole
text with Allow already enabled, so it never sees the field, and the
task 319 card-fit refusal is unchanged. The optional field is
compatible for both app/engine pairs; no detail kind value is added.
"""

from collections.abc import Iterable, Mapping

#: One row's bound: the stored field's 64 KiB cap. Over it, the write
#: is refused before the gate, never silently cut.
FULL_TEXT_LIMIT = 64 * 1024

#: Comma-separated capability header; ``approval-full-text`` says the
#: client gates Allow behind reading a ``full_text`` row whole.
CAPABILITY_HEADER = "x-max-capabilities"
FULL_TEXT_CAPABILITY = "approval-full-text"


def supports_full_text(headers: Mapping[str, str]) -> bool:
    """Whether this request's client declared the full-text capability."""
    declared = {part.strip() for part in headers.get(CAPABILITY_HEADER, "").split(",")}
    return FULL_TEXT_CAPABILITY in declared


def full_text_value(lines: Iterable[str]) -> str:
    """Diff lines as one verbatim full-text row value."""
    return "\n".join(lines)
