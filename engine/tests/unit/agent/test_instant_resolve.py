"""Instant element resolution refuses decoys to the model (task 697).

Adapted from Freefall (github.com/walidboulanouar/freefall, commit 98e1c32),
MIT License; see maxd/LICENSE-freefall.txt.
"""

import asyncio
import json
from collections.abc import AsyncIterator

from mcp.types import CallToolResult, TextContent

from maxd.agent.gate import GateTarget, RiskCategory, classify
from maxd.agent.instant.grammar import InstantIntent
from maxd.agent.instant.provider import InstantProvider
from maxd.agent.instant.resolve import Candidate, match_ax, parse_search, scroll_area
from maxd.agent.run_context import FrontAppNote
from maxd.model_choice import ModelChoice
from maxd.providers.base import ChatMessage, Done, McpConnection, ProviderEvent, TextDelta


def _candidate(ref: str, role: str, name: str, container: str, in_web: bool) -> Candidate:
    return Candidate(ref, role, name, name, "", container, in_web, 100)


def test_unique_exact_name_wins_and_subset_needs_a_margin() -> None:
    save = _candidate("a1", "button", "Save", "Toolbar", False)
    save_as = _candidate("a2", "button", "Save As", "Toolbar", False)
    assert match_ax((save, save_as), "Save button") == save
    assert match_ax((save_as,), "Save") == save_as  # whole-token subset
    assert match_ax((save_as,), "Sav") is None  # never a prefix


def test_hidden_and_aria_label_decoys_refuse_to_the_model() -> None:
    real = _candidate("a1", "button", "Send", "Toolbar", False)
    hidden = _candidate("a2", "button", "Send", "Toolbar", False)
    aria = _candidate("a3", "button", "Send", "Mail", True)
    assert match_ax((real, hidden), "Send") is None
    assert match_ax((real, aria), "Send") is None
    # A web descendant named only by subset never counts at all.
    web = _candidate("a4", "button", "Send message now", "Mail", True)
    assert match_ax((web,), "Send") is None


def test_ordinals_count_same_role_siblings_in_one_container() -> None:
    first = _candidate("a1", "button", "Save", "Toolbar", False)
    second = _candidate("a2", "button", "Save", "Toolbar", False)
    elsewhere = _candidate("a3", "button", "Save", "Sidebar", False)
    assert match_ax((first, second), "second Save button") == second
    assert match_ax((first, second), "son Save düğmesi") == second
    assert match_ax((first, elsewhere), "second Save button") is None
    assert match_ax((first, second), "third Save button") is None


def test_value_is_never_matched_and_placeholder_is() -> None:
    field = Candidate("a1", "textfield", "", "", "Search mail", "", False, 100)
    assert match_ax((field,), "Search mail field") == field
    parsed = parse_search("[a9] textfield \"Name\" ='Send' @10,10 100x20")
    assert match_ax(parsed, "Send") is None  # the value, not the name


def test_parse_search_and_scroll_area() -> None:
    text = (
        '[a12] button "Send" @120,340 60x24   (in group "Toolbar")\n'
        "[a13] scrollarea @400,300 800x600\n"
        "[a14] scrollarea @10,10 100x100 offscreen"
    )
    candidates = parse_search(text)
    assert [candidate.ref for candidate in candidates] == ["a12", "a13", "a14"]
    assert candidates[0].container == "Toolbar"
    assert scroll_area(candidates) is not None
    assert scroll_area(candidates).ref == "a13"  # type: ignore[union-attr]


def test_gate_sees_the_real_name_and_role() -> None:
    for name in ("Send", "Gönder"):
        target = GateTarget(
            tool_name="desktop_act", action="click",
            element_role="AXButton", element_name=name, app_bundle_id="com.apple.mail",
        )  # fmt: skip
        assert classify(target).category is RiskCategory.SEND


class _Model:
    def __init__(self) -> None:
        self.called = False

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[ProviderEvent]:
        del messages, system_prompt, mcp, choice
        self.called = True
        yield TextDelta("model reply")
        yield Done()


def _run(intent: InstantIntent, search_text: str) -> tuple[list[ProviderEvent], list[str], _Model]:
    calls: list[str] = []

    async def fake_call(
        mcp: McpConnection, name: str, arguments: dict[str, object], call_id: str
    ) -> CallToolResult:
        del mcp, call_id
        calls.append(f"{name} {json.dumps(arguments)}")
        text = {"desktop_look": "App: com.apple.mail", "desktop_search": search_text}.get(
            name, "done"
        )
        return CallToolResult(content=[TextContent(type="text", text=text)], is_error=False)

    model = _Model()
    provider = InstantProvider(intent, "en_US", FrontAppNote(), model)
    provider._call = fake_call  # type: ignore[method-assign]  # pyright: ignore[reportPrivateUsage]

    async def collect() -> list[ProviderEvent]:
        mcp = McpConnection("http://127.0.0.1/mcp", "token")
        choice = ModelChoice("", "default")
        return [event async for event in provider.stream([], "system", mcp, choice)]

    return asyncio.run(collect()), calls, model


def test_click_acts_on_the_named_element_without_the_model() -> None:
    intent = InstantIntent("click", "Send", None, None)
    events, calls, model = _run(intent, '[a12] button "Send" @1,1 60x24')
    assert not model.called
    assert calls[-1] == 'desktop_act {"steps": [{"action": "click", "ref": "a12"}]}'
    assert any(isinstance(event, TextDelta) and '"Send" (button)' in event.text
               for event in events)  # fmt: skip


def test_a_miss_goes_to_the_model_before_any_act() -> None:
    intent = InstantIntent("click", "Send", None, None)
    decoys = '[a12] button "Send" @1,1 60x24\n[a13] button "Send" @2,2 60x24'
    events, calls, model = _run(intent, decoys)
    assert model.called
    assert not any(call.startswith("desktop_act") for call in calls)
    assert any(isinstance(event, TextDelta) and event.text == "model reply" for event in events)
