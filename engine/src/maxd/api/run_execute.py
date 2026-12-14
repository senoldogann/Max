"""Execute a run with scoped access and persist its result."""

import asyncio
import logging
from collections.abc import AsyncGenerator, Callable, Generator
from contextlib import aclosing, contextmanager, nullcontext
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from time import perf_counter
from typing import TYPE_CHECKING, cast

from maxd.agent.local_time import LocalTimeUnavailable, system_locale
from maxd.agent.prompt import (
    build_system_prompt,
    context_block,
    current_time_line,
    with_current_time,
    with_scheduled_frame,
)
from maxd.agent.run_context import RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.schedule_actions import ScheduleAttempt, ScheduledActions
from maxd.api.go_run import GoTools, PublicGoPrompt
from maxd.api.run_crash import FinalWriteFailed
from maxd.api.text_job import TextJobInvalid
from maxd.approvals.broker import ApprovalBroker
from maxd.diagnostics.current import write_line
from maxd.diagnostics.run_lines import elapsed_ms, provider_call
from maxd.ideas.store import IdeaStoreError
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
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
    event_to_dict,
)
from maxd.providers.opencode_go import OpenCodeGo
from maxd.rich_items import MessageItem, stored_reply
from maxd.run_error_detail import NOT_SAVED_MESSAGE
from maxd.schedules.due import DueSlot
from maxd.schedules.rules import counts_toward_schedule_failure
from maxd.secret_requests.broker import SecretBroker
from maxd.settings import Settings
from maxd.store import Run, RunStore
from maxd.store.goals import ScheduleStore
from maxd.store.policy import PolicyCorruptError, PolicyStore, allows_web_search
from maxd.tool_steps import ToolStepEvent, utc_now_iso, web_search_step

if TYPE_CHECKING:
    from maxd.notify.notifier import PushNotifier

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class RunToolAccess:
    """A run's tool endpoint; ``web_search`` says whether it offers the provider's search.

    The search is offered per run, from the permission policy when the run
    starts: Web browsing on Block turns it off, and an unreadable policy
    fails closed. A Block set later in the run cannot reach a CLI that is
    already running; Max's own browser tools still refuse at once.
    """

    url: str
    tokens: RunTokens
    web_search: bool
    policy: PolicyStore
    scheduled_actions: ScheduledActions | None = None

    @contextmanager
    def lease(self, run: RunContext) -> Generator[McpConnection]:
        web_search = self.web_search and self._search_allowed(run)
        token = self.tokens.mint(run)
        try:
            yield McpConnection(self.url, token, web_search=web_search)
        finally:
            self.tokens.revoke(token)

    def _search_allowed(self, run: RunContext) -> bool:
        try:
            return allows_web_search(self.policy.read(), run.approval_mode)
        except PolicyCorruptError as error:
            logger.warning(
                "web_search_off_policy_unreadable",
                extra={"run_id": run.run_id, "error": str(error)},
            )
            return False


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


def owner_prompt(
    data_dir: Path,
    base: str,
    now: Callable[[], datetime],
    zone: Callable[[], str],
    history: list[ChatMessage],
    scheduled: bool = False,
) -> ProviderPrompt:
    """Read per run: the owner may edit SOUL.md or MEMORY.md while maxd runs.

    ``base`` is the provider's base prompt, or ``TOOL_FREE_BASE_PROMPT``
    for a run without tool access. ``zone`` names the IANA zone the run
    reads the owner's time in: the Mac's own for a chat, the schedule's
    for a scheduled run. The day goes into the system prompt and the hour
    and minute into the latest user turn, so the system prompt stays the
    same all day. A scheduled run also carries the firing frame in that
    turn; neither line is stored in the conversation.
    """
    contents = MemoryFiles(data_dir, DEFAULT_TEMPLATES_DIR).read()
    moment, place = now(), zone()
    context = context_block(moment, place, system_locale())
    system = build_system_prompt(base, contents, context)
    if scheduled:
        history = with_scheduled_frame(history)
    return ProviderPrompt(with_current_time(history, current_time_line(moment, place)), system)


def keep_event(event: StreamEvent) -> StreamEvent | None:
    """Preserve tool identity, but never journal newly supplied replay field values."""
    if isinstance(event, ToolCall) and event.name == "browser_action_run":
        return ToolCall(event.id, event.name)
    return event


@dataclass(frozen=True, slots=True)
class _Outcome:
    event: Done | Error
    reply: str = ""
    items: tuple[MessageItem, ...] = ()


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


async def _stream_run(
    settings: Settings,
    provider: Provider,
    run: RunContext,
    plan: RunPlan,
    mcp: McpConnection | None,
    prompt: ProviderPrompt | None = None,
    attempt: ScheduleAttempt | None = None,
) -> _Outcome:
    store = RunStore(settings.database_path)
    prompt = prompt if prompt is not None else plan.prompt()
    text: list[str] = []
    if plan.prompt_version is not None:
        await asyncio.to_thread(store.record_prompt_version, run.run_id, plan.prompt_version)
    started = perf_counter()
    system = prompt.system
    if attempt is not None:
        system += "\n\n" + attempt.provider_note()
    go = plan.access if isinstance(plan.access, GoTools) else None
    events = (
        go.stream(provider, ProviderPrompt(prompt.history, system), run)
        if go is not None and isinstance(provider, OpenCodeGo)
        else provider.stream(prompt.history, system, mcp, plan.choice)
    )
    cleanup = (
        aclosing(cast(AsyncGenerator[StreamEvent], events))
        if (go is not None or plan.finish_private_reply is not None)
        and isinstance(events, AsyncGenerator)
        else nullcontext(events)
    )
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
                    # A question ended the reply. Stop reading here, so the text
                    # before the question stays the body and every event after it
                    # is dropped; the model is never trusted to stop by itself.
                    return _Outcome(Done(), "".join(text), run.activity.items())
                if isinstance(event, Done):
                    # A private reply is committed later, in the shielded
                    # commit step (_commit_outcome), with the run's outcome.
                    return _Outcome(event, "".join(text), run.activity.items())
                if isinstance(event, Error):
                    if plan.finish_private_reply is not None:
                        event = Error(event.code, "The provider could not complete this job.")
                    code = event.code
                    return _Outcome(event, "")
                kept = plan.keep(event)
                if kept is None:
                    continue
                await persist_event(store, run.run_id, kept)
                if isinstance(kept, ToolCall) and kept.name == "web_search":
                    # The CLI's own search never reaches the MCP server, so
                    # its step is built here from the stream's tool call:
                    # outcome unknown, no duration, never the query.
                    await persist_event(store, run.run_id, web_search_step(kept.id, utc_now_iso()))
                if isinstance(kept, TextDelta):
                    text.append(kept.text)
        code = "transient"
        return _Outcome(Error("transient", "provider stream ended without a terminal event"), "")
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
        write_line(provider_call(settings.provider, run.run_id, elapsed_ms(started), code))


@dataclass(frozen=True, slots=True)
class StartFailure:
    """Why a run could not start; ``desktop`` marks the desktop-readiness cause."""

    message: str
    desktop: bool


type FinalizeRun = Callable[[Path, Run, Error | Done, str, str | None, int | None], bool]


def finish_existing_run(
    path: Path,
    run: Run,
    event: Error | Done,
    reply: str,
    items_json: str | None = None,
    items_schema: int | None = None,
) -> bool:
    """Finish the scheduled/private path in one guarded transaction.

    The reply, its typed items, the terminal event and the status commit
    together (the reply linked to the run), mirroring the chat path, so a
    crash between them cannot leave a second terminal event for recovery to
    add.
    """
    return RunStore(path).finish_existing_run(run, event, reply, items_json, items_schema)


def record_schedule_outcome(
    database_path: Path, record: Run, event: Done | Error, desktop_failure: bool
) -> int | None:
    """Feed a scheduled run's outcome to its failure streak.

    Returns the streak after a counted failure, else None. Counting
    happens whether or not pushes are configured: the streak, and
    switching off at its limit, are the schedule's own rule, not a
    side effect of having an APNs key. A store failure is logged
    and never touches the run's own outcome.
    """
    if record.schedule_id is None:
        return None
    try:
        schedules = ScheduleStore(database_path)
        if isinstance(event, Done):
            schedules.record_success(record.schedule_id)
            return None
        if desktop_failure or not counts_toward_schedule_failure(event.code):
            return None
        return schedules.record_failure(record.schedule_id)
    except Exception as error:
        logger.warning(
            "schedule_failure_record_failed",
            extra={"schedule_id": record.schedule_id, "error": type(error).__name__},
            exc_info=True,
        )
        return None


@contextmanager
def _tool_lease(
    access: RunToolAccess | GoTools | None, run: RunContext
) -> Generator[McpConnection | None]:
    if isinstance(access, RunToolAccess):
        with access.lease(run) as connection:
            yield connection
    elif isinstance(access, GoTools):
        with access.access.lease(run):
            yield None
    else:
        yield None


GO_TOTAL_SECONDS = 15 * 60


def _valid_go_plan(settings: Settings, provider: Provider, record: Run, plan: RunPlan) -> bool:
    go_provider = isinstance(provider, OpenCodeGo)
    go_plan = isinstance(plan.access, GoTools) or isinstance(plan.prompt, PublicGoPrompt)
    if not go_provider and not go_plan and settings.provider != "opencode-go":
        return True
    if not go_provider or settings.provider != "opencode-go" or record.provider != "opencode-go":
        return False
    if (
        not isinstance(plan.prompt, PublicGoPrompt)
        or plan.finish_private_reply is not None
        or plan.prompt_version is not None
        or plan.keep is not keep_event
    ):
        return False
    if plan.prompt.with_tools:
        return isinstance(plan.access, GoTools) and record.schedule_id is None
    return plan.access is None


async def _stream_with_lease(
    settings: Settings,
    provider: Provider,
    run: RunContext,
    plan: RunPlan,
    prompt: ProviderPrompt,
    scheduled: ScheduledActions | None,
) -> tuple[_Outcome, ScheduleAttempt | None]:
    """Stream under the run's tool lease, replaying a schedule first.

    The scheduled replay runs inside the lease, before the provider
    turn, and its attempt comes back for the schedule bookkeeping.
    A Go run has no scheduled actions (its access is ``GoTools`` or
    nothing), so the replay can never reach it; its whole stream,
    tool rounds included, stays inside the Go deadline.
    """
    go = isinstance(provider, OpenCodeGo)
    deadline = asyncio.timeout(GO_TOTAL_SECONDS if go else None)
    attempt: ScheduleAttempt | None = None
    try:
        async with deadline:
            with _tool_lease(plan.access, run) as connection:
                if scheduled is not None and plan.due is not None:
                    attempt = await scheduled.before(run, plan.due)
                    if attempt is not None:
                        await persist_event(
                            RunStore(settings.database_path),
                            run.run_id,
                            ToolCall(f"scheduled-replay-{run.run_id}", "browser_action_run"),
                        )
                outcome = await _stream_run(
                    settings, provider, run, plan, connection, prompt, attempt
                )
                return outcome, attempt
    except TimeoutError:
        if not deadline.expired():
            raise
        outcome = _Outcome(Error("timed_out", "OpenCode Go reached Max's 15-minute run limit."))
        return outcome, attempt


def _step_sink(database_path: Path, run_id: str) -> Callable[[ToolStepEvent], None]:
    """Persist a run's tool steps as they finish, in call order.

    The write is synchronous, like the approval store's: a step lands
    before the tool result returns to the model, so it can never race
    the terminal event and be dropped after it. A store failure is
    logged and never fails the call the step accounts for.
    """
    store = RunStore(database_path)

    def record(step: ToolStepEvent) -> None:
        try:
            store.append_event(run_id, step)
        except Exception as error:
            logger.warning(
                "tool_step_persist_failed",
                extra={"run_id": run_id, "error": type(error).__name__},
            )

    return record


async def execute_run(
    settings: Settings,
    provider: Provider | None,
    broker: ApprovalBroker,
    record: Run,
    plan: RunPlan,
    failure: StartFailure | None,
    notify: "PushNotifier | None",
    owner_visible: bool,
    finalize: FinalizeRun,
    secret_broker: SecretBroker | None = None,
) -> None:
    run = RunContext(
        record.id,
        record.approval_mode,
        record.schedule_id,
        conversation_id=record.conversation_id,
        schedule_goal=plan.due.schedule.prompt if plan.due is not None else None,
    )
    run.activity.step_sink = _step_sink(settings.database_path, record.id)
    scheduled = plan.access.scheduled_actions if isinstance(plan.access, RunToolAccess) else None
    attempt = None
    if provider is None or failure is not None:
        reason = failure.message if failure is not None else "no provider is configured"
        outcome = _Outcome(Error("unavailable", reason), "")
    elif not _valid_go_plan(settings, provider, record, plan):
        outcome = _Outcome(Error("unavailable", "This run cannot use OpenCode Go."))
    else:
        try:
            prompt = plan.prompt()
            outcome, attempt = await _stream_with_lease(
                settings, provider, run, plan, prompt, scheduled
            )
        except TextJobInvalid as error:
            logger.warning("text_job_invalid_output", extra={"run_id": run.run_id})
            outcome = _Outcome(Error("malformed", str(error)), "")
        except LocalTimeUnavailable as error:
            # Its message says how to fix the zone; it holds no prompt data.
            logger.warning("run_local_time_unavailable", extra={"run_id": run.run_id})
            outcome = _Outcome(Error("unavailable", str(error)), "")
        except Exception as error:
            # Provider failures may include prompt data or credentials in their text.
            kind = type(error).__name__
            safe = RuntimeError(f"Provider failure: {kind}")
            logger.error(
                "run_failed",
                extra={"run_id": run.run_id, "error": kind},
                exc_info=(RuntimeError, safe, error.__traceback__),
            )
            outcome = _Outcome(Error("transient", "provider failed"), "")
        finally:
            broker.end_run(run.run_id)
            if secret_broker is not None:
                secret_broker.end_run(run.run_id)
    desktop_failure = failure is not None and failure.desktop
    outcome, finalized, schedule_failures = await _commit_shielded(
        settings, record, outcome, plan, finalize, notify, owner_visible, desktop_failure
    )
    if finalized:
        if (
            scheduled is not None
            and plan.due is not None
            and isinstance(outcome.event, Done)
            and not run.activity.turn_ended()
        ):
            await scheduled.done(run, plan.due, attempt)
        await _notify_ended(
            notify, record, outcome, owner_visible, desktop_failure, schedule_failures
        )


async def _commit_shielded(
    settings: Settings,
    record: Run,
    outcome: _Outcome,
    plan: RunPlan,
    finalize: FinalizeRun,
    notify: "PushNotifier | None",
    owner_visible: bool,
    desktop_failure: bool,
) -> tuple[_Outcome, bool, int | None]:
    """Commit the outcome shielded from a stop cancelling this task.

    Never publish a terminal event while its tool token is still
    authorized: the lease has ended before this commit starts. The
    committed outcome, a private reply's own commit and the schedule
    bookkeeping are one durable step: a stop cancelling this task
    while they are saved must not separate them, so the commit runs
    shielded and a cancel waits for it, as persist_event protects a
    write. A cancel that meets a finished commit still notifies
    before it propagates; a commit failure with no cancel raises
    FinalWriteFailed for the launcher.
    """
    commit = asyncio.ensure_future(
        _commit_outcome(
            settings.database_path,
            record,
            outcome,
            plan.finish_private_reply,
            finalize,
            desktop_failure,
        )
    )
    try:
        return await asyncio.shield(commit)
    except asyncio.CancelledError:
        await asyncio.wait({commit})
        if (commit_error := commit.exception()) is not None:
            logger.error(
                "run_finalize_failed",
                extra={"run_id": record.id, "error": type(commit_error).__name__},
                exc_info=commit_error,
            )
            raise
        outcome, finalized, schedule_failures = commit.result()
        if finalized:
            await _notify_ended(
                notify, record, outcome, owner_visible, desktop_failure, schedule_failures
            )
        raise
    except Exception as error:
        # Nobody stopped this run: the commit itself raised, so the
        # launcher ends the row as a result that could not be saved,
        # not as a cancellation. A cancel that met a failing commit
        # ends the task cancelled above (after run_finalize_failed),
        # so the stop, watchdog or shutdown ending it writes the
        # ending; only a commit failure with no cancel reaches here.
        raise FinalWriteFailed(f"final write failed: {type(error).__name__}") from error


async def _commit_outcome(
    database_path: Path,
    record: Run,
    outcome: _Outcome,
    finish_private_reply: Callable[[], str] | None,
    finalize: FinalizeRun,
    desktop_failure: bool,
) -> tuple[_Outcome, bool, int | None]:
    """Commit a private reply, the outcome and its schedule bookkeeping as one step.

    Returns the outcome as committed: a private reply's own commit turns
    it into the reply that commit returned, or into ``malformed``.
    """
    if finish_private_reply is not None and isinstance(outcome.event, Done):
        outcome = await _finish_private_reply(record.id, outcome, finish_private_reply)
    reply, items_json, items_schema = stored_reply(outcome.reply, outcome.items)
    finalized = await asyncio.to_thread(
        finalize, database_path, record, outcome.event, reply, items_json, items_schema
    )
    if not finalized:
        return outcome, False, None
    failures = await asyncio.to_thread(
        record_schedule_outcome, database_path, record, outcome.event, desktop_failure
    )
    return outcome, True, failures


async def _finish_private_reply(
    run_id: str, outcome: _Outcome, finish: Callable[[], str]
) -> _Outcome:
    """Commit a text job's validated reply (the ideas store fsyncs) off the loop.

    A commit that cannot write ends the run with that reason: the provider
    answered and maxd keeps running, so neither "provider failed" nor
    "interrupted" would be true.
    """
    try:
        reply = await asyncio.to_thread(finish)
    except TextJobInvalid as error:
        logger.warning("text_job_invalid_output", extra={"run_id": run_id})
        return _Outcome(Error("malformed", str(error)), "")
    except (OSError, IdeaStoreError) as error:
        logger.error(
            "text_job_commit_failed",
            extra={"run_id": run_id, "error": type(error).__name__},
            exc_info=error,
        )
        return _Outcome(Error("transient", NOT_SAVED_MESSAGE), "")
    return _Outcome(outcome.event, reply, outcome.items)


async def _notify_ended(
    notify: "PushNotifier | None",
    record: Run,
    outcome: _Outcome,
    owner_visible: bool,
    desktop_failure: bool,
    schedule_failures: int | None,
) -> None:
    """Queue the ended run's push; notifier methods only queue a delivery
    and never wait on the network."""
    if notify is None:
        return
    event = outcome.event
    try:
        if isinstance(event, Error) and desktop_failure:
            await notify.desktop_blocked(record, event.message, owner_visible)
        else:
            await notify.run_ended(record, event, outcome.reply, owner_visible, schedule_failures)
    except Exception as error:
        logger.warning("push_hook_failed", extra={"error": type(error).__name__}, exc_info=True)
