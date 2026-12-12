"""Characters that render as nothing, or as blank space, in stored text.

One pure rule, shared by the approval-card check and the system prompt
(task 319 round 2): a default-ignorable or blank-rendering code point
can spell a hidden instruction inside text the owner reads as plain
words -- variation selectors after an emoji are the proven case -- so a
tainted write containing one is refused before the card, and the prompt
copy of SOUL.md and MEMORY.md strips the same set, so text stored
before the check existed, or written by hand, cannot carry it either.
"""

#: The hidden ranges, inclusive: soft hyphen, combining grapheme
#: joiner, Arabic letter mark, Hangul fillers, Khmer inherent vowels,
#: Mongolian variation selectors, zero-width and direction characters,
#: word joiner and invisible operators, the blank Braille pattern, the
#: Hangul filler, variation selectors, the byte order mark, the
#: halfwidth Hangul filler, interlinear annotation anchors, shorthand
#: format controls, musical format controls, and the tags and variation
#: selectors supplement.
_HIDDEN_RANGES: tuple[tuple[int, int], ...] = (
    (0x00AD, 0x00AD),
    (0x034F, 0x034F),
    (0x061C, 0x061C),
    (0x115F, 0x1160),
    (0x17B4, 0x17B5),
    (0x180B, 0x180F),
    (0x200B, 0x200F),
    (0x202A, 0x202E),
    (0x2060, 0x206F),
    (0x2800, 0x2800),
    (0x3164, 0x3164),
    (0xFE00, 0xFE0F),
    (0xFEFF, 0xFEFF),
    (0xFFA0, 0xFFA0),
    (0xFFF0, 0xFFF8),
    (0x1BCA0, 0x1BCA3),
    (0x1D173, 0x1D17A),
    (0xE0000, 0xE0FFF),
)


def is_hidden_character(char: str) -> bool:
    """Whether ``char`` is default-ignorable or blank-rendering."""
    code = ord(char)
    return any(first <= code <= last for first, last in _HIDDEN_RANGES)


def strip_hidden_characters(text: str) -> str:
    """``text`` without its hidden characters; visible text is unchanged."""
    return "".join(char for char in text if not is_hidden_character(char))
