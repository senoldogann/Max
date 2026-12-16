"""What the page script of the owner's Safari answers, as validated models.

The page is untrusted, so its answer is parsed here before Max reads a
field of it. A page that breaks the script answers something else, and
that is an error, never a guess.
"""

from pydantic import BaseModel, ConfigDict, Field

#: The longest a name or a value the page gives is kept.
NAME_CHARS = 160
VALUE_CHARS = 2000


class _PageModel(BaseModel):
    """A part of the page's answer: extra keys are ignored, nothing is changed."""

    model_config = ConfigDict(extra="ignore", frozen=True)


class PageElement(_PageModel):
    """One element a run can act on, or a heading, as the page states it."""

    ref: str = Field(pattern=r"^s\d{1,9}$")
    role: str = Field(max_length=40)
    name: str = Field(max_length=NAME_CHARS)
    tag: str = Field(max_length=40)
    #: ``password`` for a password input, else its autocomplete tokens: the
    #: mark that makes a field one Max never types into.
    mark: str = Field(max_length=200)
    #: Absent for a password, one-time-code, masked or card field, whose
    #: value never leaves the page; ``filled`` says whether it holds one.
    value: str | None = None
    filled: bool = False
    checked: bool | None = None
    disabled: bool = False
    focused: bool = False
    level: int | None = None
    options: tuple[str, ...] = ()


class PageRead(_PageModel):
    """A read of the tab: address, title, element list and the start of its text."""

    url: str
    title: str
    ready: str
    elements: tuple[PageElement, ...]
    more: int = Field(ge=0)
    text: str
    text_chars: int = Field(ge=0)


class StepAnswer(_PageModel):
    """What one step did, and whether the page shows its effect."""

    done: bool
    verified: bool | None = None
    detail: str = Field(max_length=400)


class ForeignReply(_PageModel):
    """The page script's answer in a tab that does not carry the run's marker."""

    foreign: bool = False


class ReadReply(_PageModel):
    ok: bool
    page: PageRead | None = None
    error: str | None = None


class StepReply(_PageModel):
    ok: bool
    step: StepAnswer | None = None
    url: str | None = None
    error: str | None = None


class PlaceReply(_PageModel):
    """Where the tab is: its address, its load state, the start of its text."""

    ok: bool
    url: str = ""
    ready: str = ""
    text: str = ""
    error: str | None = None


class TabPin(_PageModel):
    """The tab a run's Safari steps go to, and the address Max last saw there.

    A step goes there only while the tab still shows that address, so a
    tab the owner moved or a page that navigated on its own is read
    again before it is acted on. A window and an index name a place, not
    a tab: the tab is the run's only while it carries ``token``, the
    marker the page script keeps in it, so an index that shifted onto
    another tab of the owner's is refused (task 634 review).
    """

    window: int
    tab: int = Field(ge=1)
    url: str
    #: The run's marker in the tab; empty matches no tab.
    token: str = ""
    #: A digest of the window's other tabs when the run last reached its
    #: own: the only proof Max takes that an unmarked tab (one that went
    #: to another site) is still the run's.
    layout: str = ""
    #: Whether Max opened the tab for this run and may load another page
    #: in it; the owner's own tab, where a read started, is never loaded over.
    opened: bool = False
    #: Whether the tab has carried ``token`` since it was opened. A tab
    #: Max just opened is marked by its first takeover and stays
    #: ``opened``; a marked tab that is taken over again loses
    #: ``opened``, since a twin of the owner's on the same address could
    #: stand in its place (recheck-634-r2).
    marked: bool = False


def clipped(text: str, limit: int) -> str:
    """``text`` on one line, at most ``limit`` characters."""
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else f"{flat[: limit - 1]}…"
