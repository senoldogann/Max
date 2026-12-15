"""What the Mail scripts do, read from their text (task 612).

There is no JavaScript for Automation off a Mac, so these read the
script bodies; the Mail behaviour itself is not verified without a Mac.
"""

import re

from maxd.mail.scripts import SCRIPT_BODIES

_PRELUDE, _SEARCH, _READ, _DRAFT, _REPLY_RECIPIENTS, _REPLIES = SCRIPT_BODIES


def test_a_draft_id_is_kept_only_when_exactly_one_new_draft_appears() -> None:
    """review-522-r1, finding 6: ``fresh[0]`` took any new draft with the same
    subject, so two chats saving "Re: Lunch" could record each other's id."""
    finder = _DRAFT.split("function newDraftId", 1)[1].split("\n}\n", 1)[0]
    assert "fresh.length === 1" in finder
    assert "fresh.length > 0" not in finder
    assert "if (fresh.length > 1) return null;" in finder


def test_the_hidden_draft_window_is_closed_after_its_id_is_read() -> None:
    """review-522-r1, nit 12: hidden outgoing messages piled up in Mail."""
    run = _DRAFT.split("function run()", 1)[1]
    assert run.index("message.save()") < run.index("newDraftId(") < run.index("closeHidden(")
    assert run.index("toRecipients.address()") < run.index("closeHidden(")
    assert "message.close({saving: 'yes'})" in _DRAFT


def test_mail_is_addressed_by_bundle_id() -> None:
    """review-522-r1, finding 9: ``Application('Mail')`` resolved by name."""
    assert "Application('com.apple.mail')" in _PRELUDE
    assert "Application('Mail')" not in "".join(SCRIPT_BODIES)


def test_the_reply_sweep_checks_mail_is_running_before_each_read() -> None:
    """review-522-r1, finding 9: one ``running()`` check at the start let a later
    event relaunch a Mail the owner had just quit."""
    loop = _REPLIES.split("for (const field of fields) {", 1)[1].split("\n  }", 1)[0]
    assert "if (!Mail.running()) return JSON.stringify({running: false});" in loop
    assert "found[field]()" in loop


def test_the_reply_sweep_reads_headers_in_one_batch_newest_first() -> None:
    """review-522-r1, finding 8: one ``allHeaders()`` event per message, in
    Mail's order, capped at 200, dropped replies in a busy inbox."""
    assert "'allHeaders'" in _REPLIES
    assert re.search(r"found\[i\]", _REPLIES) is None
    assert "message.allHeaders()" not in _REPLIES
    order = _REPLIES.split("const order =", 1)[1].split(";", 1)[0]
    assert "columns.dateReceived[b]" in order and ".localeCompare(" in order


def test_the_reply_sweep_filters_draft_references_before_its_limit() -> None:
    """review-522-r3, finding 3: the 200-message limit ran before draft
    filtering, so a burst of other mail pushed a real reply out of the scan."""
    assert "order.slice(0, input.limit)" not in _REPLIES
    loop = _REPLIES.split("for (const i of order)", 1)[1].split("return JSON.stringify", 1)[0]
    assert loop.index("input.drafts.some(") < loop.index("matched += 1")
    assert loop.index("matched += 1") < loop.index("if (matched > input.limit)")
    assert loop.index("if (matched > input.limit)") < loop.index("rows.push(")
    assert "matched > input.limit" in loop
    assert "truncated: matched > input.limit" in _REPLIES
    assert "truncated: order.length > input.limit" not in _REPLIES


def test_the_reply_window_includes_a_message_at_a_split_point() -> None:
    """review-522-r3, sweep gap: strict bounds on both sides left a message
    received exactly at a split point out of both halves; the lower bound is
    inclusive and the upper one exclusive. On a Mac check that Mail's
    ``whose`` honours the upper date bound."""
    assert "_greaterThanEquals: new Date(input.since_ms)" in _REPLIES
    assert "_lessThan: new Date(input.until_ms)" in _REPLIES


def test_the_reply_recipient_lookup_reads_reply_to_from_and_cc_by_message_id() -> None:
    """review-522-r3, finding 1: the reply draft card looks up the original's
    Reply-To/From and Cc before it opens, by the ref's Message-ID."""
    assert "whose({messageId: input.message_id})" in _REPLY_RECIPIENTS
    assert "header(headers, 'reply-to')" in _REPLY_RECIPIENTS
    assert "message.sender()" in _REPLY_RECIPIENTS
    assert "ccRecipients.address()" in _REPLY_RECIPIENTS
