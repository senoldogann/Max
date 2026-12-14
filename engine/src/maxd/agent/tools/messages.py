"""``messages_read``, ``messages_send`` and ``one_time_code`` (task 611).

Reading needs Full Disk Access and opens ``chat.db`` read-only; a missing
grant is the typed refusal naming the Settings pane. What a chat says is
other people's words, so it is fenced like web content and reported to
the taint seam. Sending goes through the approval gate as a send and asks
in every mode while the chat is tainted, then through the AppleScript
adapter. ``one_time_code`` returns only a code, its sender and its age,
matched to the site of the page the run is on. No message text reaches a
log, a step or a diagnostics line: results go to the model only.
"""

import asyncio
import re
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from secrets import token_hex
from typing import cast

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from maxd.agent.run_context import RunContext
from maxd.agent.taint import note_untrusted_read
from maxd.agent.tools.gate import Gate, ToolTarget, refusal_off_loop
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult, ToolSpec
from maxd.desktop.permissions import MESSAGES_BUNDLE_ID
from maxd.messages.codes import (
    DEFAULT_WINDOW_MINUTES,
    describe_code,
    newest_code,
)
from maxd.messages.logic import (
    MAX_MESSAGES,
    MAX_THREADS,
    NameLookup,
    format_threads,
    parse_recipient,
)
from maxd.messages.reader import MessagesReader
from maxd.messages.sender import AppleScriptSender, MessageSender, SendError
from maxd.messages.store import ChatDatabase, MessagesAccessError, MessagesUnavailable

#: The whole read result, fence included, stays within this many characters.
MAX_RESULT_CHARS = 8_000
#: How long one database read may take.
READ_TIMEOUT_SECONDS = 20.0
#: The longest text one send takes.
MAX_SEND_CHARS = 2_000

#: The host of the page the run is on, or ``None`` when it has none.
type PageHost = Callable[[RunContext], Awaitable[str | None]]


class _Read(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    chat: str = Field(default="", max_length=240)
    limit: int = Field(default=5, ge=1, le=MAX_MESSAGES)


class _Send(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    to: str = Field(min_length=1, max_length=240)
    text: str = Field(min_length=1, max_length=MAX_SEND_CHARS)


class _NoArguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


def fenced(body: str) -> str:
    """``body`` inside the messages fence, fitted to the character budget."""
    nonce = token_hex(8)
    opening = f'<messages nonce="{nonce}">\n'
    closing = f'\n</messages nonce="{nonce}">'
    safe = re.sub(r"</(?=messages)", r"<\\/", body, flags=re.IGNORECASE)
    room = MAX_RESULT_CHARS - len(opening) - len(closing)
    if len(safe) > room:
        safe = safe[: room - 1].rstrip() + "…"
    return f"{opening}{safe}{closing}"


async def no_page(_run: RunContext) -> str | None:
    return None


def _no_names(_handle: str) -> str | None:
    return None


class MessagesTools:
    def __init__(
        self,
        gate: Gate,
        reader: MessagesReader,
        sender: MessageSender,
        page_host: PageHost = no_page,
        names: NameLookup = _no_names,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._gate = gate
        self._reader = reader
        self._sender = sender
        self._page_host = page_host
        self._names = names
        self._now = now

    @classmethod
    def on_this_mac(cls, gate: Gate, page_host: PageHost) -> "MessagesTools":
        return cls(gate, ChatDatabase(), AppleScriptSender(), page_host)

    def registry(self) -> ToolRegistry:
        read = ToolSpec(
            "messages_read",
            "Read the owner's recent iMessage chats, or one chat by id; limit is per chat.",
            cast(JsonObject, _Read.model_json_schema()),
        )
        send = ToolSpec(
            "messages_send",
            "Send an iMessage to a phone number, an email or a chat id.",
            cast(JsonObject, _Send.model_json_schema()),
        )
        code = ToolSpec(
            "one_time_code",
            "The newest one-time code in Messages for the open page's site.",
            cast(JsonObject, _NoArguments.model_json_schema()),
        )
        return ToolRegistry(((read, self.read), (send, self.send), (code, self.code)))

    async def read(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        try:
            args = _Read.model_validate(arguments)
        except ValidationError:
            return ToolResult("Give messages_read an optional chat id and a limit.", True)
        if refusal := await self._read_refusal(run, "messages_read"):
            return ToolResult(refusal, True)
        zone = datetime.now().astimezone().tzinfo or UTC
        try:
            if not args.chat:
                threads = await self._off_loop(
                    lambda: self._reader.threads(MAX_THREADS, args.limit)
                )
            else:
                chat = args.chat
                one = await self._off_loop(lambda: self._reader.thread(chat, args.limit))
                if one is None:
                    return ToolResult("No Messages chat has that id.", True)
                threads = (one,)
        except (MessagesAccessError, MessagesUnavailable) as error:
            return ToolResult(str(error), True)
        except TimeoutError:
            return ToolResult("Reading Messages timed out. Try again.", True)
        note_untrusted_read(run, "messages_read")
        return ToolResult(fenced(format_threads(threads, zone, self._names)), False)

    async def code(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        try:
            _NoArguments.model_validate(arguments)
        except ValidationError:
            return ToolResult("one_time_code takes no arguments.", True)
        if refusal := await self._read_refusal(run, "one_time_code"):
            return ToolResult(refusal, True)
        now = self._now()
        host = await self._page_host(run)
        since = now - timedelta(minutes=DEFAULT_WINDOW_MINUTES)
        try:
            texts = await self._off_loop(lambda: self._reader.incoming_since(since))
        except (MessagesAccessError, MessagesUnavailable) as error:
            return ToolResult(str(error), True)
        except TimeoutError:
            return ToolResult("Reading Messages timed out. Try again.", True)
        note_untrusted_read(run, "one_time_code")
        found = newest_code(texts, now, DEFAULT_WINDOW_MINUTES, host)
        return ToolResult(describe_code(found, now, host, DEFAULT_WINDOW_MINUTES), False)

    async def send(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        try:
            args = _Send.model_validate(arguments)
        except ValidationError:
            return ToolResult(
                f"Give messages_send to and text (1 to {MAX_SEND_CHARS} characters).", True
            )
        try:
            recipient = parse_recipient(args.to)
        except ValueError as error:
            return ToolResult(str(error), True)
        target = ToolTarget(
            "", "send", name=recipient.value, app_bundle_id=MESSAGES_BUNDLE_ID, text=args.text
        )
        decision = await self._gate.check(run, "messages_send", target)
        if refusal := await refusal_off_loop(decision, "Sending denied."):
            return ToolResult(refusal, True)
        try:
            await self._sender.send(recipient, args.text)
        except SendError as error:
            return ToolResult(str(error), True)
        except TimeoutError:
            return ToolResult(
                "Messages did not answer in time; the message may or may not have gone. "
                "Check the chat with messages_read before sending again.",
                True,
            )
        return ToolResult(f"Messages accepted the message to {recipient.value}.", False)

    async def _read_refusal(self, run: RunContext, tool: str) -> str | None:
        decision = await self._gate.check(run, tool, ToolTarget("", tool))
        return await refusal_off_loop(decision, "Messages access denied.")

    async def _off_loop[T](self, read: Callable[[], T]) -> T:
        return await asyncio.wait_for(asyncio.to_thread(read), READ_TIMEOUT_SECONDS)
