"""The deterministic form judge: unknown click labels inside a form.

Found by the Dot completeness review (gap 11): the pattern gate missed
labels in other languages and icon-only buttons, so an unlabelled submit
in a message form clicked through without asking.
"""

from pathlib import Path

import pytest

from maxd.agent.gate import FormField, GateTarget, RiskCategory, classify
from maxd.agent.tools.gate import ToolTarget
from support.gate_cases import Case
from support.policy_fixture import PolicyFixture

_SEND = RiskCategory.SEND
_PAY = RiskCategory.PAYMENT
_NONE = RiskCategory.NONE
_UNKNOWN = RiskCategory.UNKNOWN
_DELETE = RiskCategory.DELETE
_MESSAGE = (FormField(name="message"), FormField(name="email"))
_CARD = (FormField(name="card_number", autocomplete="cc-number"),)
_SEARCH = (FormField(name="q"),)

CASES: list[Case] = [
    # An icon-only submit is judged by the form around it.
    Case("icon-content-form", "", _SEND, fields=_MESSAGE),
    Case("arrow-content-form", "\N{BLACK RIGHT-POINTING POINTER}", _SEND, fields=_MESSAGE),
    Case("icon-payment-form", "", _PAY, fields=_CARD),
    Case("icon-search-form", "", _NONE, fields=_SEARCH),
    # No recognisable form: the judge cannot decide, so it asks.
    Case("icon-no-form", "", _UNKNOWN),
    Case("icon-unreadable-form", "", _UNKNOWN, fields=(FormField(name=""),)),
    # A pixel on empty page area is not a control.
    Case("pixel-no-form", "", _NONE, role="", action="click_at"),
    Case("pixel-content-form", "", _SEND, role="", action="click_at", fields=_MESSAGE),
    # A label in a language the vocabulary does not know asks in a
    # content form, Latin script or not.
    Case("french-content-form", "Envoyer", _UNKNOWN, fields=_MESSAGE),
    Case("russian-content-form", "Отправить", _UNKNOWN, fields=_MESSAGE),
    Case("french-search-form", "Envoyer", _NONE, fields=_SEARCH),
    Case("french-no-form", "Envoyer", _NONE),
    # Known labels keep their verdicts inside a form.
    Case("gonder-content-form", "Gönder", _SEND, fields=_MESSAGE),
    Case("subscribe-email-form", "Subscribe", _NONE, fields=(FormField(name="email"),)),
    Case("sign-in-email-form", "Sign in", _NONE, fields=(FormField(name="email"),)),
    Case("cookie-choices-form", "Confirm my choices", _NONE, fields=_MESSAGE),
    Case("search-submit-form", "Search", _NONE, fields=_SEARCH),
    # Labels that only open a file chooser or stage a file send nothing
    # by themselves; the upload has its own gate (task 344, PR #505 CI:
    # an "Attachment" button in a form was refused as a send).
    Case("attachment-content-form", "Attachment", _NONE, fields=_MESSAGE),
    Case("attach-content-form", "Attach", _NONE, fields=_MESSAGE),
    Case("attach-file-content-form", "Attach file", _NONE, fields=_MESSAGE),
    Case("upload-content-form", "Upload", _NONE, fields=_MESSAGE),
    Case("add-file-content-form", "Add file", _NONE, fields=_MESSAGE),
    Case("ekle-content-form", "Ekle", _NONE, fields=_MESSAGE),
    Case("dosya-ekle-content-form", "Dosya ekle", _NONE, fields=_MESSAGE),
    Case("dosya-yukle-content-form", "Dosya yükle", _NONE, fields=_MESSAGE),
    # An attach label that also says a commit word is not cleared.
    Case("upload-and-send-form", "Upload and send", _UNKNOWN, fields=_MESSAGE),
    Case("send-attachment-form", "Send attachment", _SEND, fields=_MESSAGE),
    Case("delete-attachment-form", "Delete attachment", _DELETE, fields=_MESSAGE),
    # The judge is for browser button clicks: desktop icon buttons and
    # browser_check presses keep their own rules, and toggling a
    # checkbox in a form commits nothing by itself.
    Case("icon-desktop", "", _NONE, tool="desktop_act", bundle_id="com.apple.mail"),
    Case("icon-browser-check", "", _NONE, tool="browser_check", fields=_MESSAGE),
    Case("checkbox-content-form", "Envoyer", _NONE, role="checkbox", fields=_MESSAGE),
]


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.probe)
def test_the_form_judge(case: Case) -> None:
    verdict = classify(case.target())

    assert verdict.category is case.expected
    assert verdict.risky is (case.expected is not RiskCategory.NONE)


def test_an_unknown_verdict_says_it_could_not_judge() -> None:
    target = GateTarget(
        tool_name="browser_act",
        action="click",
        element_role="button",
        element_name="Envoyer",
        form_fields=_MESSAGE,
    )

    verdict = classify(target)

    assert verdict.risky
    assert "could not tell" in verdict.reason


def test_an_unknown_click_asks_in_ask_risky(tmp_path: Path) -> None:
    """The unknown outcome routes through approval, never through Allow."""
    fixture = PolicyFixture(tmp_path, 3)
    target = ToolTarget(
        "https://example.test/compose",
        "click",
        "button",
        "Envoyer",
        fields=("message", "email"),
    )

    assert fixture.gate.asks_for_risk(fixture.run("ask_risky"), "browser_act", target)
