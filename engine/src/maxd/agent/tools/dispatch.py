"""The shared tool-call lifecycle after run authorization."""

from time import perf_counter

from maxd.agent.run_context import RunContext
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult
from maxd.diagnostics.current import write_line
from maxd.diagnostics.lines import ToolStep

#: Tools that draw something for the owner. They must run alone in a model
#: step, so a card never shows results another running tool has not returned.
ITEM_TOOLS = frozenset({"present_items", "ask_owner", "request_secret"})


def _sink_step(
    run_id: str, registry: ToolRegistry, name: str, result: ToolResult, started: float
) -> None:
    """One ``tool_step`` line per call; a name the registry does not know is ``external``."""
    tool = name if name in {spec.name for spec in registry.specs} else "external"
    write_line(
        ToolStep(
            run_id,
            tool,
            "error" if result.is_error else "ok",
            round((perf_counter() - started) * 1000, 3),
            None,
        )
    )


async def dispatch_tool(
    run: RunContext, registry: ToolRegistry, name: str, arguments: JsonObject
) -> ToolResult:
    alongside = run.activity.begin()
    started = perf_counter()
    result = ToolResult("", True)
    try:
        result = (
            ToolResult("draw it from the results", True)
            if name in ITEM_TOOLS and alongside
            else await registry.call(run, name, arguments)
        )
        return result
    finally:
        run.activity.end()
        _sink_step(run.run_id, registry, name, result, started)
