"""Name one element in the front window, or refuse and let the model decide.

Adapted from Freefall (github.com/walidboulanouar/freefall, commit 98e1c32),
MIT License; see maxd/LICENSE-freefall.txt.

Candidates come from ``desktop_search`` over the full window in the same
run, parsed from its lines; refs are the ones that search issued, never
coordinates. Matching is deliberately hard to steer (red-team M11: a page
can plant elements): whole folded tokens only, no prefix matching, on
title, label and description (a field's placeholder) and never on value;
a descendant of ``AXWebArea`` counts only when its label equals the name
asked for; two candidates sharing a folded name refuse whatever their
scores, so a hidden or aria-label decoy beside the real element sends
the message to the model. An ordinal ("second", "ikinci", "son") counts
only among same-role candidates in one container. Acting needs exactly
one candidate at or above the threshold, beating the runner-up by the
margin; anything else is ``None``.
"""

import re
from dataclasses import dataclass

from maxd.agent.gate.text import fold

#: Role words as the owner says them, folded, to the rendered role name.
ROLE_WORDS: dict[str, str] = {
    "button": "button", "dugme": "button", "dugmesine": "button",
    "dugmeyi": "button", "dugmesi": "button",
    "field": "textfield", "alan": "textfield", "alanina": "textfield", "alani": "textfield",
    "box": "textfield", "kutu": "textfield", "kutusu": "textfield", "kutusuna": "textfield",
    "link": "link", "baglanti": "link", "baglantisi": "link", "baglantisina": "link",
    "checkbox": "checkbox", "radio": "radio", "tab": "tab", "sekme": "tab",
    "sekmeye": "tab", "popup": "popup", "menu": "menuitem", "switch": "switch",
    "search": "searchfield", "arama": "searchfield",
}  # fmt: skip
#: Ordinal words, folded; -1 is the last of its group.
ORDINALS: dict[str, int] = {
    "first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "last": -1,
    "birinci": 1, "ikinci": 2, "ucuncu": 3, "dorduncu": 4, "besinci": 5, "son": -1,
}  # fmt: skip
_THRESHOLD, _MARGIN = 60, 20
_LINE = re.compile(
    r'^\[(a[0-9]+)\] ([a-z]+)(?: "([^"]*)")?(?: =\'[^\']*\'| =\S+| \([^)]*\))?'
    r"(?: @[0-9]+,[0-9]+ ([0-9]+)x([0-9]+))?(?: [a-z]+)*"
    r'(?:   \(in ([a-z]+) "([^"]*)"\))?$'
)


@dataclass(frozen=True, slots=True)
class Candidate:
    """One element a search issued a ref for; there is no value field."""

    ref: str
    role: str
    title: str
    label: str
    description: str
    container: str
    in_web: bool
    area: int

    @property
    def name(self) -> str:
        return self.title or self.label or self.description


def parse_search(text: str) -> tuple[Candidate, ...]:
    """The candidates in one ``desktop_search`` result, in shown order.

    A line's quoted text is the element's label (its title, else its
    description); the trailing ``(in …)`` is its nearest named ancestor,
    which is also how a web-area descendant is recognised here.
    """
    found: list[Candidate] = []
    for line in text.splitlines():
        if m := _LINE.match(line.strip()):
            ref, role, label, width, height, in_role, container = m.groups()
            found.append(Candidate(
                ref, role, label or "", label or "", "", container or "",
                in_role == "webarea", int(width or 0) * int(height or 0)))  # fmt: skip
    return tuple(found)


def query_parts(query: str) -> tuple[str, str | None, int | None]:
    """A spoken name split into (name, role word's role, ordinal)."""
    role: str | None = None
    ordinal: int | None = None
    kept: list[str] = []
    for token in fold(query).split():
        if token in ORDINALS and ordinal is None:
            ordinal = ORDINALS[token]
        elif token in ROLE_WORDS and role is None and token not in ("search", "arama"):
            role = ROLE_WORDS[token]
        else:
            kept.append(token)
    return " ".join(kept), role, ordinal


def score_candidate(name: str, candidate: Candidate) -> int:
    """How well ``candidate`` is called ``name`` (both folded): 100 for an
    exact name, 60 when every asked token is a whole token of its name,
    else 0. Title, label and description count; value never does."""
    asked = name.split()
    best = 0
    for spoken in (candidate.title, candidate.label, candidate.description):
        folded = fold(spoken)
        if folded and folded == name:
            best = max(best, 100)
        elif asked and all(token in folded.split() for token in asked):
            best = max(best, _THRESHOLD)
    return best


def match_ax(candidates: tuple[Candidate, ...], query: str) -> Candidate | None:
    """The one element ``query`` names, or ``None`` for the model."""
    name, role, ordinal = query_parts(query)
    if not name:
        return None
    scored: list[tuple[int, Candidate]] = []
    for candidate in candidates:
        if role is not None and candidate.role != role:
            continue
        score = score_candidate(name, candidate)
        if candidate.in_web and score < 100:
            continue  # web content must be named exactly, never by subset
        if score >= _THRESHOLD:
            scored.append((score, candidate))
    if not scored:
        return None
    if ordinal is not None:
        return _by_ordinal(scored, ordinal)
    names = [fold(candidate.name) for _, candidate in scored]
    if len(names) != len(set(names)):
        return None  # a shared folded name is a decoy until proven otherwise
    scored.sort(key=lambda pair: pair[0], reverse=True)
    if len(scored) > 1 and scored[0][0] - scored[1][0] < _MARGIN:
        return None
    return scored[0][1]


def _by_ordinal(scored: list[tuple[int, Candidate]], ordinal: int) -> Candidate | None:
    """The ordinal-th exact match, only within one role in one container."""
    exact = [candidate for score, candidate in scored if score == 100]
    groups = {(candidate.role, candidate.container) for candidate in exact}
    if len(groups) != 1 or not exact:
        return None
    index = ordinal - 1 if ordinal > 0 else len(exact) - 1
    return exact[index] if 0 <= index < len(exact) else None


def scroll_area(candidates: tuple[Candidate, ...]) -> Candidate | None:
    """The front window's scroll area: its largest, or ``None``."""
    areas = [candidate for candidate in candidates if candidate.role == "scrollarea"]
    return max(areas, key=lambda candidate: candidate.area) if areas else None
