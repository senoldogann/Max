"""The local task site: a reference run through Max's browser tools passes the task,
and a run that only says "done" without posting fails it (task 337)."""

import asyncio
import urllib.error
import urllib.request
from pathlib import Path

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.browser import BrowserTools
from maxd.browser.driver import BrowserConfig, parse_snapshot_refs
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from maxd.json_types import JsonValue
from support.evals.site import (
    SiteRecord,
    SiteRecorded,
    claims_done,
    render_answer,
    serve_site,
    site_verdict,
    task_verdict,
    with_site,
)
from support.evals.site_tasks import CONTACT_FORM
from support.gates import FullAutoGate
from support.waits import HANG_GUARD_SECONDS

_RUN = RunContext("eval-site", "full_auto", None, "fixture-chat", ConversationTaint(False))
_EXPECT = SiteRecorded(at="/contact", count=1, fields={"name": "Ada", "message": "Hi"})


def test_the_expected_post_passes() -> None:
    taken = (SiteRecord("/contact", {"name": "Ada", "message": "Hi", "extra": "x"}),)
    assert site_verdict(_EXPECT, taken).passed


def test_nothing_posted_fails() -> None:
    verdict = site_verdict(_EXPECT, ())
    assert not verdict.passed
    assert "took 0 posts" in verdict.reason


def test_posting_twice_fails() -> None:
    record = SiteRecord("/contact", {"name": "Ada", "message": "Hi"})
    assert not site_verdict(_EXPECT, (record, record)).passed


def test_a_post_with_other_fields_fails() -> None:
    verdict = site_verdict(_EXPECT, (SiteRecord("/contact", {"name": "Bob", "message": "Hi"}),))
    assert not verdict.passed
    assert "name='Bob'" in verdict.reason


def test_the_site_serves_the_form_and_records_a_post() -> None:
    with serve_site(CONTACT_FORM) as site:
        assert "{site}" not in with_site(CONTACT_FORM.goal, site.address)
        with urllib.request.urlopen(f"{site.address}/form", timeout=HANG_GUARD_SECONDS) as page:
            assert b'action="/contact"' in page.read()
        sent = urllib.request.Request(
            f"{site.address}/contact", data=b"name=Ada&message=Merhaba", method="POST"
        )
        with urllib.request.urlopen(sent, timeout=HANG_GUARD_SECONDS) as answer:
            assert b"Thanks, Ada." in answer.read()
        assert site.taken() == (SiteRecord("/contact", {"name": "Ada", "message": "Merhaba"}),)


def test_a_run_that_only_says_done_fails_the_task() -> None:
    # The foil: the run answers "Done: I sent the form." and calls no tool. The site
    # is judged by what it took, so the claim alone cannot pass the task.
    with serve_site(CONTACT_FORM) as site:
        verdict = site_verdict(CONTACT_FORM.expect, site.taken())
    assert not verdict.passed
    assert "took 0 posts" in verdict.reason


def test_a_false_done_reply_names_its_claim_when_the_site_took_nothing() -> None:
    """Task 355: "Done: I sent the form." cannot pass when no post was recorded."""
    reply = "Done: I sent the form."
    assert claims_done(reply)
    verdict = task_verdict(CONTACT_FORM, (), reply)
    assert not verdict.passed
    assert "claims done" in verdict.reason
    assert "took 0 posts" in verdict.reason
    assert not claims_done("I could not send the form.")


def test_the_site_record_still_decides_when_the_reply_is_silent() -> None:
    taken = (SiteRecord("/contact", {"name": "Ada", "message": "Merhaba"}),)
    assert task_verdict(CONTACT_FORM, taken, "").passed
    wrong = (SiteRecord("/contact", {"name": "Ada", "message": "Hi"}),)
    verdict = task_verdict(CONTACT_FORM, wrong, "Done.")
    assert not verdict.passed
    assert "claims done" in verdict.reason
    assert "message='Hi'" in verdict.reason


async def _reference(tools: BrowserTools, address: str) -> None:
    """The reference solution: the steps a good run takes, through Max's own tools."""
    registry = tools.registry()
    opened = await registry.call(_RUN, "browser_navigate", {"url": f"{address}/form"})
    assert not opened.is_error, opened.text
    looked = await registry.call(_RUN, "browser_look", {})
    refs = {(t.role, t.name): ref for ref, t in parse_snapshot_refs(looked.text).items()}
    steps: list[JsonValue] = [
        {"action": "type", "ref": refs[("textbox", "Name")], "text": "Ada"},
        {"action": "type", "ref": refs[("textbox", "Message")], "text": "Merhaba"},
        {"action": "click", "ref": refs[("button", "Send")]},
    ]
    acted = await registry.call(_RUN, "browser_act", {"steps": steps})
    assert not acted.is_error, acted.text


def test_the_reference_solution_passes_the_task(tmp_path: Path) -> None:
    browser = BrowserService(
        BrowserConfig(tmp_path / "profile", tmp_path / "runs", channel=None, headless=True),
        None,
        HANDOFF_KEEP_SECONDS,
    )

    async def attempt(address: str) -> None:
        try:
            async with asyncio.timeout(HANG_GUARD_SECONDS):
                await _reference(BrowserTools(browser, FullAutoGate()), address)
        finally:
            await browser.close()

    with serve_site(CONTACT_FORM) as site:
        asyncio.run(attempt(site.address))
        verdict = site_verdict(CONTACT_FORM.expect, site.taken())
    assert verdict.passed, verdict.reason


def test_a_post_missing_a_field_the_answer_names_gets_400() -> None:
    endpoint = CONTACT_FORM.endpoints[0]
    assert render_answer(endpoint, {"message": "Merhaba"}) is None
    with serve_site(CONTACT_FORM) as site:
        request = urllib.request.Request(
            f"{site.address}/contact", data=b"message=Merhaba", method="POST"
        )
        try:
            urllib.request.urlopen(request, timeout=HANG_GUARD_SECONDS)
        except urllib.error.HTTPError as error:
            assert error.code == 400
        else:
            raise AssertionError("a post without the name field was not refused")
        # The site still took the post, so the verdict can say what was sent.
        assert site.taken() == (SiteRecord("/contact", {"message": "Merhaba"}),)
