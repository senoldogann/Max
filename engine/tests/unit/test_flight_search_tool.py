"""The flight_search tool: cards, the gate, the taint hook and its fences (task 616)."""

import asyncio
import sqlite3
from datetime import date, datetime
from pathlib import Path

import pytest

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.approval_gate import ApprovalGate
from maxd.agent.tools.flight_search import MAX_OFFERS, WITHHELD_TEXT, FlightSearchTools
from maxd.agent.tools.gate import Gate
from maxd.agent.tools.registry import JsonObject, ToolResult
from maxd.approvals.broker import ApprovalBroker
from maxd.rich_items import CardsItem
from maxd.store import ConversationStore, initialize_database
from maxd.store.approvals import ApprovalStore
from maxd.store.policy import Choice, PolicyStore
from maxd.travel.kiwi import (
    Baggage,
    FlightQuery,
    FlightSearchError,
    Leg,
    Offer,
    SearchResult,
)
from support.gates import FullAutoGate
from support.waits import HANG_GUARD_SECONDS

_RUN = RunContext("flight-run", "full_auto", None, "fixture-chat", ConversationTaint(False))
_ARGS: JsonObject = {"origin": "IST", "destination": "LHR", "departure": "2030-05-01"}


def _offer(
    price: float = 100.0,
    *,
    inbound: bool = False,
    checked: int = 1,
    url: str = "https://www.kiwi.com/deep?from=IST&to=LHR",
) -> Offer:
    return Offer(
        price=price,
        bookingUrl=url,
        baggage=Baggage(personalItem=1, cabinBag=1, checkedBag=checked),
        outbound=Leg(route=("IST", "LHR"), departureTime=datetime(2030, 5, 1, 9, 20)),
        inbound=(
            Leg(route=("LHR", "IST"), departureTime=datetime(2030, 5, 8, 14, 5))
            if inbound
            else None
        ),
    )


def _result(*offers: Offer, currency: str = "EUR") -> SearchResult:
    return SearchResult(currency=currency, itineraries=tuple(offers))


class _Search:
    """A stand-in for :func:`maxd.travel.kiwi.search_flights`."""

    def __init__(self, result: SearchResult | None = None, error: str | None = None) -> None:
        self.asked: list[FlightQuery] = []
        self._result = result
        self._error = error

    async def __call__(self, query: FlightQuery) -> SearchResult:
        self.asked.append(query)
        if self._error is not None:
            raise FlightSearchError(self._error)
        if self._result is None:
            raise AssertionError("the test gave the search no result")
        return self._result


class _Marks:
    """A taint hook that records each mark, optionally holds it, or fails."""

    def __init__(self, fails: bool = False) -> None:
        self.marked: list[tuple[str, str]] = []
        self.entered = asyncio.Event()
        self.release = asyncio.Event()
        self.release.set()
        self._fails = fails

    async def __call__(self, run: RunContext, tool: str) -> None:
        self.marked.append((run.run_id, tool))
        self.entered.set()
        await self.release.wait()
        if self._fails:
            raise RuntimeError("the store is locked")


def _tools(
    search: _Search, marks: _Marks | None = None, gate: Gate | None = None
) -> FlightSearchTools:
    return FlightSearchTools(
        FullAutoGate() if gate is None else gate,
        search,
        marks or _Marks(),
    )


def _call(
    tools: FlightSearchTools, args: JsonObject | None = None, run: RunContext = _RUN
) -> ToolResult:
    return asyncio.run(tools.search(run, _ARGS if args is None else args))


def test_a_search_shows_quote_cards_and_fences_the_quotes() -> None:
    run = RunContext("flight-run", "full_auto", None, "fixture-chat", ConversationTaint(False))
    search = _Search(_result(_offer(100.0), _offer(80.0)))
    result = _call(_tools(search), run=run)
    assert not result.is_error
    assert result.text.startswith("Flight cards shown.")
    assert "Confirm additional fees" in result.text
    assert "<web_content nonce=" in result.text
    assert "https://mcp.kiwi.com" in result.text
    items = run.activity.items()
    assert len(items) == 1
    item = items[0]
    assert isinstance(item, CardsItem)
    first = item.cards[0]
    assert first.title == "IST → LHR 01 May 09:20"
    assert first.subtitle == "Kiwi.com · Bags: 1 personal, 1 cabin, 1 hold"
    assert first.price == "100.00 EUR"
    assert first.url == "https://www.kiwi.com/deep?from=IST&to=LHR"
    assert [card.price for card in item.cards] == ["100.00 EUR", "80.00 EUR"]


def test_a_return_trip_card_names_both_legs_and_the_query_keeps_the_return() -> None:
    run = RunContext("flight-run", "full_auto", None, "fixture-chat", ConversationTaint(False))
    search = _Search(_result(_offer(100.0, inbound=True)))
    args: JsonObject = {
        **_ARGS,
        "returning": "2030-05-08",
        "adults": 2,
        "checked_bags_per_adult": 1,
    }
    result = _call(_tools(search), args, run)
    assert not result.is_error
    assert search.asked == [
        FlightQuery(
            origin="IST",
            destination="LHR",
            departure=date(2030, 5, 1),
            returning=date(2030, 5, 8),
            adults=2,
            checked_bags_per_adult=1,
        )
    ]
    item = run.activity.items()[0]
    assert isinstance(item, CardsItem)
    assert item.cards[0].title == "IST → LHR 01 May 09:20 / LHR → IST 08 May 14:05"


def test_at_most_five_cards_are_shown() -> None:
    run = RunContext("flight-run", "full_auto", None, "fixture-chat", ConversationTaint(False))
    search = _Search(_result(*[_offer(float(price)) for price in range(100, 108)]))
    result = _call(_tools(search), run=run)
    assert not result.is_error
    item = run.activity.items()[0]
    assert isinstance(item, CardsItem)
    assert len(item.cards) == MAX_OFFERS == 5


def test_no_offers_means_no_cards_and_no_mark() -> None:
    run = RunContext("flight-run", "full_auto", None, "fixture-chat", ConversationTaint(False))
    marks = _Marks()
    result = _call(_tools(_Search(_result()), marks), run=run)
    assert not result.is_error
    assert result.text == "Kiwi.com found no matching flight offers."
    assert marks.marked == []
    assert run.activity.items() == ()


def test_a_search_error_is_a_tool_error_with_no_cards() -> None:
    run = RunContext("flight-run", "full_auto", None, "fixture-chat", ConversationTaint(False))
    marks = _Marks()
    result = _call(
        _tools(_Search(error="Kiwi.com flight search could not be reached."), marks), run=run
    )
    assert result.is_error
    assert result.text == "Kiwi.com flight search could not be reached."
    assert marks.marked == []
    assert run.activity.items() == ()


@pytest.mark.parametrize(
    "args",
    [
        {},
        {"origin": "IST", "destination": "LHR"},
        {"origin": "ist", "destination": "LHR", "departure": "2030-05-01"},
        {"origin": "IST", "destination": "LHR", "departure": "01/05/2030"},
        {"origin": "IST", "destination": "LHR", "departure": "2030-13-01"},
        {"origin": "IST", "destination": "LHR", "departure": "2030-02-30"},
        {"origin": "LHR", "destination": "LHR", "departure": "2030-05-01"},
        {
            "origin": "IST",
            "destination": "LHR",
            "departure": "2030-05-08",
            "returning": "2030-05-01",
        },
        {"origin": "IST", "destination": "LHR", "departure": "2020-01-01"},
        {"origin": "IST", "destination": "LHR", "departure": "2030-05-01", "adults": 10},
        {
            "origin": "IST",
            "destination": "LHR",
            "departure": "2030-05-01",
            "checked_bags_per_adult": 3,
        },
        {"origin": "IST", "destination": "LHR", "departure": "2030-05-01", "cabin": "X"},
        {"origin": "IST", "destination": "LHR", "departure": "2030-05-01", "extra": "field"},
    ],
)
def test_a_bad_request_is_refused_before_the_gate_or_the_network(
    args: JsonObject,
) -> None:
    run = RunContext("flight-run", "full_auto", None, "fixture-chat", ConversationTaint(False))
    search = _Search(_result(_offer()))
    marks = _Marks()
    result = _call(_tools(search, marks), args, run)
    assert result.is_error
    assert search.asked == []
    assert marks.marked == []
    assert run.activity.items() == ()


def _real_gate(tmp_path: Path, choice: Choice, timeout: float) -> tuple[ApprovalGate, Path]:
    """A real ApprovalGate on an isolated database, with ``_RUN`` live on it."""
    database = tmp_path / "maxd.sqlite3"
    initialize_database(database)
    policy = PolicyStore(database)
    policy.patch("web_browsing", choice, policy.read().revision)
    tokens = RunTokens()
    tokens.mint(_RUN)
    conversation = ConversationStore(database).create_conversation("flight")
    with sqlite3.connect(database) as connection:
        connection.execute(
            "INSERT INTO runs (id, conversation_id, status, created_at) VALUES (?, ?, ?, ?)",
            (_RUN.run_id, conversation.id, "running", "2026-12-15T00:00:00+00:00"),
        )
    return ApprovalGate(ApprovalBroker(ApprovalStore(database), timeout), tokens, policy), database


def test_web_browsing_on_block_refuses_the_search(tmp_path: Path) -> None:
    gate, _ = _real_gate(tmp_path, "block", 600.0)
    search = _Search(_result(_offer()))
    marks = _Marks()
    result = _call(_tools(search, marks, gate))
    assert result.is_error
    assert "Blocked by permissions: web_browsing" in result.text
    assert search.asked == []
    assert marks.marked == []


def test_web_browsing_on_ask_opens_a_card_naming_only_the_endpoint(tmp_path: Path) -> None:
    gate, database = _real_gate(tmp_path, "ask", 0.05)
    search = _Search(_result(_offer()))
    marks = _Marks()
    args: JsonObject = {**_ARGS, "adults": 2, "currency": "TRY"}
    result = _call(_tools(search, marks, gate), args)
    assert result.is_error
    assert search.asked == []
    cards = gate.broker.store.list(("expired",), 10)
    assert [(card.tool, card.run_id) for card in cards] == [("flight_search", _RUN.run_id)]
    assert "mcp.kiwi.com" in cards[0].summary
    with sqlite3.connect(database) as connection:
        stored = connection.execute("SELECT * FROM approvals").fetchall()
    assert len(stored) == 1
    text = str(stored[0])
    assert "IST" not in text
    assert "LHR" not in text
    assert "2030" not in text
    assert "TRY" not in text


def test_a_block_set_mid_run_refuses_the_next_search(tmp_path: Path) -> None:
    gate, database = _real_gate(tmp_path, "allow", 600.0)
    search = _Search(_result(_offer()))
    tools = _tools(search, _Marks(), gate)
    assert not _call(tools).is_error
    policy = PolicyStore(database)
    policy.patch("web_browsing", "block", policy.read().revision)
    result = _call(tools)
    assert result.is_error
    assert "Blocked by permissions: web_browsing" in result.text
    assert len(search.asked) == 1


def test_the_conversation_is_marked_before_the_cards_and_results_return() -> None:
    async def scenario() -> tuple[ToolResult, RunContext]:
        run = RunContext("flight-run", "full_auto", None, "fixture-chat", ConversationTaint(False))
        marks = _Marks()
        marks.release.clear()
        tools = _tools(_Search(_result(_offer())), marks)
        call = asyncio.create_task(tools.search(run, _ARGS))
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            await marks.entered.wait()
        await asyncio.sleep(0)
        assert not call.done()
        assert marks.marked == [("flight-run", "flight_search")]
        assert run.activity.items() == ()
        marks.release.set()
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            return await call, run

    result, run = asyncio.run(scenario())
    assert not result.is_error
    assert len(run.activity.items()) == 1


def test_a_failed_mark_withholds_the_quotes_and_adds_no_cards() -> None:
    run = RunContext("flight-run", "full_auto", None, "fixture-chat", ConversationTaint(False))
    marks = _Marks(fails=True)
    result = _call(_tools(_Search(_result(_offer())), marks), run=run)
    assert result == ToolResult(WITHHELD_TEXT, True)
    assert "100.00" not in result.text
    assert marks.marked == [("flight-run", "flight_search")]
    assert run.activity.items() == ()
