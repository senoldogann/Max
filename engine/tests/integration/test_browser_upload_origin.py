"""Integration tests: a run download given to another site asks (task 398).

Bundled Chromium, headless, against two loopback sites (two ports, two
origins), with the real approval gate, broker and policy store. The bug:
``browser_upload`` of a file the run itself downloaded reached the gate
as ``upload_run_file`` whatever site received it, so in Full Auto a page
on site B could have the run upload a statement it had downloaded while
signed in to site A, with no card. A download given to a different
origin than the page it came from is an ``upload`` now: a send that
always asks, with both sites on the card. Back to the same origin it
stays silent, as before. The review round (t3) found the record could
still be talked around: a ``blob:`` or ``data:`` download inside a
cross-origin iframe was credited to the top page, and the origin was
keyed by file name alone, so a download renamed over another download's
name inherited that name's origin. A ``blob:`` download is credited to
the origin inside its URL, a ``data:`` one to no site (it asks), and
the record is trusted only for the file identity it was recorded for.
"""

import asyncio
from pathlib import Path

from maxd.agent.tools.browser import BrowserTools
from maxd.agent.tools.browser_files import BrowserFileTools
from support.browser_origin import STATEMENT as _STATEMENT
from support.browser_origin import chosen as _chosen
from support.browser_origin import download_statement as _download
from support.browser_origin import open_attachment as _open
from support.browser_origin import serve_pair as _serve_pair
from support.browser_origin import start_upload as _start_upload
from support.browser_verify import make_service, wait_pending
from support.policy_fixture import PolicyFixture


def test_a_download_given_to_another_site_asks_and_names_both_sites(tmp_path: Path) -> None:
    """Task 398: in Full Auto with Inherit, site A's download uploaded
    to site B went with no card. It asks now, nothing is delivered
    before the answer, and the card names the file, where it came
    from and where it goes. Back to site A it stays silent. Fails
    before the fix: no card for site B, the file is delivered."""

    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 10)
        service = make_service(tmp_path)
        tools = BrowserTools(service, fixture.gate)
        files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
        with _serve_pair() as (site_a, site_b):
            try:
                full_auto = fixture.run("full_auto")
                await _download(tools, full_auto, site_a)
                # Back to the site it came from: no card, as before.
                attachment = await _open(tools, full_auto, site_a)
                mine = await files.upload(
                    full_auto, {"files": ["statement.csv"], "ref": attachment}
                )
                assert not mine.is_error, mine.text
                assert fixture.store.list(["pending", "allowed"], 10) == []
                assert await _chosen(service, full_auto) == f"statement.csv:{len(_STATEMENT)}"
                # To another site: a card, and nothing delivered before it.
                asking = await _start_upload(files, tools, full_auto, site_b)
                approval = await wait_pending(fixture)
                assert not asking.done()
                assert await _chosen(service, full_auto) == "nothing chosen"
                assert approval.tool == "browser_upload" and approval.category == "send"
                rows = {row.label: row.value for row in approval.details}
                assert rows["Site"] == site_b
                assert rows["Downloaded from"] == site_a
                assert rows["Files"] == "statement.csv"
                assert fixture.broker.decide(approval.id, True, fixture.device_id, None) is not None
                sent = await asking
                assert not sent.is_error, sent.text
                assert await _chosen(service, full_auto) == f"statement.csv:{len(_STATEMENT)}"
            finally:
                await service.close()

    asyncio.run(run())


def test_a_denied_cross_site_upload_delivers_nothing(tmp_path: Path) -> None:
    """Task 398: the owner says no to site A's download going to site
    B, and site B gets nothing. Fails before the fix: no card is
    shown to deny, the file is delivered."""

    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 10)
        service = make_service(tmp_path)
        tools = BrowserTools(service, fixture.gate)
        files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
        with _serve_pair() as (site_a, site_b):
            try:
                full_auto = fixture.run("full_auto")
                await _download(tools, full_auto, site_a)
                asking = await _start_upload(files, tools, full_auto, site_b)
                approval = await wait_pending(fixture)
                assert await _chosen(service, full_auto) == "nothing chosen"
                assert (
                    fixture.broker.decide(approval.id, False, fixture.device_id, None) is not None
                )
                denied = await asking
                assert denied.is_error and "did not approve" in denied.text, denied.text
                assert await _chosen(service, full_auto) == "nothing chosen"
            finally:
                await service.close()

    asyncio.run(run())


def test_a_download_of_unknown_origin_asks(tmp_path: Path) -> None:
    """Task 398: a file in the run's downloads folder with no recorded
    origin (nothing Max saw downloaded it) counts as another site's:
    it asks, and the card says the origin is unknown. Fails before
    the fix: no card, the file is delivered."""

    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 10)
        service = make_service(tmp_path)
        tools = BrowserTools(service, fixture.gate)
        files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
        with _serve_pair() as (_site_a, site_b):
            try:
                full_auto = fixture.run("full_auto")
                downloads = tmp_path / "runs" / full_auto.run_id / "downloads"
                downloads.mkdir(parents=True)
                (downloads / "mystery.csv").write_bytes(_STATEMENT)
                asking = await _start_upload(files, tools, full_auto, site_b, "mystery.csv")
                approval = await wait_pending(fixture)
                assert not asking.done()
                assert await _chosen(service, full_auto) == "nothing chosen"
                assert approval.category == "send"
                rows = {row.label: row.value for row in approval.details}
                assert rows["Site"] == site_b
                assert rows["Downloaded from"] == "unknown site"
                assert rows["Files"] == "mystery.csv"
                assert fixture.broker.decide(approval.id, True, fixture.device_id, None) is not None
                sent = await asking
                assert not sent.is_error, sent.text
                assert await _chosen(service, full_auto) == f"mystery.csv:{len(_STATEMENT)}"
            finally:
                await service.close()

    asyncio.run(run())


def test_send_ask_still_asks_cross_site_and_not_same_site(tmp_path: Path) -> None:
    """Task 398: an explicit Send Ask is unchanged. The cross-site
    upload is a send, so it asks; the same-site one is web browsing,
    so Send Ask does not turn it into a card. Fails before the fix:
    the cross-site upload is web browsing too and goes unasked."""

    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 10)
        fixture.set_policy("send", "ask")
        service = make_service(tmp_path)
        tools = BrowserTools(service, fixture.gate)
        files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
        with _serve_pair() as (site_a, site_b):
            try:
                full_auto = fixture.run("full_auto")
                await _download(tools, full_auto, site_a)
                attachment = await _open(tools, full_auto, site_a)
                mine = await files.upload(
                    full_auto, {"files": ["statement.csv"], "ref": attachment}
                )
                assert not mine.is_error, mine.text
                assert fixture.store.list(["pending", "allowed"], 10) == []
                asking = await _start_upload(files, tools, full_auto, site_b)
                approval = await wait_pending(fixture)
                assert approval.category == "send"
                assert await _chosen(service, full_auto) == "nothing chosen"
                assert fixture.broker.decide(approval.id, True, fixture.device_id, None) is not None
                assert not (await asking).is_error
                assert await _chosen(service, full_auto) == f"statement.csv:{len(_STATEMENT)}"
            finally:
                await service.close()

    asyncio.run(run())


def test_send_block_still_blocks_cross_site_and_not_same_site(tmp_path: Path) -> None:
    """Task 398: an explicit Send Block is unchanged. The cross-site
    upload is refused with no card and nothing delivered; the
    same-site one is web browsing and still goes. Fails before the
    fix: the cross-site upload is web browsing and is delivered."""

    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 10)
        fixture.set_policy("send", "block")
        service = make_service(tmp_path)
        tools = BrowserTools(service, fixture.gate)
        files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
        with _serve_pair() as (site_a, site_b):
            try:
                full_auto = fixture.run("full_auto")
                await _download(tools, full_auto, site_a)
                attachment = await _open(tools, full_auto, site_a)
                mine = await files.upload(
                    full_auto, {"files": ["statement.csv"], "ref": attachment}
                )
                assert not mine.is_error, mine.text
                attachment = await _open(tools, full_auto, site_b)
                refused = await files.upload(
                    full_auto, {"files": ["statement.csv"], "ref": attachment}
                )
                assert refused.is_error, refused.text
                assert "Blocked by permissions: send" in refused.text, refused.text
                assert fixture.store.list(["pending"], 10) == []
                assert await _chosen(service, full_auto) == "nothing chosen"
            finally:
                await service.close()

    asyncio.run(run())


def test_a_download_linked_from_another_site_asks_there(tmp_path: Path) -> None:
    """Task 398: site B's page links to site A's statement. The tab
    stays on site B while the file downloads, so the page's origin is
    B, but the file came from A: uploading it to B asks, with A named
    as where it came from. Fails on a page-origin-only record, and
    before the fix: no card, the file is delivered to B."""

    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 10)
        service = make_service(tmp_path)
        tools = BrowserTools(service, fixture.gate)
        files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
        with _serve_pair() as (site_a, site_b):
            try:
                full_auto = fixture.run("full_auto")
                await _download(tools, full_auto, site_b)
                asking = await _start_upload(files, tools, full_auto, site_b)
                approval = await wait_pending(fixture)
                assert not asking.done()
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
