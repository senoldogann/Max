"""Execute a run with scoped access and persist its result."""

import asyncio
import logging
import sqlite3
from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING

from maxd.agent.instant.provider import InstantProvider
from maxd.agent.local_time import LocalTimeUnavailable, system_locale
from maxd.agent.progress import SILENCE_LIMIT_SECONDS as SILENCE_LIMIT_SECONDS
from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.schedule_actions import ScheduleAttempt, ScheduledActions
from maxd.api.go_run import GoTools
from maxd.api.run_crash import FinalWriteFailed
from maxd.api.run_go_plan import tool_lease, valid_go_plan
from maxd.api.run_step_sink import step_sink
from maxd.api.run_stream import RunOutcome, stream_run
from maxd.api.run_stream import RunPlan as RunPlan
from maxd.api.run_stream import RunToolAccess as RunToolAccess
from maxd.api.run_stream import keep_event as keep_event
from maxd.api.run_stream import owner_prompt as owner_prompt
from maxd.api.run_stream import persist_event as persist_event
from maxd.api.text_job import TextJobInvalid
from maxd.approvals.broker import ApprovalBroker
from maxd.ideas.store import IdeaStoreError
from maxd.live.handoff import OwnerControl
from maxd.media.feed_picture import FeedPictures
from maxd.providers.base import Done, Error, Provider, ProviderPrompt, ToolCall
from maxd.providers.opencode_go import OpenCodeGo
from maxd.rich_items import stored_reply
from maxd.run_error_detail import NOT_SAVED_MESSAGE
from maxd.schedules.rules import counts_toward_schedule_failure
from maxd.secret_requests.broker import SecretBroker
from maxd.settings import Settings
from maxd.store import Run, RunStore
from maxd.store.conversation_taint import ConversationMissingError, ConversationTaintStore
from maxd.store.feed import is_feed_item_run, set_feed_picture
from maxd.store.goals import ScheduleStore

if TYPE_CHECKING:
    from maxd.notify.notifier import PushNotifier

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class StartFailure:
    """Why a run could not start; ``desktop`` marks the desktop-readiness cause."""

    message: str
    desktop: bool


type FinalizeRun = Callable[
    [Path, Run, Error | Done, str, str | None, int | None, str | None], bool
]


def finish_existing_run(
    path: Path,
    run: Run,
    event: Error | Done,
    reply: str,
    items_json: str | None = None,
    items_schema: int | None = None,
    tool_digest: str | None = None,
) -> bool:
    """Finish the scheduled/private path in one guarded transaction.

    The reply, its typed items, the terminal event and the status commit
    together (the reply linked to the run), mirroring the chat path, so a
    crash between them cannot leave a second terminal event for recovery to
    add.
    """
    return RunStore(path).finish_existing_run(
        run, event, reply, items_json, items_schema, tool_digest
    )


def record_schedule_outcome(
    database_path: Path,
    record: Run,
    event: Done | Error,
    desktop_failure: bool,
    final_write_failed: bool = False,
) -> int | None:
    """Feed a scheduled run's outcome to its failure streak.

    Returns the streak after a counted failure, else None. Counting
    happens whether or not pushes are configured: the streak, and
    switching off at its limit, are the schedule's own rule, not a
    side effect of having an APNs key. A store failure is logged
    and never touches the run's own outcome.

    A final write that failed counts by its cause, not its event
    code: the event says ``transient`` (uncounted, the network's
    state), but a result Max itself could not save is Max's own
    failure, so ``final_write_failed`` overrides the code rule.
    """
    if record.schedule_id is None:
        return None
    try:
        schedules = ScheduleStore(database_path)
        if isinstance(event, Done):
            schedules.record_success(record.schedule_id)
            return None
        if desktop_failure or (
            not final_write_failed and not counts_toward_schedule_failure(event.code)
        ):
            return None
        return schedules.record_failure(record.schedule_id)
    except Exception as error:
        logger.warning(
            "schedule_failure_record_failed",
            extra={"schedule_id": record.schedule_id, "error": type(error).__name__},
            exc_info=True,
        )
        return None


async def _start_context(
    settings: Settings,
    record: Run,
    failure: StartFailure | None,
    schedule_goal: str | None,
    instant: bool = False,
) -> tuple[RunContext, StartFailure | None]:
    """The run's context, its taint read from the conversation (task 319).
    An unreadable flag fails closed as a start failure, so the run still
    finalizes and a scheduled run still feeds its failure streak and
    pushes; the latch is set, though no provider runs on it."""
    conversation_id = record.require_conversation_id()
    try:
        store = ConversationTaintStore(settings.database_path)
        tainted = await asyncio.to_thread(store.is_tainted, conversation_id)
    except (sqlite3.Error, OSError, ConversationMissingError) as error:
        logger.error(
            "run_taint_unreadable",
            extra={"run_id": record.id, "error": type(error).__name__},
        )
        tainted = True
        failure = StartFailure("maxd could not start this run", False)
    run = RunContext(
        record.id,
        record.approval_mode,
        record.schedule_id,
        conversation_id,
        ConversationTaint(tainted),
        start_policy=record.start_policy,
        schedule_goal=schedule_goal,
        instant=instant,
    )
    return run, failure


#: The whole Go run, tool rounds included, ends within this many seconds.
GO_TOTAL_SECONDS = 15 * 60


async def _pause_go_deadline(control: OwnerControl, run_id: str, deadline: asyncio.Timeout) -> None:
    """Keep the Go deadline from firing while the owner holds the run.

    The watchdog pauses during a hold and its ceiling ends a forgotten
    one (task 597); the Go run's own 15-minute limit must pause the same
    way, or a held Go run dies as ``timed_out`` mid-wait. On take-over
    the deadline moves past the hold ceiling (the watchdog ends the run
    first); on hand-back it resumes with the time it had left.
    """
    loop = asyncio.get_running_loop()
    remaining: float | None = None
    while True:
        generation = control.generation
        state = control.get(run_id)
        if control.closed or state.ended:
            return
        if state.owners:
            if remaining is None:
                when = deadline.when()
                remaining = max(0.0, when - loop.time()) if when is not None else 0.0
                held_since = state.held_since if state.held_since is not None else loop.time()
                deadline.reschedule(held_since + 3600 + 60)
        elif remaining is not None:
            deadline.reschedule(loop.time() + remaining)
            remaining = None
        await control.wait_change(generation, loop.time() + 3600, run_id)


async def _stream_with_lease(
    settings: Settings,
    provider: Provider,
    broker: ApprovalBroker,
    run: RunContext,
    plan: RunPlan,
    prompt: ProviderPrompt,
    scheduled: ScheduledActions | None,
) -> tuple[RunOutcome, ScheduleAttempt | None]:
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
    pauser: asyncio.Task[None] | None = None
    try:
        async with deadline:
            if go and isinstance(plan.access, GoTools):
                pauser = asyncio.create_task(
                    _pause_go_deadline(plan.access.control, run.run_id, deadline)
                )
            with tool_lease(plan.access, run) as connection:
                if scheduled is not None and plan.due is not None:
                    attempt = await scheduled.before(run, plan.due)
                    if attempt is not None:
                        await persist_event(
                            RunStore(settings.database_path),
                            run.run_id,
                            ToolCall(f"scheduled-replay-{run.run_id}", "browser_action_run"),
                        )
                outcome = await stream_run(
                    settings,
                    provider,
                    run,
                    plan,
                    connection,
                    prompt,
                    attempt,
                    approval_waiting=lambda: broker.waiting(run.run_id),
                    silence_limit=SILENCE_LIMIT_SECONDS,
                )
                return outcome, attempt
    except TimeoutError:
        if not deadline.expired():
            raise
        outcome = RunOutcome(Error("timed_out", "OpenCode Go reached Max's 15-minute run limit."))
        return outcome, attempt
    finally:
        if pauser is not None:
            pauser.cancel()


async def _run_outcome(
    settings: Settings,
    provider: Provider | None,
    broker: ApprovalBroker,
    secret_broker: SecretBroker | None,
    record: Run,
    run: RunContext,
    plan: RunPlan,
    failure: StartFailure | None,
) -> tuple[RunOutcome, ScheduleAttempt | None]:
    """The run's outcome from its provider, or why it never started (task 482).

    The broker state ends in the ``finally``, so the terminal commit
    never publishes while a tool token is still authorized.
    """
    scheduled = plan.access.scheduled_actions if isinstance(plan.access, RunToolAccess) else None
    if provider is None or failure is not None:
        reason = failure.message if failure is not None else "no provider is configured"
        return RunOutcome(Error("unavailable", reason), ""), None
    if not valid_go_plan(settings, provider, record, plan):
        return RunOutcome(Error("unavailable", "This run cannot use OpenCode Go.")), None
    try:
        if plan.instant is not None:
            # No model turn (task 691): the instant provider makes the
            # same tool call the CLI would. An element command (task
            # 697) may miss before any instant step and fall back to
            # the model, so only it gets the built prompt and provider;
            # every other kind builds no prompt, so SOUL.md and
            # MEMORY.md standing rules never reach it.
            element = plan.instant.kind in ("click", "fill", "scroll_down", "scroll_up")
            prompt = plan.prompt() if element else ProviderPrompt([], "")
            instant = InstantProvider(
                plan.instant, system_locale(), run.instant_front, provider if element else None
            )
            return await _stream_with_lease(settings, instant, broker, run, plan, prompt, scheduled)
        prompt = plan.prompt()
        return await _stream_with_lease(settings, provider, broker, run, plan, prompt, scheduled)
    except TextJobInvalid as error:
        logger.warning("text_job_invalid_output", extra={"run_id": run.run_id})
        return RunOutcome(Error("malformed", str(error)), ""), None
    except LocalTimeUnavailable as error:
        # Its message says how to fix the zone; it holds no prompt data.
        logger.warning("run_local_time_unavailable", extra={"run_id": run.run_id})
        return RunOutcome(Error("unavailable", str(error)), ""), None
    except Exception as error:
        # Provider failures may include prompt data or credentials in their text.
        kind = type(error).__name__
        safe = RuntimeError(f"Provider failure: {kind}")
        logger.error(
            "run_failed",
            extra={"run_id": run.run_id, "error": kind},
            exc_info=(RuntimeError, safe, error.__traceback__),
        )
        return RunOutcome(Error("transient", "provider failed"), ""), None
    finally:
        # Fence both brokers before yielding; their cards outlive the tool lease.
        secret_fence = (
            nullcontext() if secret_broker is None else secret_broker.ending_run(run.run_id)
        )
        end_secrets = None if secret_broker is None else partial(secret_broker.end_run, run.run_id)
        with secret_fence:
            await broker.end_run(
                run.run_id, drain=run.activity.step_writes.close, after_expiry=end_secrets
            )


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
    stop_sink: Callable[[str], None] | None = None,
) -> None:
    if plan.access is not None and record.start_policy is None:
        logger.error("run_start_policy_unavailable", extra={"run_id": record.id})
        failure = failure or StartFailure("Max could not verify the starting permissions.", False)
    run, failure = await _start_context(
        settings,
        record,
        failure,
        plan.due.schedule.prompt if plan.due is not None else None,
        instant=plan.instant is not None,
    )
    run.activity.step_sink = run.activity.refusal_sink = step_sink(
        settings.database_path, record.id
    )
    # Before any tool can run, so the first stop ends the run at once (task 370).
    run.activity.stop_sink = stop_sink
    scheduled = plan.access.scheduled_actions if isinstance(plan.access, RunToolAccess) else None
    try:
        outcome, attempt = await _run_outcome(
            settings, provider, broker, secret_broker, record, run, plan, failure
        )
    finally:
        # The tool lease has closed. Stop waits for this run task too.
        await run.activity.step_writes.close()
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
    outcome: RunOutcome,
    plan: RunPlan,
    finalize: FinalizeRun,
    notify: "PushNotifier | None",
    owner_visible: bool,
    desktop_failure: bool,
) -> tuple[RunOutcome, bool, int | None]:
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
            settings,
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


async def _feed_picture(settings: Settings, run_id: str, reply: str) -> None:
    """Store the feed item's picture from its cited links; never fail the run."""
    if not reply:
        return
    try:
        if not await asyncio.to_thread(is_feed_item_run, settings.database_path, run_id):
            return
        picture = await FeedPictures.on_this_mac(settings).for_reply(reply)
        if picture is not None:
            await asyncio.to_thread(set_feed_picture, settings.database_path, run_id, picture)
    except Exception:
        logger.warning("feed_picture_failed", extra={"run_id": run_id}, exc_info=True)


async def _commit_outcome(
    settings: Settings,
    record: Run,
    outcome: RunOutcome,
    finish_private_reply: Callable[[], str] | None,
    finalize: FinalizeRun,
    desktop_failure: bool,
) -> tuple[RunOutcome, bool, int | None]:
    """Commit a private reply, the outcome and its schedule bookkeeping as one step.

    Returns the outcome as committed: a private reply's own commit turns
    it into the reply that commit returned, or into ``malformed``.
    """
    database_path = settings.database_path
    if finish_private_reply is not None and isinstance(outcome.event, Done):
        outcome = await _finish_private_reply(record.id, outcome, finish_private_reply)
    if isinstance(outcome.event, Done) and outcome.reply:
        await _feed_picture(settings, record.id, outcome.reply)
    reply, items_json, items_schema = stored_reply(outcome.reply, outcome.items)
    finalized = await asyncio.to_thread(
        finalize,
        database_path,
        record,
        outcome.event,
        reply,
        items_json,
        items_schema,
        outcome.digest,
    )
    if not finalized:
        return outcome, False, None
    failures = await asyncio.to_thread(
        record_schedule_outcome, database_path, record, outcome.event, desktop_failure
    )
    return outcome, True, failures


async def _finish_private_reply(
    run_id: str, outcome: RunOutcome, finish: Callable[[], str]
) -> RunOutcome:
    """Commit a text job's validated reply (the ideas store fsyncs) off the loop.

    A commit that cannot write ends the run with that reason: the provider
    answered and maxd keeps running, so neither "provider failed" nor
    "interrupted" would be true.
    """
    try:
        reply = await asyncio.to_thread(finish)
    except TextJobInvalid as error:
        logger.warning("text_job_invalid_output", extra={"run_id": run_id})
        return RunOutcome(Error("malformed", str(error)), "")
    except (OSError, IdeaStoreError) as error:
        logger.error(
            "text_job_commit_failed",
            extra={"run_id": run_id, "error": type(error).__name__},
            exc_info=error,
        )
        return RunOutcome(Error("transient", NOT_SAVED_MESSAGE), "")
    return RunOutcome(outcome.event, reply, outcome.items)


async def _notify_ended(
    notify: "PushNotifier | None",
    record: Run,
    outcome: RunOutcome,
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
