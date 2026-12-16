"""Authorization data fixed when a run starts."""

import asyncio
from collections.abc import Callable, Generator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from threading import Lock
from urllib.parse import urlsplit

from maxd.agent.progress import (
    HistoryEntry,
    ObservedCall,
    ObservedResult,
    Verdict,
    history_entry,
    observe,
)
from maxd.agent.step_writes import StepWrites
from maxd.net.addresses import browser_host
from maxd.rich_items import MessageItem
from maxd.schedules.models import ApprovalMode
from maxd.step_refused import RefusalKey, StepRefused
from maxd.tool_steps import ToolStepEvent, step_call_id
from maxd.vault.redaction import redact_text

#: How many finished calls the progress watchdog remembers. Every pattern
#: it judges is a suffix far shorter than this; the cap only bounds memory.
_HISTORY_LIMIT = 64


@dataclass
class RunActivity:
    """What a run has done so far, shared by every tool call it makes.

    The facts here need a lock: the cards a typed tool presented (written
    once, at the end of the run, with the reply), how many tool calls are
    running at this moment, and the finished calls the progress watchdog
    judges. MCP calls for one run arrive on separate requests, so "another
    tool call is in flight" is a count, not a flag. Counting is what the
    drawn-too-early rule reads: a card presented in the same model step as
    another tool call is refused, because its results are not back yet.

    The secrets a run filled live here too (task 310). The run keeps each
    filled value in memory for redaction — it does not "drop it" — so every
    model-bound string for the rest of the run has the value stripped out
    of it. The values never leave this object except into the page they
    were filled in. The hosts those fills landed on join them
    (task 359): a screenshot on a filled host is refused for the rest of
    the run, because the page may show the filled value.
    """

    presented: list[MessageItem] = field(default_factory=list)
    #: Where a finished tool call's step is persisted, set by the run's
    #: executor, which owns the store. The MCP call and the approval gate
    #: reach the run through its token, so this shared ledger is the one
    #: channel both can record through; a run with no sink (a fixture)
    #: records nothing.
    step_sink: Callable[[ToolStepEvent], None] | None = field(
        default=None, compare=False, repr=False
    )
    #: Where a ``step_refused`` event is persisted for a refusal dispatch makes
    #: before any tool handler runs (a sub-agent's call, task 547); the registry
    #: wrapper records the handlers' own refusals (task 387).
    refusal_sink: Callable[[StepRefused], None] | None = field(
        default=None, compare=False, repr=False
    )
    #: Where the first stop verdict is reported, so the run ends at once
    #: (task 370); set by the executor, and the sink never raises.
    stop_sink: Callable[[str], None] | None = field(default=None, compare=False, repr=False)
    _refusal_keys: set[RefusalKey] = field(default_factory=set[RefusalKey], repr=False)
    #: Whether the run may start the provider's sub-agents (task 547), set when its tool
    #: lease is minted. Such a run refuses a call without a provider id, since only that
    #: id tells a worker's call from the main agent's (found in review 529 r4, M1).
    sub_agents: bool = False
    #: The agent (index, depth, subagent_type) that made each provider call,
    #: by the provider's call id (task 547). The run's stream fills it as
    #: tool calls arrive; a step a call records reads its agent from here,
    #: and a sub-agent's type decides what Max lets it call (review 529 r2).
    _call_agents: dict[str, tuple[int, int, str | None]] = field(
        default_factory=dict[str, tuple[int, int, str | None]]
    )
    _call_timings: dict[str, tuple[int | None, int | None]] = field(
        default_factory=dict[str, tuple[int | None, int | None]]
    )
    #: Calls waiting for the stream to name their agent, each woken on its
    #: own loop when a call is named or the stream ends (review 529 r3).
    _call_waiters: list[tuple[asyncio.AbstractEventLoop, asyncio.Event]] = field(
        default_factory=list[tuple[asyncio.AbstractEventLoop, asyncio.Event]]
    )
    #: Set when the run's stream has ended: it names no further call.
    _stream_closed: bool = False
    _in_flight: int = 0
    _history: list[HistoryEntry] = field(default_factory=list)
    _stop_reason: str | None = None
    _turn_ended: bool = False
    _lock: Lock = field(default_factory=Lock)
    #: repr=False: printing a RunContext or its activity (a pytest
    #: assertion, a %r log line, a traceback with locals) must never
    #: show a filled password (task 310, third review).
    _secrets: list[str] = field(default_factory=list, repr=False)
    #: Hosts a fill landed on this run, normalized (lowercase, no
    #: trailing dot), for the screenshot refusal (task 359).
    _filled_hosts: set[str] = field(default_factory=set, repr=False)
    #: Card approvals this run (task 311): (merchant host, entry ref,
    #: amount as shown) the owner approved; one covers number, expiry
    #: and CVC on that host and expires with the run. A deny or timeout
    #: sets ``_card_denied``: no further card fill this run.
    _card_approvals: set[tuple[str, str, str | None, str | None]] = field(
        default_factory=set, repr=False
    )
    _card_denied: bool = False
    #: Hosts a card fill landed on this run (task 311): a desktop read
    #: of a browser app is refused while one stands, because the
    #: window may show the filled card and its screenshot is unmasked.
    _card_filled_hosts: set[str] = field(default_factory=set, repr=False)

    step_writes: StepWrites = field(
        default_factory=StepWrites, init=False, compare=False, repr=False
    )

    def begin(self) -> bool:
        """Count one tool call and report whether another was already running."""
        with self._lock:
            self._in_flight += 1
            return self._in_flight > 1

    def end(self) -> None:
        with self._lock:
            self._in_flight = max(0, self._in_flight - 1)

    def tool_working(self) -> bool:
        """Whether any tool call is running right now (the silence watch)."""
        with self._lock:
            return self._in_flight > 0

    def record_step(self, step: ToolStepEvent) -> None:
        """Persist one tool step, when the executor wired a sink.

        A step made inside a call whose provider id names a sub-agent's
        call is stamped with that agent (task 547); every other step keeps
        the main agent.
        """
        if self.step_sink is None:
            return
        call_id = step_call_id()
        agent = self.agent_of(call_id) if call_id is not None else None
        if agent is not None and agent != (step.agent, step.depth):
            step = replace(step, agent=agent[0], depth=agent[1])
        self.step_sink(step)

    def claim_refusal_key(self, key: RefusalKey) -> bool:
        """Whether ``key`` is the run's first refusal of its kind (task 387). Dispatch and
        the registry wrapper share this one set, so a key records once per run whichever
        of them refused (found in review 529 r4, L2)."""
        with self._lock:
            if key in self._refusal_keys:
                return False
            self._refusal_keys.add(key)
            return True

    def release_refusal_key(self, key: RefusalKey) -> None:
        """Forget a key whose write failed, so a later refusal of it records again."""
        with self._lock:
            self._refusal_keys.discard(key)

    def record_refusal(self, event: StepRefused) -> None:
        """Persist one dispatch refusal through the run's sink, once per distinct refusal
        in the run. A sink that raises releases the key for a later retry; the daemon's
        sink logs its own write failures instead of raising, so it keeps the key."""
        if self.refusal_sink is None or not self.claim_refusal_key(event.refusal.key):
            return
        try:
            self.refusal_sink(event)
        except Exception:
            self.release_refusal_key(event.refusal.key)
            raise

    def note_call_agent(
        self, call_id: str, agent: int, depth: int, agent_type: str | None = None
    ) -> None:
        """Remember which agent made the provider call ``call_id``.

        ``agent_type`` is the ``subagent_type`` the stream gave that agent
        (review 529 r2); absent means the stream never named it, which
        Max treats as untrusted rather than as the main agent.
        """
        with self._lock:
            self._call_agents[call_id] = (agent, depth, agent_type)
        self._wake_call_waiters()

    def note_call_timing(self, call_id: str, model_gap_ms: int | None, ttft_ms: int | None) -> None:
        """Remember the stream's clocks for one provider call (task 690)."""
        if model_gap_ms is None and ttft_ms is None:
            return
        with self._lock:
            self._call_timings[call_id] = (model_gap_ms, ttft_ms)

    def call_timing(self, call_id: str | None) -> tuple[int | None, int | None]:
        """The (model gap, first token) clocks noted for ``call_id``, if any."""
        if call_id is None:
            return None, None
        with self._lock:
            return self._call_timings.get(call_id, (None, None))

    def close_stream(self) -> None:
        """Mark the run's stream ended: a call it has not named by now never will be."""
        with self._lock:
            self._stream_closed = True
        self._wake_call_waiters()

    def _wake_call_waiters(self) -> None:
        with self._lock:
            waiters, self._call_waiters = self._call_waiters, []
        for loop, event in waiters:
            # Thread-safe: the stream and the MCP call may not share a thread.
            loop.call_soon_threadsafe(event.set)

    def agent_of(self, call_id: str) -> tuple[int, int] | None:
        """The (index, depth) of the agent that made ``call_id``, once the stream named it."""
        with self._lock:
            record = self._call_agents.get(call_id)
        return None if record is None else (record[0], record[1])

    def agent_record(self, call_id: str) -> tuple[int, int, str | None] | None:
        """The (index, depth, subagent_type) of the agent that made ``call_id``."""
        with self._lock:
            return self._call_agents.get(call_id)

    def made_by_main_agent(self, call_id: str | None) -> bool:
        """Whether ``call_id`` is the main agent's call (review 529 r3, N2).

        A call with no provider id is the main agent's only in a run that
        starts no sub-agents (review 529 r4, M1); a call with one is the main
        agent's only once the stream named it agent 0. An id the stream never
        named is not.
        """
        if call_id is None:
            return not self.sub_agents
        record = self.agent_record(call_id)
        return record is not None and record[0] == 0

    async def wait_for_call(self, call_id: str, limit_seconds: float) -> None:
        """Wait until the stream names the agent of ``call_id`` or ends, at most ``limit_seconds``.

        The CLI writes a call's line before it calls the tool, so an unnamed id
        means the stream reader is behind: it persists every earlier event first,
        and a busy database can hold it for seconds (review 529 r3). Waking on each
        named call, not a short timer, lets a lagged main-agent call run, while a
        call the stream never names stays unnamed and Max refuses it.
        """
        try:
            async with asyncio.timeout(limit_seconds):
                while True:
                    event = asyncio.Event()
                    with self._lock:
                        if call_id in self._call_agents or self._stream_closed:
                            return
                        self._call_waiters.append((asyncio.get_running_loop(), event))
                    await event.wait()
        except TimeoutError:
            return

    def add(self, item: MessageItem) -> None:
        with self._lock:
            self.presented.append(item)

    def items(self) -> tuple[MessageItem, ...]:
        with self._lock:
            return tuple(self.presented)

    def observe(self, call: ObservedCall, result: ObservedResult) -> tuple[Verdict, bool]:
        """Judge one finished call and record it, atomically.

        Parallel calls finish in completion order; judging and recording
        under one lock keeps the history the order the verdicts saw. A stop
        verdict sticks: ``stop_reason`` then refuses every later tool call,
        and the first one reports to ``stop_sink`` so the run ends at once
        (task 370). Returns whether it was that first stop, decided under
        the lock so parallel calls cannot both claim it; the sink runs after.
        """
        with self._lock:
            verdict = observe(tuple(self._history), call, result)
            self._history.append(history_entry(call, result))
            del self._history[:-_HISTORY_LIMIT]
            first_stop = verdict.kind == "stop" and self._stop_reason is None
            if first_stop:
                self._stop_reason = verdict.text
            sink = self.stop_sink if first_stop else None
        if sink is not None:
            sink(verdict.text)
        return verdict, first_stop

    def stop_reason(self) -> str | None:
        """Why the progress watchdog stopped this run, once it has."""
        with self._lock:
            return self._stop_reason

    def add_secret(self, value: str) -> None:
        """Remember a filled value so later model-bound strings redact it."""
        with self._lock:
            self._secrets.append(value)

    def has_secrets(self) -> bool:
        """Whether this run registered a filled secret: its screenshots mask secret fields."""
        with self._lock:
            return bool(self._secrets)

    def add_filled_host(self, host: str) -> None:
        """Remember a host a fill landed on: no screenshot there this run."""
        with self._lock:
            self._filled_hosts.add(_normalized_host(host))

    def filled_on_host(self, host: str) -> bool:
        """Whether this run filled a secret on ``host`` (task 359)."""
        with self._lock:
            return _normalized_host(host) in self._filled_hosts

    def add_card_filled_host(self, host: str) -> None:
        """Remember a host a card fill landed on (task 311).

        Also a filled host, so the screenshot refusal covers it.
        """
        with self._lock:
            self._card_filled_hosts.add(_normalized_host(host))
            self._filled_hosts.add(_normalized_host(host))

    def has_card_fill(self) -> bool:
        """Whether this run filled a card (task 311)."""
        with self._lock:
            return bool(self._card_filled_hosts)

    def card_approved(
        self, host: str, ref: str, frame_host: str | None, amount: str | None
    ) -> bool:
        """Whether this run's owner already approved this card on ``host``,
        in the frame on ``frame_host`` (``None``: the merchant page
        itself), for ``amount`` as shown (task 311). A changed frame or
        amount re-asks: the card shows the frame it goes into."""
        with self._lock:
            return (
                not self._card_denied
                and (
                    _normalized_host(host),
                    ref,
                    _normalized_frame_host(frame_host),
                    amount,
                )
                in self._card_approvals
            )

    def approve_card(self, host: str, ref: str, frame_host: str | None, amount: str | None) -> None:
        """Record the owner's card approval for this run (task 311)."""
        with self._lock:
            self._card_approvals.add(
                (_normalized_host(host), ref, _normalized_frame_host(frame_host), amount)
            )

    def deny_card_fills(self) -> None:
        """Block further card fills this run after a deny/timeout (311)."""
        with self._lock:
            self._card_denied = True
            self._card_approvals.clear()

    def card_pay_reask(self, host: str, amount: str | None) -> bool:
        """Whether a Pay press must ask again after a card fill (311):
        the host is not one a card was filled on, the amount the press
        names is not one the owner approved on that host, or either
        amount is unknown (a Pay button that names none, an approval
        that recorded none) so no comparison can vouch for the total."""
        with self._lock:
            if not self._card_filled_hosts:
                return False
            normalized = _normalized_host(host)
            if normalized not in self._card_filled_hosts:
                return True
            approved = {a for h, _ref, _frame, a in self._card_approvals if h == normalized}
            if amount is None or not approved or None in approved:
                return True
            return amount not in approved

    def card_fills_denied(self) -> bool:
        """Whether a card deny/timeout already ended card fills (311)."""
        with self._lock:
            return self._card_denied

    def screenshot_refusal(self, url: str) -> str | None:
        """Why a screenshot of the page at ``url`` is refused, or ``None`` (task 359).

        Decided by t3: masking cannot prove the page does not show the
        filled value somewhere the mask does not cover, so no
        screenshot on a filled host for the rest of the run. Other
        hosts are unaffected; the owner can take control and look. The
        host is the URL's own hostname, the form the fill recorded
        (review-516-r2); when it cannot be read after a fill, the
        screenshot is refused.
        """
        host = _url_host(url)
        with self._lock:
            filled = bool(self._filled_hosts)
        if host is None and filled:
            return (
                "Max did not allow this screenshot: a saved password was filled "
                "in this run and Max could not tell this page's host, so the "
                "page may show the filled value. The owner can take control and "
                "look at the page directly."
            )
        if host is None or not self.filled_on_host(host):
            return None
        return (
            "Max did not allow this screenshot: a saved password was filled on "
            f"{host} in this run, and the page may show the filled value. "
            "The owner can take control and look at the page directly."
        )

    def redact(self, text: str) -> str:
        """``text`` with every filled value (and its forms) redacted."""
        with self._lock:
            secrets = tuple(self._secrets)
        return redact_text(text, secrets)

    def end_turn(self) -> None:
        """Mark the reply finished, so the run stops reading the provider stream.

        ``ask_owner`` sets it: a question followed by prose buries the choices.
        The engine stops here, never the model.
        """
        with self._lock:
            self._turn_ended = True

    def turn_ended(self) -> bool:
        with self._lock:
            return self._turn_ended


class ConversationTaint:
    """Whether untrusted text has entered the run's conversation.

    A latch: it starts from the stored flag when the run starts and only
    ever sets (``maxd.agent.taint``). The gate and the tools read it on
    every call; the store keeps the flag for later runs and restarts.
    """

    def __init__(self, tainted: bool) -> None:
        self._tainted = tainted
        # A run that starts tainted read the flag from the store, so the
        # stored flag is already known set and marking writes nothing.
        self._stored = tainted
        self._lock = Lock()
        # The latch as the tool call now running found it, per call: a
        # context variable, so parallel calls of one run each keep the
        # snapshot they started with.
        self._before_call: ContextVar[bool | None] = ContextVar("taint_before_call", default=None)

    def mark(self) -> None:
        with self._lock:
            self._tainted = True

    def is_set(self) -> bool:
        with self._lock:
            return self._tainted

    def is_stored(self) -> bool:
        """Whether the latch knows the store already carries the flag."""
        with self._lock:
            return self._stored

    def mark_stored(self) -> None:
        """Record that the store now carries the flag (which also sets it)."""
        with self._lock:
            self._tainted = True
            self._stored = True

    @contextmanager
    def call_snapshot(self) -> Generator[None]:
        """Hold the latch as this call found it, for the call's duration.

        An untrusted tool marks before its handler runs, so inside the
        handler the latch alone cannot tell taint that was already there
        from the mark this call just made. The gate reads the snapshot
        for ``web_fetch`` (task 358): an address chosen before any
        outside text entered is not a send, the next one is.
        """
        token = self._before_call.set(self.is_set())
        try:
            yield
        finally:
            self._before_call.reset(token)

    def tainted_before_call(self) -> bool | None:
        """The latch as the running call found it, or None outside one."""
        return self._before_call.get()


@dataclass(slots=True)
class FrontAppNote:
    """The front app an instant chord acted on, by its localized name (task 691).

    ``desktop_act`` writes it from the desktop layer's front-app metadata and
    the instant provider reads it for its reply; it is never screen content.
    """

    name: str | None = None


@dataclass(slots=True)
class MemoryView:
    """What MEMORY.md held when this run read it, per key (task 729).

    ``bases`` maps each key the run's prompt carried to the hash of its
    line then (None for a duplicated key); it stays None until a prompt
    with a memory snapshot is recorded, and a run with no recorded view
    keeps the older current-file bases. The run's own landed writes and
    a full-text handshake advance it, so only a change the run has not
    seen — the owner's mid-run edit — reads as stale.
    """

    bases: dict[str, str | None] | None = None

    def record(self, bases: tuple[tuple[str, str | None], ...]) -> None:
        self.bases = dict(bases)

    def advance(self, key: str, base: str | None) -> None:
        """One key's seen base after the run's own write; None forgets it."""
        if self.bases is None:
            return
        if base is None:
            _ = self.bases.pop(key, None)
        else:
            self.bases[key] = base


@dataclass(frozen=True, slots=True)
class RunContext:
    run_id: str
    approval_mode: ApprovalMode
    schedule_id: str | None
    #: The chat the run runs in, so schedule_create knows its calling
    #: chat and can home a one-off there (task 566).
    conversation_id: str
    #: The conversation's taint, shared by every tool call of the run. It is
    #: state, not identity, so two contexts for the same run compare equal.
    taint: ConversationTaint = field(compare=False)
    #: The run's ledger (cards presented, calls in flight, watchdog history).
    #: It is state, not identity, so two contexts for the same run compare
    #: equal.
    activity: RunActivity = field(default_factory=RunActivity, compare=False)

    #: Trusted runtime metadata, not part of the tool token identity.
    schedule_goal: str | None = field(default=None, repr=False, compare=False)
    #: An instant run (task 691): no model turn, so owner steering never
    #: joins it; a message sent during it starts its own run.
    instant: bool = field(default=False, repr=False, compare=False)
    #: What an instant chord reports back about the app it pressed keys in.
    instant_front: FrontAppNote = field(default_factory=FrontAppNote, repr=False, compare=False)
    #: The MEMORY.md snapshot this run's prompt carried (task 729). State,
    #: not identity, like the taint and the activity ledger.
    memory_view: MemoryView = field(default_factory=MemoryView, repr=False, compare=False)


def _normalized_host(host: str) -> str:
    """A host as fills and screenshots compare it: the browser's fold."""
    try:
        return browser_host(host)
    except (UnicodeError, ValueError):
        return host.strip().lower().rstrip(".")


def _normalized_frame_host(frame_host: str | None) -> str | None:
    """A card frame host as approvals compare it; ``None`` stays ``None``."""
    return None if frame_host is None else _normalized_host(frame_host)


def _url_host(url: str) -> str | None:
    """``url``'s hostname as the fill records it, or ``None`` when there is none."""
    try:
        host = urlsplit(url).hostname
    except ValueError:
        return None
    return _normalized_host(host or "") or None
