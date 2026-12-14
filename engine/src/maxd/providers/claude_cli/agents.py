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

from dataclasses import dataclass, field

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


@dataclass(slots=True)
class _Spend:
    """One sub-agent's messages' usage by message id, and whether its last asked a tool."""

    messages: dict[str, tuple[int, int]] = field(default_factory=dict[str, tuple[int, int]])
    last_asked_tool: bool = True


@dataclass(slots=True)
class AgentTracker:
    """The agents one run started, keyed by the id of the call that started each."""

    _by_call: dict[str, AgentRef] = field(default_factory=dict[str, AgentRef])
    _spend: dict[int, _Spend] = field(default_factory=dict[int, _Spend])
    _finished: dict[int, tuple[int, int]] = field(default_factory=dict[int, tuple[int, int]])

    def start(self, call_id: str, starter: AgentRef) -> AgentRef:
        """Number the sub-agent the ``Agent`` call ``call_id`` starts; a repeat keeps its ref."""
        known = self._by_call.get(call_id)
        if known is not None:
            return known
        agent = AgentRef(len(self._by_call) + 1, starter.depth + 1)
        self._by_call[call_id] = agent
        self._spend[agent.index] = _Spend()
        return agent

    def source(self, line: JsonObject) -> AgentRef:
        """The agent that wrote ``line``: the main one unless a parent call is named.

        A parent the tracker never saw start (a line out of order) still counts as a
        sub-agent of the main one, never as the main agent: its text must stay out of the
        reply either way.
        """
        parent = line.get("parent_tool_use_id")
        if not isinstance(parent, str) or not parent:
            return MAIN_AGENT
        return self.start(parent, MAIN_AGENT)

    def note_message(self, agent: AgentRef, line: JsonObject) -> None:
        """Count one sub-agent ``assistant`` line's message usage, once per message id."""
        spend = self._spend.get(agent.index)
        message = json_object(line.get("message"))
        if spend is None or message is None:
            return
        message_id = message.get("id")
        usage = json_object(message.get("usage"))
        key = message_id if isinstance(message_id, str) and message_id else f"line-{id(line)}"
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

    def with_subagents(self, usage: Usage) -> Usage:
        """The run's usage from the result line, with every sub-agent's tokens added."""
        extra_in, extra_out = self.total()
        return Usage(
            (usage.input_tokens or 0) + extra_in,
            (usage.output_tokens or 0) + extra_out,
        )
