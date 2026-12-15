"""The tool group registry a claude-subscription run is served from (task 648).

A group is one line in ``TOOL_GROUPS``; ``served_tools`` builds the groups in
that order and combines them, so the model sees the tools in registry order.
"""

from typing import cast

import pytest

from maxd.agent.run_context import RunContext
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult, ToolSpec
from maxd.tool_wiring import TOOL_GROUPS, ToolServices, served_tools


async def _handler(run: RunContext, arguments: JsonObject) -> ToolResult:
    return ToolResult("ok", False)


def _group(*names: str) -> ToolRegistry:
    return ToolRegistry([(ToolSpec(name, name, {}), _handler) for name in names])


_SERVICES = cast(ToolServices, object())


def test_groups_are_combined_in_registry_order() -> None:
    served = served_tools(_SERVICES, (lambda _: _group("b", "a"), lambda _: _group("c")))
    assert [spec.name for spec in served.specs] == ["b", "a", "c"]


def test_two_groups_serving_one_name_are_refused() -> None:
    with pytest.raises(ValueError, match="duplicate"):
        _ = served_tools(_SERVICES, (lambda _: _group("a"), lambda _: _group("a")))


def test_the_registry_is_a_plain_tuple_of_groups() -> None:
    assert isinstance(TOOL_GROUPS, tuple)
    assert all(callable(group) for group in TOOL_GROUPS)
