"""The typed input and output of the desktop view pipeline.

The PyObjC adapter (written later, on the Mac) reads an application's accessibility tree and
hands it over as :class:`AxNode` values; everything in this package is a pure function over
those values, so it builds and tests without a Mac. No ``AXUIElement`` call lives here.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from types import MappingProxyType

from maxd.desktop.view.scopes import ScopeIndex

INTERACTIVE_ROLES: frozenset[str] = frozenset(
    {
        "AXButton",
        "AXCheckBox",
        "AXRadioButton",
        "AXTextField",
        "AXTextArea",
        "AXComboBox",
        "AXPopUpButton",
        "AXMenuButton",
        "AXMenuItem",
        "AXMenuBarItem",
        "AXLink",
        "AXSlider",
        "AXTab",
        "AXSwitch",
        "AXDisclosureTriangle",
        "AXIncrementor",
        "AXSearchField",
    }
)

SECURE_SUBROLE: str = "AXSecureTextField"


@dataclass(frozen=True, slots=True)
class Frame:
    """An element's rectangle in screen points, as the accessibility API reports it."""

    x: float
    y: float
    width: float
    height: float

    def center(self) -> tuple[float, float]:
        return (self.x + self.width / 2, self.y + self.height / 2)

    def intersects(self, other: "Frame") -> bool:
        return (
            self.x < other.x + other.width
            and other.x < self.x + self.width
            and self.y < other.y + other.height
            and other.y < self.y + self.height
        )


@dataclass(frozen=True, slots=True)
class AxNode:
    """One accessibility element as the adapter read it, with its children.

    ``value`` is the raw ``AXValue``: text for fields, a number for toggles, sliders and
    progress indicators, ``None`` when the element has none. ``actions`` holds the names the
    element supports (``AXPress``, ``AXShowMenu``, ...). A secure field's value is dropped by
    :func:`~maxd.desktop.view.build.build_view` and never reaches a view. ``key`` is the
    element's identity across reads, supplied by the adapter (CFHash plus pointer equality
    of the ``AXUIElement``): equal keys mean the same element, so its ref stays stable
    across builds. Keys must be unique within one tree.
    """

    role: str
    key: int
    subrole: str = ""
    title: str = ""
    value: str | float | None = None
    description: str = ""
    enabled: bool = True
    focused: bool = False
    frame: Frame | None = None
    actions: tuple[str, ...] = ()
    children: tuple["AxNode", ...] = ()

    def secure(self) -> bool:
        return self.subrole == SECURE_SUBROLE


@dataclass(frozen=True, slots=True)
class ViewLimits:
    """How much of a tree one view may carry, and in what units it is rendered.

    The walk is bounded by ``max_nodes`` emitted nodes and ``max_depth`` tree levels (Dot's
    1,500 and 40). ``clip`` drops subtrees outside it (scrolled-away rows, hidden panes);
    ``scale`` converts screen points to the model units of the rendered coordinates;
    ``max_chars`` is the most text one rendered view may carry. Refs come from the
    :class:`RefTable` the caller threads through builds, not from these limits.
    """

    max_nodes: int = 1500
    max_depth: int = 40
    max_chars: int = 12000
    scale: float = 1.0
    clip: Frame | None = None


@dataclass(frozen=True, slots=True)
class RefTable:
    """Which ref each element key was given, and the next ref nobody has had yet.

    The caller owns one table per conversation and threads it through every build:
    ``view, refs = build_view(root, limits, refs)``, starting from an empty ``RefTable()``.
    An element seen before keeps its ref wherever it moves in the tree; a new element
    takes ``next_ref``. The caller may drop the entries of elements the latest view no
    longer shows (the desktop service keeps only the visible keys), but ``next_ref`` is
    kept, so refs are never reused and a ref the model read in an earlier view can never
    come to name a different element.
    """

    by_key: Mapping[int, int] = field(default_factory=lambda: MappingProxyType({}))
    next_ref: int = 1


@dataclass(frozen=True, slots=True)
class ViewNode:
    """One element of a built view: its stable ref (``a12`` when rendered), the label and value
    the model reads, and its indent in the pruned tree. ``holds`` and ``acting`` are set only
    on skeleton nodes: how many elements the region holds and how many can be acted on."""

    ref: int
    key: int
    role: str
    subrole: str
    label: str
    value: str
    frame: Frame | None
    enabled: bool
    focused: bool
    indent: int
    actions: tuple[str, ...]
    holds: int | None = None
    acting: int | None = None

    def secure(self) -> bool:
        return self.subrole == SECURE_SUBROLE


@dataclass(frozen=True, slots=True)
class DesktopView:
    """A pruned accessibility tree in reading order, ready to render, skeletonise or diff.

    ``truncated`` says the walk stopped at ``max_nodes`` with tree left over, so the model
    knows to narrow the view instead of trusting it as complete.
    """

    nodes: tuple[ViewNode, ...]
    truncated: bool
    limits: ViewLimits
    scopes: ScopeIndex


def redacted_view(view: DesktopView, redact: Callable[[str], str]) -> DesktopView:
    """``view`` with every label and value passed through ``redact`` in full.

    Rendering clips a label or value to a few dozen characters, so a filled
    secret must be redacted before that clip: redacting the clipped line
    afterwards misses a secret longer than the clip and shows its prefix
    (task 639). The service redacts only the copy it presents; the view it
    holds keeps the read labels, which an act's identity check compares.
    """
    nodes = tuple(
        replace(node, label=redact(node.label), value=redact(node.value)) for node in view.nodes
    )
    return replace(view, nodes=nodes)
