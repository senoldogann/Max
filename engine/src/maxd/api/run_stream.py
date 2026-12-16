"""Plan a run's prompt and tool access, and stream its provider events."""

import asyncio
import logging
from collections.abc import Callable, Generator
from contextlib import aclosing, contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from time import perf_counter
from typing import Literal

from maxd.agent.firing_frames import HOOK_FIRING_FRAME, SCHEDULED_FIRING_FRAME, with_firing_frame
from maxd.agent.history import ToolUse, digest_tool_uses
from maxd.agent.instant.grammar import InstantIntent
from maxd.agent.local_time import system_locale
from maxd.agent.progress import SILENCE_LIMIT_SECONDS, SILENCE_MESSAGE
from maxd.agent.prompt import (
    build_system_prompt,
    context_block,
    current_time_line,
    with_current_time,
)
from maxd.agent.run_context import RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.agent.taint import taints_conversation
from maxd.agent.tools.schedule_actions import ScheduleAttempt, ScheduledActions
from maxd.agent.tools.taint import mark_tainted
from maxd.api.go_run import GoTools
from maxd.api.run_silence import SilenceTimeout, watched_events
from maxd.api.text_job import TextJobInvalid
from maxd.desktop.clipboard_text import CLIPBOARD_FENCE_PREFIX
from maxd.diagnostics.current import write_line
from maxd.diagnostics.run_lines import elapsed_ms, provider_call
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.memory.entries import entry_bases
from maxd.model_choice import ModelChoice
from maxd.providers.base import (
    ChatMessage,
    Done,
    Error,
    ErrorCode,
    McpConnection,
    Provider,
    ProviderPrompt,
    RunEvent,
    StreamEvent,
    TextDelta,
    ToolCall,
    ToolResult,
    Usage,
)
from maxd.providers.events import event_to_dict
from maxd.providers.opencode_go import OpenCodeGo
from maxd.rich_items import MessageItem
from maxd.schedules.due import DueSlot
from maxd.settings import Settings
from maxd.store import RunStore
from maxd.store.conversation_taint import ConversationTaintStore
from maxd.tool_steps import stream_step, utc_now_iso

logger = logging.getLogger(__name__)

#: The CLI's own tools, as its parser names them, whose steps come from the stream:
#: only a sub-agent start, since web search is Max's own MCP tool (task 351).
STREAM_STEP_TOOLS = frozenset({"subagent"})


@dataclass(frozen=True, slots=True)
class RunToolAccess:
    """A run's tool endpoint and the token set its leases come from.

    Web search is one of Max's own tools on that endpoint (task 351), so the
    permission policy reaches it through the approval gate on every call,
    like any browser tool: a Block set mid-run refuses the next search.
    """

    url: str
    tokens: RunTokens
    scheduled_actions: ScheduledActions | None = None
    private_diagnostics: bool = False
    #: Whether its runs may start the provider's sub-agents (task 547): chat,
    #: scheduled, hook and resume runs, never the memory tidy run or a skill run.
    sub_agents: bool = False

    @contextmanager
    def lease(self, run: RunContext) -> Generator[McpConnection]:
        # Before the token exists, so no call can reach the run without the flag set.
        run.activity.sub_agents = self.sub_agents
        token = self.tokens.mint(run)
        try:
            yield McpConnection(
                self.url,
                token,
                private_diagnostics=self.private_diagnostics,
                sub_agents=self.sub_agents,
            )
        finally:
            self.tokens.revoke(token)


@dataclass(frozen=True, slots=True)
class RunPlan:
    """What one run sends its provider, which tools it may reach, and which events it keeps.

    ``prompt`` is built when the provider call starts, not when the run is
    queued, so a queued chat reads the files and the clock at its turn.
    ``prompt_version`` is the system prompt version a run built on Max's own
    prompt records then; a run on its own prompt (tidy, ideas) has none.
    ``choice`` is the model and effort this run asks for: the settings value,
    or the schedule's own override.
    """

    prompt: Callable[[], ProviderPrompt]
    access: RunToolAccess | GoTools | None
    keep: Callable[[StreamEvent], StreamEvent | None]
    choice: ModelChoice
    finish_private_reply: Callable[[], str] | None = None
    prompt_version: int | None = None
    due: DueSlot | None = None
    #: A chat or scheduled run stores a digest of its tool calls and their
    #: results with the reply (task 338). Private runs (memory tidy, text
    #: jobs) never do: their tool results can hold memory text or private
    #: input that must not be recorded.
    keep_tool_digest: bool = False
    #: The instant command admission let this owner turn run without a
    #: model turn (task 691); decided only in the chat queue's owner-chat
    #: branch. ``None`` is the normal provider path.
    instant: InstantIntent | None = None


def owner_prompt(
    data_dir: Path,
    base: str,
    now: Callable[[], datetime],
    zone: Callable[[], str],
    history: list[ChatMessage],
    frame: Literal["chat", "scheduled", "hook"] = "chat",
) -> ProviderPrompt:
    """Read per run: the owner may edit IDENTITY.md, SOUL.md or MEMORY.md while maxd runs.

    ``base`` is the provider's base prompt, or ``TOOL_FREE_BASE_PROMPT``
    for a run without tool access. ``zone`` names the IANA zone the run
    reads the owner's time in: the Mac's own for a chat, the schedule's
    for a scheduled run. The day goes into the system prompt and the hour
    and minute into the latest user turn, so the system prompt stays the
    same all day. A scheduled run also carries the firing frame in that
    turn; neither line is stored in the conversation. A hook run
    carries the signed-hook frame instead of the scheduled one.
    """
    contents = MemoryFiles(data_dir, DEFAULT_TEMPLATES_DIR).read()
    moment, place = now(), zone()
    context = context_block(moment, place, system_locale())
    system = build_system_prompt(base, contents, context)
    if frame == "scheduled":
        history = with_firing_frame(history, SCHEDULED_FIRING_FRAME)
    elif frame == "hook":
        history = with_firing_frame(history, HOOK_FIRING_FRAME)
    # The bases ride with the prompt, from the same read that built it,
    # so the run's memory writes check this snapshot (task 729).
    return ProviderPrompt(
        with_current_time(history, current_time_line(moment, place)),
        system,
        memory_bases=entry_bases(contents.memory),
    )


def keep_event(event: StreamEvent) -> StreamEvent | None:
    """Keep tool identity without skill proposal text, replay or clipboard data, or Contacts."""
    if isinstance(event, ToolCall) and event.name in {
        "browser_action_run",
        "skill_propose",
        "contacts_lookup",
        "desktop_clipboard_write",
    }:
        return ToolCall(event.id, event.name, agent=event.agent, depth=event.depth)
    return event


@dataclass(frozen=True, slots=True)
class RunOutcome:
    event: Done | Error
    reply: str = ""
    items: tuple[MessageItem, ...] = ()
    digest: str | None = None
    picture_id: str | None = None


async def persist_event(store: RunStore, run_id: str, event: RunEvent) -> None:
    """Commit one streamed event on a worker thread, off the event loop.

    A commit per delta on the loop used to stall every request and SSE
    reader behind it (task 183). A stop cancels the run task and then
    writes the terminal event; a cancel that returned while this commit
    was still running could store the delta after that terminal event,
    so a cancel waits for the commit before it propagates.
    """
    dropped = {"run_id": run_id, "event_type": event_to_dict(event)["type"]}
    write = asyncio.ensure_future(asyncio.to_thread(store.append_event, run_id, event))
    try:
        event_id = await asyncio.shield(write)
    except asyncio.CancelledError:
        await asyncio.wait({write})
        failure = write.exception()
        if failure is not None:
            logger.error(
                "run_event_persist_failed",
                extra={"run_id": run_id, "error": type(failure).__name__},
                exc_info=failure,
            )
        elif write.result() == 0:
            logger.warning("run_event_dropped_after_terminal", extra=dropped)
        raise
    if event_id == 0:
        # The run ended while this event was streaming; the terminal
        # event stays last and this one is refused by the store.
        logger.warning("run_event_dropped_after_terminal", extra=dropped)


@dataclass(slots=True)
class ToolLedger:
    """A run's tool calls and results, for the reply's digest (task 338).

    The caller consumes the internal ``ToolResult`` events into
    ``note_result`` (they are never persisted or sent to the apps) and
    remembers ``ToolCall`` events through ``note_call`` so a result can
    name its call. A run that keeps no digest (private runs) records
    nothing.
    """

    keep: bool
    calls: dict[str, ToolCall] = field(default_factory=dict)
    uses: list[ToolUse] = field(default_factory=list)

    def note_call(self, event: ToolCall) -> None:
        self.calls[event.id] = event

    def note_result(self, event: ToolResult) -> None:
        if not self.keep:
            return
        call = self.calls.pop(event.id, None)
        # Without a matching call we cannot tell whether the result is private.
        if call is None:
            return
        # The fence is a second check on a clipboard read's result (task 631).
        if call.name == "desktop_clipboard_read" or event.text.startswith(CLIPBOARD_FENCE_PREFIX):
            return
        if call.name == "skill_propose":
            return
        if call.name == "contacts_lookup":
            self.uses.append(
                ToolUse(call.name, None, "private details not retained", event.is_error)
            )
            return
        self.uses.append(ToolUse(call.name, call.arguments_json, event.text, event.is_error))

    def digest(self) -> str | None:
        return digest_tool_uses(self.uses) if self.keep else None


def _stopped_outcome(run: RunContext) -> RunOutcome | None:
    """The watchdog's stop as the run's outcome, else None. The launcher's
    stop path normally ends it first (task 370); this fallback covers a run
    with no sink, and the store keeps the terminal event to one."""
    stopped = run.activity.stop_reason()
    if stopped is None:
        return None
    return RunOutcome(Error("no_progress", stopped), "")


async def _keep_event(
    store: RunStore, run: RunContext, plan: RunPlan, ledger: ToolLedger, event: StreamEvent
) -> StreamEvent | None:
    """Persist what the plan keeps of one stream event, and return it."""
    if isinstance(event, ToolCall):
        # Before anything awaits: the MCP call this names may
        # already be running, and its step reads the agent here.
        run.activity.note_call_agent(event.id, event.agent, event.depth, event.agent_type)
        run.activity.note_call_timing(event.id, event.model_gap_ms, event.ttft_ms)
    kept = plan.keep(event)
    if isinstance(kept, ToolCall):
        # The digest records the kept call, so a redacted
        # replay (keep_event) keeps its field values out of
        # the digest too, not only out of the journal.
        ledger.note_call(kept)
    if kept is None:
        return None
    await persist_event(store, run.run_id, kept)
    if isinstance(kept, ToolCall) and kept.name in STREAM_STEP_TOOLS:
        # A sub-agent start never reaches the MCP server, so its
        # step is built here from the stream's tool call: outcome
        # unknown, no duration, never the sub-agent's instructions.
        step = stream_step(kept.id, kept.name, utc_now_iso(), agent=kept.agent, depth=kept.depth)
        await persist_event(store, run.run_id, step)
    return kept


def _reply_text(text: list[TextDelta], start: int) -> str:
    """Join reply deltas without the separator for a discarded earlier turn."""
    parts = [delta.text for delta in text[start:]]
    if start and parts and text[start].starts_turn:
        parts[0] = parts[0].removeprefix("\n\n")
    return "".join(parts)


async def stream_run(
    settings: Settings,
    provider: Provider,
    run: RunContext,
    plan: RunPlan,
    mcp: McpConnection | None,
    prompt: ProviderPrompt | None = None,
    attempt: ScheduleAttempt | None = None,
    approval_waiting: Callable[[], bool] | None = None,
    silence_limit: float = SILENCE_LIMIT_SECONDS,
) -> RunOutcome:
    store = RunStore(settings.database_path)
    text: list[TextDelta] = []
    ttft_ms: int | None = None
    model_gap_ms: int | None = None
    usage: Usage | None = None
    tail_start = 0
    question_start: int | None = None
    ledger = ToolLedger(plan.keep_tool_digest)
    prompt = prompt if prompt is not None else plan.prompt()
    if prompt.memory_bases is not None:
        # Before the provider can call a tool: what this run saw of
        # MEMORY.md, for its writes to check against (task 729).
        run.memory_view.record(prompt.memory_bases)
    if plan.prompt_version is not None and plan.instant is None:
        await asyncio.to_thread(store.record_prompt_version, run.run_id, plan.prompt_version)
    started = perf_counter()
    system = prompt.system
    if attempt is not None:
        system += "\n\n" + attempt.provider_note()
    prompt_chars = len(system)
    history_chars = sum(len(message.text) for message in prompt.history)
    prompt_version = plan.prompt_version
    go = plan.access if isinstance(plan.access, GoTools) else None
    events = (
        go.stream(provider, ProviderPrompt(prompt.history, system), run)
        if go is not None and isinstance(provider, OpenCodeGo)
        else provider.stream(prompt.history, system, mcp, plan.choice)
    )
    # The silence watch wraps the stream and closes it on the way out, so a
    # run ended here (silence, progress stop, a private reply) never leaves
    # the provider child running behind its terminal event.
    watched = watched_events(
        events,
        run.activity,
        approval_waiting if approval_waiting is not None else lambda: False,
        silence_limit,
    )
    cleanup = aclosing(watched)
    # One provider line per stream, whatever ends it. A raise gets the run's own code
    # (execute_run's ``malformed`` or ``transient``); a stop, watchdog or shutdown
    # cancel is ``interrupted``, and ``run_finalized`` says which of the three.
    # A reply that the commit step rejects or cannot save leaves this line
    # without a code: the provider answered, and ``run_finalized`` has the reason.
    code: ErrorCode | None = None
    try:
        async with cleanup as stream:
            async for event in stream:
                if run.activity.turn_ended():
                    # The card is part of the answer, not another work step.
                    # Keep its introduction and never read past the question.
                    start = question_start if question_start is not None else tail_start
                    return RunOutcome(Done(), _reply_text(text, start), run.activity.items())
                stopped = _stopped_outcome(run)
                if stopped is not None:
                    code = "no_progress"
                    return stopped
                if isinstance(event, Usage):
                    usage = event
                if isinstance(event, Done):
                    ttft_ms = event.ttft_ms
                    # A private reply is committed later, in the shielded
                    # commit step (_commit_outcome), with the run's outcome.
                    if plan.finish_private_reply is not None:
                        reply = _reply_text(text, 0)
                    else:
                        tail = _reply_text(text, tail_start)
                        reply = tail if tail.strip() else _reply_text(text, 0)
                    return RunOutcome(event, reply, run.activity.items(), ledger.digest())
                if isinstance(event, Error):
                    if plan.finish_private_reply is not None:
                        event = Error(event.code, "The provider could not complete this job.")
                    code = event.code
                    return RunOutcome(event, "")
                if (
                    isinstance(event, ToolCall)
                    and event.name != "web_fetch"
                    and taints_conversation(event.name)
                ):
                    # Max's tools mark before they run; this second mark covers
                    # a tainting call the stream reports (web_search included)
                    # before its result reaches the model's next step.
                    # ``web_fetch`` always runs through Max's registry, whose
                    # wrapper snapshots the latch and then marks (task 358):
                    # marking here first would make a clean conversation's
                    # first fetch ask as a send, though its address was chosen
                    # before any outside text entered.
                    await mark_tainted(ConversationTaintStore(settings.database_path), run)
                if isinstance(event, ToolCall):
                    model_gap_ms = event.model_gap_ms
                if isinstance(event, ToolResult):
                    ledger.note_result(event)
                    continue
                kept = await _keep_event(store, run, plan, ledger, event)
                if isinstance(kept, TextDelta):
                    if kept.starts_turn:
                        # A turn break with no tool call before it is a retry that took
                        # back the text before it; after a tool call it is the same index.
                        tail_start = len(text)
                    text.append(kept)
                elif isinstance(kept, ToolCall):
                    question_start = tail_start if kept.name == "ask_owner" else None
                    tail_start = len(text)
        stopped = _stopped_outcome(run)
        if stopped is not None:
            code = "no_progress"
            return stopped
        code = "transient"
        return RunOutcome(Error("transient", "provider stream ended without a terminal event"), "")
    except SilenceTimeout:
        logger.warning("run_silent", extra={"run_id": run.run_id})
        code = "timed_out"
        return RunOutcome(Error("timed_out", SILENCE_MESSAGE), "")
    except asyncio.CancelledError:
        code = "interrupted"
        raise
    except TextJobInvalid:
        code = "malformed"
        raise
    except Exception:
        code = "transient"
        raise
    finally:
        # A call the stream has not named by now never will be: refuse it at once.
        run.activity.close_stream()
        write_line(
            provider_call(
                settings.provider,
                run.run_id,
                elapsed_ms(started),
                code,
                ttft_ms,
                prompt_chars=prompt_chars,
                history_chars=history_chars,
                prompt_version=prompt_version,
                tokens_in=(
                    usage.fresh_input_tokens
                    if usage is not None and usage.fresh_input_tokens is not None
                    else (usage.input_tokens if usage is not None else None)
                ),
                tokens_out=usage.output_tokens if usage is not None else None,
                cache_read=usage.cache_read_tokens if usage is not None else None,
                cache_creation=usage.cache_creation_tokens if usage is not None else None,
                num_turns=usage.num_turns if usage is not None else None,
                model_gap_ms=model_gap_ms,
            )
        )
