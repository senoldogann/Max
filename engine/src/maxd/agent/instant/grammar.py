"""Instant commands: a small English/Turkish grammar matched before any model call.

Adapted from Freefall (github.com/walidboulanouar/freefall, commit 98e1c32),
MIT License; see maxd/LICENSE-freefall.txt.

Only these kinds exist, in both languages: open <app> | <app>'yi aç; focus
<app> | <app>'ye odaklan (also "switch to <app>", "<app>'ye geç"); next/
previous tab | sonraki/önceki sekme; new tab | yeni sekme; zoom in|out |
yakınlaştır/uzaklaştır; click <element> | <element>'e tıkla; type '<text>'
into <element> | <element>'e '<text>' yaz (the text must be quoted, so an
unquoted "type a reply to Anna" is the model's); scroll down|up |
aşağı|yukarı kaydır. The chord forms are a fixed allowlist, not a chord
grammar: ctrl+tab, ctrl+shift+tab, cmd+t ("press cmd+t", "cmd+t'ye bas"),
cmd+= and cmd+- are the only chords. Every other chord, every single key
(Return, Enter, Delete, Backspace included) and "again" return None.
Element names keep any role or ordinal words ("the second Save button");
``resolve.py`` reads those and refuses anything it cannot name uniquely,
which sends the message to the model instead.

A polite question is a request: "can you open Safari?" and "Safari'yi açar
mısın?" match. A genuine question ("did you open Safari?", "Safari'yi açtın
mı?", a bare "open Safari?") returns None, as do negatives, past tense,
conditionals and reported speech. Anything else goes to the model. Nothing
is wired to execution yet.
"""

import re
from dataclasses import dataclass
from typing import Literal

Kind = Literal["open", "focus", "next_tab", "previous_tab", "new_tab", "zoom_in", "zoom_out",
               "click", "fill", "scroll_down", "scroll_up"]  # fmt: skip
_MAX_PHRASE, _MAX_NAME = 120, 60
# The whole chord allowlist: canonical keys -> kind. Aliases fold onto these.
_CHORDS: dict[tuple[str, ...], Kind] = {
    ("control", "tab"): "next_tab", ("control", "shift", "tab"): "previous_tab",
    ("cmd", "t"): "new_tab", ("cmd", "="): "zoom_in", ("cmd", "-"): "zoom_out",
}  # fmt: skip
_ALIASES = {"command": "cmd", "ctrl": "control", "option": "alt", "+": "="}


def _rx(pattern: str) -> re.Pattern[str]:
    return re.compile(pattern, re.I)


# Words that make a phrase a task for the model rather than an instant command.
_TASKY_EN = _rx(r"\b(and|then|in|into|on|onto|to|with|for|from|at|about|after|before|until"
                r"|so|that|which|if|when|while|once|not|never|no)\b|[,;:!?]")  # fmt: skip
_TASKY_TR = _rx(r"\b(ve|sonra|için|ile|ama|fakat|çünkü|eğer|ki|de|da|bir|şey|bana|benim"
                r"|yarın|bugün|modu|açıp|değil|dedi|hiç|asla|sakın)\b|[,;:!?]")  # fmt: skip
_ARTICLE = _rx(r"^(a|an|the|my|some|this|that|new)\b")
_NAME = re.compile(r"^[\w .'&+~/-]+$", re.UNICODE)
_POLITE = _rx(r"^(?:please\s+|hey\s+max[,\s]+|max[,\s]+|(?:can|could|would)\s+you\s+|lütfen\s+)+")
_POLITE_MARKER = _rx(r"^(?:please|(?:can|could|would)\s+you|lütfen)\b|\b(?:please|lütfen)$")
# Turkish polite request: "<stem>ar/er/ır/ir mısın/misin?" or "<stem>abilir misin?".
_POLITE_TR = _rx(r"^(.+?)(?:abilir|ebilir|ar|er|ır|ir|ur|ür)\s+"
                 r"(?:mısın|misin|musun|müsün|mısınız|misiniz|musunuz|müsünüz)\s*\??$")  # fmt: skip
_TAB = _rx(r"^(?:(?:go|switch|open)\s+(?:to\s+)?)?(?:the\s+)?(next|previous|prev)\s+tab$"
           r"|^(?:bir\s+)?(sonraki|önceki)\s+sekme(?:ye\s+geç|yi\s+aç)?$")  # fmt: skip
_NEW_TAB = _rx(r"^(?:open\s+(?:a\s+)?)?new\s+tab$|^yeni\s+sekme(?:\s+aç)?$")
_ZOOM = _rx(r"^zoom\s+(in|out)$|^(?:biraz\s+)?(yakınlaştır|uzaklaştır)(?:\s+biraz)?$")
_OPEN_EN, _FOCUS_EN = _rx(r"^open\s+(.+)$"), _rx(r"^(?:focus(?:\s+on)?|switch\s+to)\s+(.+)$")
# Turkish object/dative suffix: Safari'yi, Notlar'ı, Safari'ye, cmd+t'ye (press).
_SUFFIX = r"(?:['’](?:yi|yı|yu|yü|ye|ya|i|ı|u|ü|e|a))?"
_OPEN_TR = _rx(rf"^(.+?){_SUFFIX}\s+aç$")
_FOCUS_TR = _rx(rf"^(.+?){_SUFFIX}\s+(?:odaklan|geç)$")
_PRESS_EN = _rx(r"^press\s+(.+)$")
_PRESS_TR = _rx(rf"^(.+?){_SUFFIX}\s+(?:tuşuna\s+|tuşlarına\s+)?bas$")
_SCROLL = _rx(r"^(?:scroll\s+(down|up)(?:\s+a\s+little)?|(aşağı|yukarı)\s+kaydır"
              r"(?:\s+biraz)?)$")  # fmt: skip
_CLICK_EN = _rx(r"^click(?:\s+on)?\s+(.+)$")
_CLICK_TR = _rx(rf"^(.+?){_SUFFIX}\s+tıkla$")
_QUOTE = "['\"\u2018\u2019\u201c\u201d]"
_QUOTED = _QUOTE + "([^" + _QUOTE[1:] + "+)" + _QUOTE
_FILL_EN = _rx(rf"^(?:type|write|enter)\s+{_QUOTED}\s+(?:into|in)\s+(.+)$")
_FILL_TR = _rx(rf"^(.+?){_SUFFIX}\s+{_QUOTED}\s+yaz$")
_NOT_APPS = {"tab", "window", "it", "this", "that", "sekme", "pencere", "onu", "bunu", "şunu",
             "yeni sekme", "yeni pencere", "next tab", "previous tab", "new tab"}  # fmt: skip


@dataclass(frozen=True)
class InstantIntent:
    """One matched instant command; the field a kind does not use is None."""

    kind: Kind
    text: str | None
    keys: tuple[str, ...] | None
    value: str | None


def _fold(text: str) -> str:
    """Lowercase with Turkish dotted/dotless i kept distinct."""
    return text.replace("İ", "i").replace("I", "ı").lower()


def _clean(text: str) -> str | None:
    """Strip politeness; None for a question that is not a polite request."""
    s, polite = text.strip(), False
    if m := _POLITE_TR.match(s):
        s, polite = m.group(1).strip(), True
    polite = polite or bool(_POLITE_MARKER.search(_fold(s)))
    s = re.sub(r"\s+(?:please|lütfen)$", "", _POLITE.sub("", s), flags=re.I).strip()
    if s.endswith("?"):
        if not polite:
            return None
        s = s[:-1].strip()
    return None if "?" in s else s.rstrip(" .!").strip()


def _app_intent(kind: Kind, name: str, turkish: bool) -> InstantIntent | None:
    if turkish:
        name = re.sub(r"\s+uygulamas[ıi](?:n[ıi])?$", "", name, flags=re.I).strip()
        name = re.sub(r"(?<=.{3})(?:yi|yı|yu|yü)$", "", name, flags=re.I).strip()
    else:
        name = re.sub(r"^(the|my)\s+", "", name, flags=re.I).strip()
        name = re.sub(r"\s+(app|application|folder)$", "", name, flags=re.I).strip()
    tasky = _TASKY_TR if turkish else _TASKY_EN
    bad = (not name or len(name) > _MAX_NAME or len(name.split()) > 4 or not _NAME.match(name)
           or _ARTICLE.match(name) or tasky.search(_fold(name) if turkish else name)
           or _fold(name) in _NOT_APPS)  # fmt: skip
    return None if bad else InstantIntent(kind, name, None, None)


def _element_intent(kind: Kind, name: str, value: str | None) -> InstantIntent | None:
    """A click/fill target name, kept whole for ``resolve.py`` to judge."""
    name = re.sub(r"^(the|my)\s+", "", name.strip(), flags=re.I).strip()
    # No tasky-word check: "Sign in" is a real button, and a name that
    # matches nothing uniquely is refused by resolve.py to the model.
    bad = (not name or len(name) > _MAX_NAME or len(name.split()) > 6
           or not _NAME.match(name) or _fold(name) in _NOT_APPS)  # fmt: skip
    if value is not None and (not value.strip() or len(value) > 200):
        return None
    return None if bad else InstantIntent(kind, name, None, value)


def _chord_intent(raw: str) -> InstantIntent | None:
    """A pressed chord, only if it is exactly one of the allowlisted five."""
    chord = re.sub(r"\s+(key|keys)$", "", re.sub(r"^the\s+", "", raw.strip(), flags=re.I),
                   flags=re.I).strip()  # fmt: skip
    words = tuple(_ALIASES.get(w, w) for w in re.split(r"[+\s]+", chord.lower()) if w)
    kind = _CHORDS.get(words)
    return InstantIntent(kind, None, words, None) if kind else None


def _chord_kind(kind: Kind) -> InstantIntent:
    return InstantIntent(kind, None, next(k for k, v in _CHORDS.items() if v == kind), None)


def match(text: str) -> InstantIntent | None:
    """The instant command `text` asks for, or None (send it to the model)."""
    if "\n" in text.strip() or len(text) > _MAX_PHRASE:
        return None
    s = _clean(text)
    if not s:
        return None
    low = _fold(s)
    if m := _TAB.match(low):
        nxt = m.group(1) == "next" or m.group(2) == "sonraki"
        return _chord_kind("next_tab" if nxt else "previous_tab")
    if _NEW_TAB.match(low):
        return _chord_kind("new_tab")
    if m := _ZOOM.match(low):
        return _chord_kind("zoom_in" if m.group(1) == "in" or m.group(2) == "yakınlaştır"
                           else "zoom_out")  # fmt: skip
    if m := _PRESS_EN.match(s) or _PRESS_TR.match(s):
        return _chord_intent(m.group(1))
    if m := _SCROLL.match(low):
        down = m.group(1) == "down" or m.group(2) == "aşağı"
        return InstantIntent("scroll_down" if down else "scroll_up", None, None, None)
    if m := _FILL_EN.match(s):
        return _element_intent("fill", m.group(2), m.group(1))
    if m := _FILL_TR.match(s):
        return _element_intent("fill", m.group(1), m.group(2))
    if m := _CLICK_EN.match(s) or _CLICK_TR.match(s):
        return _element_intent("click", m.group(1), None)
    app_patterns: tuple[tuple[re.Pattern[str], Kind, bool], ...] = (
        (_OPEN_EN, "open", False), (_FOCUS_EN, "focus", False),
        (_OPEN_TR, "open", True), (_FOCUS_TR, "focus", True))  # fmt: skip
    for pattern, kind, turkish in app_patterns:
        if m := pattern.match(s):
            return _app_intent(kind, m.group(1).strip(), turkish)
    return None
