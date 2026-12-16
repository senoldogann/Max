"""A takeover the desk refuses, and a reused tab after a cross-site load
(recheck-634-r3)."""

import json
from dataclasses import dataclass

import pytest
from test_safari_desk import FakeSafari, RacingSafari, Tab
from test_safari_desk import _allowed as _allowed  # pyright: ignore[reportPrivateUsage]
from test_safari_desk import _async as _async  # pyright: ignore[reportPrivateUsage]

from maxd.safari.desk import SafariDesk, SafariError


@_async
async def test_a_refused_takeover_never_marks_the_owner_tab_when_tabs_were_closed() -> None:
    """Found in recheck-634-r3 (must-fix 1): the takeover call ran the page script,
    which marks the tab, before the window's tabs were compared, so when the owner
    closed a tab to the left the owner's twin on the run's address got the run's
    marker; the next read ran in it and safari_open loaded over it."""
    safari = RacingSafari()
    desk = SafariDesk(safari)
    await desk.open("run-1", "https://b.example/", _allowed)
    safari.tabs.append(Tab("https://b.example/"))  # the owner's twin, to its right
    owner = safari.tabs[3]
    await desk.read("run-1", 250, 6000, _allowed)
    safari.tabs[2].mark = None  # the run's tab lost its marker
    safari.hook = lambda s: s.tabs.pop(0)  # the owner closes tab 1 meanwhile
    with pytest.raises(SafariError) as lost:
        await desk.read("run-1", 250, 6000, _allowed)
    assert lost.value.code == "tab_lost"
    assert owner.mark is None
    with pytest.raises(SafariError):
        await desk.read("run-1", 250, 6000, _allowed)
    again = await desk.open("run-1", "https://c.example/", _allowed)
    assert owner.url == "https://b.example/"
    assert again.tab == len(safari.tabs) and safari.tabs[-1].url == "https://c.example/"


@_async
async def test_a_refused_takeover_never_leaves_a_usable_marker_on_the_owner_tab() -> None:
    """Found in recheck-634-r3 (must-fix 1): when the tab count held but the other
    tabs changed, the takeover call marked the owner's twin and was refused, yet
    the run kept its token; the next read was taken in the owner's tab, and
    safari_open loaded over it."""
    safari = RacingSafari()
    desk = SafariDesk(safari)
    await desk.open("run-1", "https://b.example/", _allowed)
    safari.tabs.append(Tab("https://b.example/"))
    owner = safari.tabs[3]
    await desk.read("run-1", 250, 6000, _allowed)
    safari.tabs[2].mark = None

    def close_and_open(s: FakeSafari) -> None:
        s.tabs.pop(0)
        s.tabs.append(Tab("https://owner.example/new"))

    safari.hook = close_and_open
    with pytest.raises(SafariError) as lost:
        await desk.read("run-1", 250, 6000, _allowed)
    assert lost.value.code == "tab_lost"
    with pytest.raises(SafariError) as again_lost:
        await desk.read("run-1", 250, 6000, _allowed)
    assert again_lost.value.code == "tab_lost"
    again = await desk.open("run-1", "https://c.example/", _allowed)
    assert owner.url == "https://b.example/"
    assert again.tab == len(safari.tabs) and safari.tabs[-1].url == "https://c.example/"


@dataclass
class CrossSiteSafari(FakeSafari):
    """Loading another site in a tab drops its marker, as sessionStorage does."""

    def open(self, argv: tuple[str, ...]) -> str:
        said = super().open(argv)
        if json.loads(said).get("same"):
            self.tabs[int(argv[4]) - 1].mark = None
        return said


@_async
async def test_a_reused_tab_taken_over_after_a_cross_site_load_is_not_loaded_over() -> None:
    """Found in recheck-634-r3 (nit 1): open kept a reused tab as unmarked, so the
    takeover after a cross-site load kept it ``opened``; a twin of the owner's on
    that address could then be loaded over."""
    safari = CrossSiteSafari()
    desk = SafariDesk(safari)
    await desk.open("run-1", "https://b.example/", _allowed)
    await desk.read("run-1", 250, 6000, _allowed)
    pin = await desk.open("run-1", "https://c.example/", _allowed)
    assert pin.tab == 3
    assert pin.opened is False
