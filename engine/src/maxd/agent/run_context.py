"""Authorization data fixed when a run starts."""

from collections.abc import Callable, Generator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from threading import Lock

from maxd.rich_items import MessageItem
from maxd.schedules.models import ApprovalMode
from maxd.tool_steps import ToolStepEvent
from maxd.vault.redaction import redact_text


@dataclass
class RunActivity:
    """What a run has done so far, shared by every tool call it makes.

    Two facts live here, and both need a lock: the cards a typed tool
    presented (written once, at the end of the run, with the reply) and how
    many tool calls are running at this moment. MCP calls for one run arrive
    on separate requests, so "another tool call is in flight" is a count, not
    a flag. Counting is what the drawn-too-early rule reads: a card presented
    in the same model step as another tool call is refused, because its
    results are not back yet.

    A third fact joins them: the secrets a run filled (task 310). The run
    keeps each filled value in memory for redaction — it does not "drop it"
    — so every model-bound string for the rest of the run has the value
    stripped out of it. The values never leave this object except into the
    page they were filled in.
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
    _in_flight: int = 0
    _turn_ended: bool = False
    _lock: Lock = field(default_factory=Lock)
    #: repr=False: printing a RunContext or its activity (a pytest
    #: assertion, a %r log line, a traceback with locals) must never
    #: show a filled password (task 310, third review).
    _secrets: list[str] = field(default_factory=list, repr=False)

    def begin(self) -> bool:
        """Count one tool call and report whether another was already running."""
        with self._lock:
            self._in_flight += 1
            return self._in_flight > 1

    def end(self) -> None:
        with self._lock:
            self._in_flight = max(0, self._in_flight - 1)

    def record_step(self, step: ToolStepEvent) -> None:
        """Persist one tool step, when the executor wired a sink."""
        if self.step_sink is not None:
            self.step_sink(step)

    def add(self, item: MessageItem) -> None:
        with self._lock:
            self.presented.append(item)

    def items(self) -> tuple[MessageItem, ...]:
        with self._lock:
            return tuple(self.presented)

    def add_secret(self, value: str) -> None:
        """Remember a filled value so later model-bound strings redact it."""
        with self._lock:
            self._secrets.append(value)

    def has_secrets(self) -> bool:
        """Whether this run registered a filled secret: its screenshots mask secret fields."""
        with self._lock:
            return bool(self._secrets)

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
    #: The run's ledger (cards presented, calls in flight). It is state, not
    #: identity, so two contexts for the same run compare equal.
    activity: RunActivity = field(default_factory=RunActivity, compare=False)

    #: Trusted runtime metadata, not part of the tool token identity.
    schedule_goal: str | None = field(default=None, repr=False, compare=False)
