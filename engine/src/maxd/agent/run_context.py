"""Authorization data fixed when a run starts."""

from dataclasses import dataclass, field
from threading import Lock

from maxd.rich_items import MessageItem
from maxd.schedules.models import ApprovalMode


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
    """

    presented: list[MessageItem] = field(default_factory=list)
    _in_flight: int = 0
    _turn_ended: bool = False
    _lock: Lock = field(default_factory=Lock)

    def begin(self) -> bool:
        """Count one tool call and report whether another was already running."""
        with self._lock:
            self._in_flight += 1
            return self._in_flight > 1

    def end(self) -> None:
        with self._lock:
            self._in_flight = max(0, self._in_flight - 1)

    def add(self, item: MessageItem) -> None:
        with self._lock:
            self.presented.append(item)

    def items(self) -> tuple[MessageItem, ...]:
        with self._lock:
            return tuple(self.presented)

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
