"""Which agent a claude stream line belongs to, and what each sub-agent used (task 547).

The CLI's ``Agent`` tool (``Task`` in older releases) starts a sub-agent inside the same
process. Every line a sub-agent writes carries ``parent_tool_use_id``: the id of the
``Agent`` call that started it. The tracker numbers agents by start order (0 is the main
agent, then 1, 2, ...), nests them (``depth`` is the starter's depth plus one), and sums the
tokens each sub-agent's own messages used.

Usage, as CLI 2.1.347 writes it: every sub-agent ``assistant`` line carries its message's
usage, repeated on each line of a multi-block message, so a message counts once by id. The
sub-agent's last message, the report it hands back, is not written as a line of its own in
a foreground run: its usage arrives as ``tool_use_result.usage`` on the starter's
``tool_result`` for the ``Agent`` call. That usage is added only when the last message the
stream showed for the sub-agent asked for a tool, which is when the report has not been
seen yet.
"""

import re
from dataclasses import dataclass, field

from maxd.agent.prompt_claude import SUB_AGENT_TYPE
from maxd.providers.base import Usage
from maxd.providers.claude_cli.lines import JsonObject, content_blocks, json_object, usage_tokens

#: The CLI's sub-agent tool: ``Agent`` since its rename, ``Task`` before it.
SUBAGENT_TOOLS = frozenset({"Agent", "Task"})
#: The name a sub-agent start carries in Max's run events and tool steps.
SUBAGENT_TOOL_NAME = "subagent"


@dataclass(frozen=True, slots=True)
class AgentRef:
    """One agent in a run: its index by start order and how deeply it is nested."""

    index: int
    depth: int


MAIN_AGENT = AgentRef(0, 0)
#: The most sub-agents one run numbers; later starts fold into the last one, so a stream
#: naming endless parent ids cannot grow the tracker's agents without bound.
MAX_AGENTS = 64
#: The key of a parent id that is not a non-empty string: still a sub-agent, never main.
_UNKNOWN_PARENT = "\0unknown-parent"


@dataclass(slots=True)
class _Spend:
    """One sub-agent's messages' usage by message id, and whether its last asked a tool."""

    messages: dict[str, tuple[int, int]] = field(default_factory=dict[str, tuple[int, int]])
    last_asked_tool: bool = True


def agent_type(value: object) -> str | None:
    """A stream's ``subagent_type``, normalised for Max's comparison, or ``None``.

    The CLI matches case-insensitively, so ``Max-Worker`` runs as ``max-worker``; the
    lower-case form is what Max records and checks. It also runs ``max-worker`` for
    ``Max_Worker``, ``MaxWorker``, ``maxworker`` and ``max worker`` (review 529 r3, N3), so
    a spelling that differs from ``max-worker`` only in case, spaces, ``_`` or ``-`` is
    recorded as ``max-worker``; the worker's own line still names the type the CLI ran, and
    a conflict blanks it. Any other spelling stays itself and therefore fails closed (found
    in review 529 r2).
    """
    if not isinstance(value, str) or not value.strip():
        return None
    kind = value.strip().lower()
    return SUB_AGENT_TYPE if _squashed(kind) == _squashed(SUB_AGENT_TYPE) else kind


def _squashed(kind: str) -> str:
    return re.sub(r"[\s_-]+", "", kind)


@dataclass(slots=True)
class AgentTracker:
    """The agents one run started, keyed by the id of the call that started each."""

    _by_call: dict[str, AgentRef] = field(default_factory=dict[str, AgentRef])
    _spend: dict[int, _Spend] = field(default_factory=dict[int, _Spend])
    _finished: dict[int, tuple[int, int]] = field(default_factory=dict[int, tuple[int, int]])
    #: The ``subagent_type`` each agent ran as, from its start or its first line. A
    #: missing one stays missing, so Max refuses its calls instead of guessing.
    _types: dict[int, str] = field(default_factory=dict[int, str])
    #: Numbers the messages that carry no id, so each counts once and never shares a key.
    _unnamed: int = 0

    def start(self, call_id: str, starter: AgentRef, kind: str | None = None) -> AgentRef:
        """Number the sub-agent the ``Agent`` call ``call_id`` starts; a repeat keeps its ref.

        ``kind`` is the type the stream names for it, when it does. Past ``MAX_AGENTS`` a
        new call is the last agent again (found in review 529 r1).
        """
        known = self._by_call.get(call_id)
        if known is not None:
            self._note_type(known.index, kind)
            return known
        if len(self._spend) >= MAX_AGENTS:
            agent = next(ref for ref in self._by_call.values() if ref.index == MAX_AGENTS)
        else:
            agent = AgentRef(len(self._spend) + 1, starter.depth + 1)
            self._spend[agent.index] = _Spend()
        self._by_call[call_id] = agent
        self._note_type(agent.index, kind)
        return agent

    def _note_type(self, index: int, kind: str | None) -> None:
        """Remember the type the stream named for an agent, first one wins.

        A conflicting later type (the ``MAX_AGENTS`` fold aliasing a new agent onto
        an old index) blanks it: Max then refuses that index's calls instead of
        trusting the earlier type (found in review 529 r2).
        """
        if kind is None:
            return
        known = self._types.get(index)
        self._types[index] = kind if known is None or known == kind else ""

    def type_of(self, index: int) -> str | None:
        """The type agent ``index`` ran as, once the stream named it."""
        return self._types.get(index)

    def source(self, line: JsonObject) -> AgentRef:
        """The agent that wrote ``line``: the main one unless a parent call is named.

        A parent the tracker never saw start (a line out of order) still counts as a
        sub-agent of the main one, never as the main agent: its text must stay out of the
        reply either way. So does a parent that is not a non-empty string (found in review
        529 r1): only a missing or null one is the main agent. A line's
        ``subagent_type`` is that agent's type (found in review 529 r2).
        """
        parent = line.get("parent_tool_use_id")
        if parent is None:
            return MAIN_AGENT
        key = parent if isinstance(parent, str) and parent else _UNKNOWN_PARENT
        return self.start(key, MAIN_AGENT, agent_type(line.get("subagent_type")))

    def note_message(self, agent: AgentRef, line: JsonObject) -> None:
        """Count one sub-agent ``assistant`` line's message usage, once per message id."""
        spend = self._spend.get(agent.index)
        message = json_object(line.get("message"))
        if spend is None or message is None:
            return
        message_id = message.get("id")
        usage = json_object(message.get("usage"))
        if isinstance(message_id, str) and message_id:
            key = message_id
        else:
            self._unnamed += 1
            key = f"\0line-{self._unnamed}"
        if usage is not None:
            spend.messages[key] = usage_tokens(usage)
        spend.last_asked_tool = any(
            block.get("type") == "tool_use" for block in content_blocks(line)
        )

    def finish(self, line: JsonObject) -> list[Usage]:
        """A ``Usage`` per sub-agent whose ``Agent`` call this ``user`` line answers."""
        events: list[Usage] = []
        results = [block for block in content_blocks(line) if block.get("type") == "tool_result"]
        hand_back = json_object(line.get("tool_use_result"))
        for block in results:
            call_id = block.get("tool_use_id")
            agent = self._by_call.get(call_id) if isinstance(call_id, str) else None
            if agent is None or agent.index in self._finished:
                continue
            single = hand_back is not None and len(results) == 1
            report = json_object(hand_back.get("usage")) if single and hand_back else None
            used = self._spent(agent, report)
            self._finished[agent.index] = used
            events.append(Usage(used[0], used[1], agent=agent.index, depth=agent.depth))
        return events

    def _spent(self, agent: AgentRef, report: JsonObject | None) -> tuple[int, int]:
        spend = self._spend.get(agent.index) or _Spend()
        tokens = list(spend.messages.values())
        if report is not None and spend.last_asked_tool:
            tokens.append(usage_tokens(report))
        return sum(pair[0] for pair in tokens), sum(pair[1] for pair in tokens)

    def total(self) -> tuple[int, int]:
        """Every sub-agent's tokens: the reported ones, then any cut off before reporting."""
        input_tokens = output_tokens = 0
        for index in self._spend:
            used = self._finished.get(index) or self._spent(AgentRef(index, 0), None)
            input_tokens += used[0]
            output_tokens += used[1]
        return input_tokens, output_tokens

    def with_subagents(self, usage: Usage, reported: Usage | None = None) -> Usage:
        """The run's usage from the result line, with every sub-agent's tokens added.

        A run that started a sub-agent takes ``reported``, the result line's
        ``modelUsage`` sum, when it has one: a sub-agent's ``assistant`` lines carry
        partial output counts, so the sum of the per-agent estimates undercounts (found in
        review 529 r1). A run without sub-agents keeps the result line's own usage.
        """
        if not self._spend:
            return usage
        if reported is not None:
            return reported
        # The fallback counts every agent, but only the parent supplied a split
        # and turns, so neither describes these totals.
        extra_in, extra_out = self.total()
        return Usage(
            (usage.input_tokens or 0) + extra_in,
            (usage.output_tokens or 0) + extra_out,
        )
