"""Integration tests: a download's recorded origin cannot be talked
around (task 398, t3's review of PR #455).

The first cut credited a ``blob:`` or ``data:`` download to the top
page's URL, so one made inside a cross-origin iframe on site A, under
site B's page, counted as site B's and could be uploaded back to B
with no card; and it keyed the origin by file name alone, so a
download renamed over another download's name inherited that name's
origin. A ``blob:`` download is credited to the origin inside its
URL, a ``data:`` one to no site ever -- not even when every frame in
the tab is one site's, because another window can navigate an
adopted popup to a ``data:`` download while the popup still shows
that site -- and the record is trusted only for
the file identity (device and inode) it was recorded for. A download
URL that redirects to another site is credited to the site that
served the file. Split from ``test_browser_upload_origin.py`` for
the 400-line limit; the two-site fixture lives in
``support.browser_origin``.
"""

import asyncio
from pathlib import Path

from maxd.agent.run_context import RunContext
from maxd.agent.tools.browser import BrowserTools
from maxd.agent.tools.browser_files import BrowserFileTools
from maxd.agent.tools.registry import ToolResult
from maxd.approvals.types import Approval
from support.browser_origin import chosen as _chosen
from support.browser_origin import download_statement as _download
from support.browser_origin import open_attachment as _open
from support.browser_origin import serve_pair as _serve_pair
from support.browser_origin import start_upload as _start_upload
from support.browser_verify import make_service, ref
from support.policy_fixture import PolicyFixture


async def _click_download(
    tools: BrowserTools, run: RunContext, origin: str, link: str, filename: str
) -> None:
    """Navigate to ``origin`` and click the ``link`` download, waiting
    for a cross-origin iframe's links to reach the view."""
    navigated = await tools.navigate(run, {"url": origin + "/"})
    assert not navigated.is_error, navigated.text
    async with asyncio.timeout(5):
        while link not in (looked := await tools.look(run, {})).text:
            await asyncio.sleep(0.05)
    acted = await tools.act(
        run, {"steps": [{"action": "click", "ref": ref(looked.text, "link", link)}]}
    )
    assert not acted.is_error, acted.text
    assert f'downloaded a file: "{filename}"' in acted.text, acted.text


async def _expect_ask(fixture: PolicyFixture, asking: asyncio.Task[ToolResult]) -> Approval:
    """The pending card for ``asking``; fails at once, not after a
    timeout, when the upload went through with no card."""
    async with asyncio.timeout(5):
        while not asking.done() and not fixture.store.list(["pending"], 10):
            await asyncio.sleep(0.01)
    pending = fixture.store.list(["pending"], 10)
    assert pending, "the upload was delivered with no approval card"
    assert not asking.done()
    return pending[0]


def test_a_blob_download_in_a_cross_origin_iframe_asks_at_the_top_site(
    tmp_path: Path,
) -> None:
    """Task 398 review: site A's iframe, under site B's page, makes a
    blob: download. It was credited to the top page (B), so uploading
    it to B went with no card. The origin inside the blob: URL is A:
    back to A it stays silent, to B it asks naming A."""

    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 10)
        service = make_service(tmp_path)
        tools = BrowserTools(service, fixture.gate)
        files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
        with _serve_pair() as (site_a, site_b):
            try:
                full_auto = fixture.run("full_auto")
                await _click_download(tools, full_auto, site_b, "Get blob", "blob.csv")
                attachment = await _open(tools, full_auto, site_a)
                mine = await files.upload(full_auto, {"files": ["blob.csv"], "ref": attachment})
                assert not mine.is_error, mine.text
                assert fixture.store.list(["pending", "allowed"], 10) == []
                asking = await _start_upload(files, tools, full_auto, site_b, "blob.csv")
                approval = await _expect_ask(fixture, asking)
                assert await _chosen(service, full_auto) == "nothing chosen"
                rows = {row.label: row.value for row in approval.details}
                assert rows["Site"] == site_b
                assert rows["Downloaded from"] == site_a
                assert rows["Files"] == "blob.csv"
                assert (
                    fixture.broker.decide(approval.id, False, fixture.device_id, None) is not None
                )
                assert (await asking).is_error
                assert await _chosen(service, full_auto) == "nothing chosen"
            finally:
                await service.close()

    asyncio.run(run())


def test_a_data_download_in_a_cross_origin_iframe_asks_as_unknown(
    tmp_path: Path,
) -> None:
    """Task 398 review: a data: download has no serving site and its
    URL names none, so crediting it to the top page (B) let site A's
    iframe hand B a file B could take back unasked. Its origin is
    unknown now: uploading it to B asks, saying so."""

    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 10)
        service = make_service(tmp_path)
        tools = BrowserTools(service, fixture.gate)
        files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
        with _serve_pair() as (_site_a, site_b):
            try:
                full_auto = fixture.run("full_auto")
                await _click_download(tools, full_auto, site_b, "Get data", "data.csv")
                asking = await _start_upload(files, tools, full_auto, site_b, "data.csv")
                approval = await _expect_ask(fixture, asking)
                assert await _chosen(service, full_auto) == "nothing chosen"
                rows = {row.label: row.value for row in approval.details}
                assert rows["Site"] == site_b
                assert rows["Downloaded from"] == "unknown site"
                assert rows["Files"] == "data.csv"
                assert (
                    fixture.broker.decide(approval.id, False, fixture.device_id, None) is not None
                )
                assert (await asking).is_error
                assert await _chosen(service, full_auto) == "nothing chosen"
            finally:
                await service.close()

    asyncio.run(run())


def test_a_redirecting_download_url_asks_at_the_linking_site(tmp_path: Path) -> None:
    """Task 398 review: site B's page links to B's own /redirect.csv,
    which redirects to site A's statement. The file is A's, so
    uploading it to B asks naming A, however the download's URL is
    spelled before the redirect."""

    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 10)
        service = make_service(tmp_path)
        tools = BrowserTools(service, fixture.gate)
        files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
        with _serve_pair() as (site_a, site_b):
            try:
                full_auto = fixture.run("full_auto")
                await _click_download(tools, full_auto, site_b, "Get redirected", "statement.csv")
                asking = await _start_upload(files, tools, full_auto, site_b)
                approval = await _expect_ask(fixture, asking)
                assert await _chosen(service, full_auto) == "nothing chosen"
                rows = {row.label: row.value for row in approval.details}
                assert rows["Site"] == site_b
                assert rows["Downloaded from"] == site_a
                assert (
                    fixture.broker.decide(approval.id, False, fixture.device_id, None) is not None
                )
                assert (await asking).is_error
                assert await _chosen(service, full_auto) == "nothing chosen"
            finally:
                await service.close()

    asyncio.run(run())


def test_a_download_renamed_over_another_name_asks_as_unknown(tmp_path: Path) -> None:
    """Task 398 review: the origin was keyed by file name alone. A
    note downloaded from site B, then site A's statement renamed over
    the note's name inside the downloads folder, counted as B's and
    went back to B with no card. The record now carries the file's
    device and inode, and a different file under that name is of
    unknown origin: it asks."""

    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 10)
        service = make_service(tmp_path)
        tools = BrowserTools(service, fixture.gate)
        files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
        with _serve_pair() as (_site_a, site_b):
            try:
                full_auto = fixture.run("full_auto")
                await _click_download(tools, full_auto, site_b, "Get note", "note.csv")
                await _download(tools, full_auto, site_b)
                downloads = tmp_path / "runs" / full_auto.run_id / "downloads"
                (downloads / "statement.csv").replace(downloads / "note.csv")
                asking = await _start_upload(files, tools, full_auto, site_b, "note.csv")
                approval = await _expect_ask(fixture, asking)
                assert await _chosen(service, full_auto) == "nothing chosen"
                rows = {row.label: row.value for row in approval.details}
                assert rows["Site"] == site_b
                assert rows["Downloaded from"] == "unknown site"
                assert rows["Files"] == "note.csv"
                assert (
                    fixture.broker.decide(approval.id, False, fixture.device_id, None) is not None
                )
                assert (await asking).is_error
                assert await _chosen(service, full_auto) == "nothing chosen"
            finally:
                await service.close()

    asyncio.run(run())


def test_a_data_download_from_another_window_asks_as_unknown(
    tmp_path: Path,
) -> None:
    """Task 398 security re-check: site A opens a popup on site B's
    plain page and, once it is ready, navigates the adopted popup
    to a data: download. At the download event the popup's URL and
    every frame in it are site B's, so crediting a data: download
    to a same-origin top page recorded site A's file as site B's,
    and uploading it to B went with no card. A data: download names
    no site, whoever made it: uploading it to B asks as unknown.
    This is the true browser-level repro, not a model of it: the
    opener really is another window, and B's ready message, not a
    timer, is what makes A navigate the popup."""

    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 10)
        service = make_service(tmp_path)
        tools = BrowserTools(service, fixture.gate)
        files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
        with _serve_pair() as (site_a, site_b):
            try:
                full_auto = fixture.run("full_auto")
                navigated = await tools.navigate(full_auto, {"url": site_a + "/opener.html"})
                assert not navigated.is_error, navigated.text
                looked = await tools.look(full_auto, {})
                assert not looked.is_error, looked.text
                acted = await tools.act(
                    full_auto,
                    {"steps": [{"action": "click", "ref": ref(looked.text, "link", "Open popup")}]},
                )
                assert not acted.is_error, acted.text
                # The download may land during the act or just after
                # it; its notice is read from whichever view has it.
                async with asyncio.timeout(5):
                    while 'downloaded a file: "download"' not in acted.text:
                        acted = await tools.look(full_auto, {})
                        if 'downloaded a file: "download"' not in acted.text:
                            await asyncio.sleep(0.05)
                asking = await _start_upload(files, tools, full_auto, site_b, "download")
                approval = await _expect_ask(fixture, asking)
                assert await _chosen(service, full_auto) == "nothing chosen"
                rows = {row.label: row.value for row in approval.details}
                assert rows["Site"] == site_b
                assert rows["Downloaded from"] == "unknown site"
                assert rows["Files"] == "download"
                assert (
                    fixture.broker.decide(approval.id, False, fixture.device_id, None) is not None
                )
                assert (await asking).is_error
                assert await _chosen(service, full_auto) == "nothing chosen"
            finally:
                await service.close()

    asyncio.run(run())
