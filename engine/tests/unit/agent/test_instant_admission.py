"""Instant admission: who wrote it decides (task 691, slice a)."""

from dataclasses import replace

import pytest
from pydantic import ValidationError

from maxd.agent.instant.admission import InstantFacts, MessageSource, instant_intent
from maxd.agent.instant.grammar import InstantIntent
from maxd.api.message_bodies import CreateMessageBody, PutMessageBody

_OWNER = InstantFacts(
    text="open Safari", source="composer", origin=None, scheduled=False, resume_note=None,
    reply_to=False, skill=False, attachments=False, steered=False,
    provider="claude-subscription", tool_access=True,
)  # fmt: skip


@pytest.mark.parametrize("source", ["composer", "dictation"])
def test_the_owners_own_turn_is_admitted(source: MessageSource) -> None:
    facts = replace(_OWNER, source=source)
    assert instant_intent(facts) == InstantIntent("open", "Safari", None, None)


@pytest.mark.parametrize(
    "facts",
    [
        replace(_OWNER, scheduled=True),  # a scheduled prompt
        replace(_OWNER, scheduled=True, text="open Safari"),  # a hook call
        replace(_OWNER, origin="idea"),  # an accepted idea Max wrote
        replace(_OWNER, reply_to=True),  # an ask_owner tap
        replace(_OWNER, resume_note="Continue."),  # a resumed run
        replace(_OWNER, source="voice"),  # voice, held draft included
        replace(_OWNER, source="intent"),  # Siri, Shortcuts, max://ask
        replace(_OWNER, source="share"),  # the share sheet
        replace(_OWNER, source=None),  # an older app claims nothing
        replace(_OWNER, skill=True),
        replace(_OWNER, attachments=True),
        replace(_OWNER, steered=True),
        replace(_OWNER, provider="opencode-go"),
        replace(_OWNER, tool_access=False),
        replace(_OWNER, text="open Safari and check my mail"),
        replace(_OWNER, text=None),
    ],
    ids=[
        "scheduled", "hook", "idea", "ask_owner", "resume", "voice", "intent",
        "share", "absent", "skill", "attachments", "steered", "provider",
        "no_tool_access", "no_match", "no_text",
    ],
)  # fmt: skip
def test_every_other_origin_reaches_the_model(facts: InstantFacts) -> None:
    assert instant_intent(facts) is None


def test_the_send_bodies_take_only_the_known_sources() -> None:
    assert CreateMessageBody(text="hi").source is None
    assert CreateMessageBody(text="hi", source="dictation").source == "dictation"
    assert PutMessageBody(text="hi", source="composer").source == "composer"
    with pytest.raises(ValidationError):
        CreateMessageBody(text="hi", source="schedule")  # type: ignore[arg-type]
