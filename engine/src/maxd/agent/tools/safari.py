"""The owner's Safari: open a page, read it, and act on it behind the gate.

Max's own browser is Chrome on its own profile (``browser_*``). These tools
drive the owner's Safari, in one tab per run, because that is where the owner
is already signed in. A read is the tab's elements with refs and the start of
its visible text; an action names a ref from the latest read, is checked by
the gate like a Chrome action, and never types into a password or
one-time-code field. Safari never hands a stored password to Max.

Two settings are the owner's to turn on once: Automation for Safari, and
"Allow JavaScript from Apple Events". A call without either says which.
"""

import logging
from typing import Literal, cast
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from maxd.agent.run_context import RunContext
from maxd.agent.tools.gate import Gate, ToolTarget, refused_result_off_loop
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult, ToolSpec
from maxd.local_network import is_engine_url
from maxd.safari.desk import SafariDesk, SafariError
from maxd.safari.types import PageElement, PageRead, StepAnswer

_LOG = logging.getLogger(__name__)

#: How many elements one read lists, and how much visible text it keeps.
MAX_ELEMENTS = 250
MAX_TEXT_CHARS = 6000
#: How many steps one call may carry.
MAX_STEPS = 10

#: The same refusal ``browser_act`` gives a password or one-time-code field.
SECRET_FIELD_REFUSAL = (
    "Max never types into password or one-time-code fields. "
    "Ask the owner to type it themselves in the live browser view, "
    "or use a saved login."
)

#: The marks a field carries when Max must not type into it.
_SECRET_MARKS = frozenset({"password", "current-password", "new-password", "one-time-code"})


class _NoArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Open(_NoArguments):
    url: str = Field(min_length=1, max_length=4096)


type SafariStepAction = Literal["click", "fill", "press", "select", "check", "uncheck"]


class SafariStep(_NoArguments):
    """One step. Which fields apply depends on ``action``:

    click, check, uncheck: ref. fill, select: ref and text. press: key,
    and optionally ref (else the focused field).
    """

    action: SafariStepAction
    ref: str | None = Field(default=None, max_length=16)
    text: str | None = Field(default=None, max_length=2000)
    key: str | None = Field(default=None, max_length=40)


class _Act(_NoArguments):
    steps: list[SafariStep] = Field(min_length=1, max_length=MAX_STEPS)


def _spec(name: str, description: str, model: type[BaseModel]) -> ToolSpec:
    return ToolSpec(name, description, cast(JsonObject, model.model_json_schema()))


def valid_page_url(url: str) -> bool:
    """Whether Max may open ``url`` in Safari: http or https, no credentials."""
    if "\\" in url or any(ord(char) < 33 for char in url):
        return False
    try:
        split = urlsplit(url)
        _ = split.port
        return (
            split.scheme in {"http", "https"}
            and bool(split.hostname)
            and split.username is None
            and split.password is None
        )
    except ValueError:
        return False


def is_secret_mark(mark: str) -> bool:
    """Whether a field's mark makes it one Max must not type into."""
    tokens = {token.strip().lower() for token in mark.split()}
    return bool(tokens & _SECRET_MARKS)


def is_hidden_mark(mark: str) -> bool:
    """Whether a field's value must never reach the model: a secret or card field."""
    tokens = {token.strip().lower() for token in mark.split()}
    return is_secret_mark(mark) or any(token.startswith("cc-") for token in tokens)


def render_view(page: PageRead, text_chars: int = MAX_TEXT_CHARS) -> str:
    """The page as text: address, title, elements with refs, then its text.

    The value of a secret or card field is never shown, even when a page
    sends it: the page script leaves it out, and this is the second guard
    (task 634 review). Such a field shows only that it is filled.
    """
    lines = [f"# {page.title}", f"url: {page.url}"]
    for element in page.elements:
        line = f'{element.ref} {element.role} "{element.name or ""}"'
        if is_hidden_mark(element.mark):
            if element.value or element.filled:
                line += " (filled)"
        elif element.value:
            line += f" value={element.value!r}"
        if element.checked is not None:
            line += " checked" if element.checked else " unchecked"
        if element.disabled:
            line += " disabled"
        lines.append(line)
    if page.more:
        lines.append(f"# {page.more} more elements: use safari_read again after scrolling")
    text = page.text[:text_chars]
    if page.text_chars > len(text):
        lines.append(f"# text truncated: {page.text_chars - len(text)} more characters")
    if text:
        lines.append(text)
    return "\n".join(lines)


def _element(page: PageRead, ref: str) -> PageElement | None:
    return next((element for element in page.elements if element.ref == ref), None)


class SafariTools:
    """Safari's tools, on the calling run's own tab."""

    def __init__(
        self,
        desk: SafariDesk,
        gate: Gate,
        engine_ports: frozenset[int] = frozenset(),
    ) -> None:
        self._desk = desk
        self._gate = gate
        self._engine_ports = engine_ports

    def registry(self) -> ToolRegistry:
        return ToolRegistry(
            (
                (
                    _spec(
                        "safari_open",
                        "Open a page in the owner's Safari, where they are already "
                        "signed in. Use browser tools for research; use this only when "
                        "the owner's own Safari session is needed.",
                        _Open,
                    ),
                    self.open,
                ),
                (
                    _spec(
                        "safari_read",
                        "Read the current Safari tab: its address, its elements with "
                        "refs, and the start of its text.",
                        _NoArguments,
                    ),
                    self.read,
                ),
                (
                    _spec(
                        "safari_act",
                        "Act in the current Safari tab with refs from the latest "
                        "safari_read: click, fill, select, check, uncheck or press. "
                        "Max never types a password or one-time code.",
                        _Act,
                    ),
                    self.act,
                ),
            )
        )

    def _page_rule(self, url: str) -> str | None:
        """Why Max may not read or act on ``url``, or ``None`` when it may."""
        if not valid_page_url(url):
            return "it is not an http or https page"
        if is_engine_url(url, self._engine_ports):
            return "it is Max's own engine"
        return None

    async def open(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        try:
            url = _Open.model_validate(arguments).url
        except ValidationError:
            return ToolResult("Give safari_open a valid URL.", True)
        if not valid_page_url(url):
            return ToolResult(
                "Only HTTP and HTTPS URLs without embedded credentials are allowed.", True
            )
        if is_engine_url(url, self._engine_ports):
            return ToolResult("Max does not open or read its own engine's pages.", True)
        decision = await self._gate.check(run, "safari_open", ToolTarget(url, "navigate"))
        if denied := await refused_result_off_loop(decision, "Max did not allow this page."):
            return denied
        try:
            pin = await self._desk.open(run.run_id, url, self._page_rule)
            page = await self._desk.read(run.run_id, MAX_ELEMENTS, MAX_TEXT_CHARS, self._page_rule)
        except SafariError as error:
            return self._failed("open", error)
        return ToolResult(f"Opened {pin.url} in Safari.\n{render_view(page, 2000)}", False)

    async def read(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        try:
            _NoArguments.model_validate(arguments)
        except ValidationError:
            return ToolResult("safari_read takes no arguments.", True)
        try:
            pin = await self._desk.front(run.run_id)
        except SafariError as error:
            return self._failed("read", error)
        url = pin.url
        if is_engine_url(url, self._engine_ports):
            return ToolResult("Max does not open or read its own engine's pages.", True)
        decision = await self._gate.check(run, "safari_read", ToolTarget(url, "read"))
        if denied := await refused_result_off_loop(decision, "Max did not allow this read."):
            return denied
        try:
            page = await self._desk.read(run.run_id, MAX_ELEMENTS, MAX_TEXT_CHARS, self._page_rule)
        except SafariError as error:
            return self._failed("read", error)
        if page.url != url:
            # The tab went on to another page since the pin: the gate
            # judges the page that was read, not the one before.
            decision = await self._gate.check(run, "safari_read", ToolTarget(page.url, "read"))
            if denied := await refused_result_off_loop(decision, "Max did not allow this read."):
                return denied
        return ToolResult(render_view(page), False)

    async def act(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        try:
            steps = _Act.model_validate(arguments).steps
        except ValidationError:
            return ToolResult("Give safari_act up to ten steps, each with what it needs.", True)
        page = self._desk.last_read(run.run_id)
        if page is None:
            return ToolResult("Read the Safari tab with safari_read before acting.", True)
        url = page.url
        planned: list[tuple[SafariStep, PageElement | None]] = []
        for step in steps:
            element = None
            if step.ref is not None:
                element = _element(page, step.ref)
                if element is None:
                    return ToolResult(
                        "Read the Safari tab again and use an element it lists.", True
                    )
            if refused := _step_problem(step, element):
                return ToolResult(refused, True)
            if (
                element is not None
                and step.action in ("fill", "select")
                and is_secret_mark(element.mark)
            ):
                return ToolResult(SECRET_FIELD_REFUSAL, True)
            planned.append((step, element))
        for step, element in planned:
            target = ToolTarget(
                url,
                step.action,
                role=element.role if element is not None else None,
                name=element.name if element is not None else None,
                key=step.key,
                text=step.text,
                fields=(element.mark,) if element is not None and element.mark else (),
            )
            decision = await self._gate.check(run, "safari_act", target)
            if denied := await refused_result_off_loop(decision, "Max did not allow this action."):
                return denied
        outcome: list[str] = []
        for step, element in planned:
            command: JsonObject = {"action": step.action}
            if step.ref is not None:
                command["ref"] = step.ref
                command["name"] = element.name if element is not None else ""
            if step.text is not None:
                command["text"] = step.text
            if step.key is not None:
                command["key"] = step.key
            try:
                answer: StepAnswer = await self._desk.step(run.run_id, command, self._page_rule)
            except SafariError as error:
                return self._failed("act", error)
            outcome.append(_step_text(step, answer))
            if not answer.done:
                return ToolResult("\n".join(outcome), True)
        try:
            place = await self._desk.settle(run.run_id, MAX_TEXT_CHARS, self._page_rule)
        except SafariError:
            return ToolResult("\n".join(outcome), False)
        return ToolResult("\n".join([*outcome, f"now at {place.url}", place.text[:2000]]), False)

    @staticmethod
    def _failed(what: str, error: SafariError) -> ToolResult:
        _LOG.info("safari_tool_failed", extra={"tool": what, "error": error.code})
        return ToolResult(str(error), True)


def _step_problem(step: SafariStep, element: PageElement | None) -> str | None:
    """What a step lacks, as words for the model, or ``None``."""
    needs_ref = step.action in ("click", "check", "uncheck", "fill", "select")
    if needs_ref and step.ref is None:
        return f"A {step.action} step needs a ref from the latest safari_read."
    if step.action in ("fill", "select") and not step.text:
        return f"A {step.action} step needs the text to put in."
    if step.action == "press" and not step.key:
        return "A press step needs the key to press."
    if element is not None and element.disabled:
        return f'{element.ref} "{element.name}" is disabled.'
    return None


def _step_text(step: SafariStep, answer: StepAnswer) -> str:
    """One step's outcome, in one line."""
    label = f"{step.action} {step.ref}" if step.ref else step.action
    if not answer.done:
        return f"{label}: {answer.detail}"
    verified = "" if answer.verified is None else f" (verified: {answer.verified})"
    return f"{label}: {answer.detail}{verified}"


__all__ = [
    "SafariStep",
    "SafariTools",
    "is_hidden_mark",
    "is_secret_mark",
    "render_view",
    "valid_page_url",
]
