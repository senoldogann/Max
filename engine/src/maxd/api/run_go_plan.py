"""Which runs may use OpenCode Go, and the tool lease a Go run holds."""

from collections.abc import Generator
from contextlib import contextmanager

from maxd.agent.run_context import RunContext
from maxd.api.go_run import GoTools, PublicGoPrompt
from maxd.api.run_stream import RunPlan, RunToolAccess, keep_event
from maxd.providers.base import McpConnection, Provider
from maxd.providers.opencode_go import OpenCodeGo
from maxd.settings import Settings
from maxd.store import Run


@contextmanager
def tool_lease(
    access: RunToolAccess | GoTools | None, run: RunContext
) -> Generator[McpConnection | None]:
    """Hold the run's tool access while it streams.

    Max's own tools lend an MCP connection; Go tools run in process, so
    they hold the same lease without one.
    """
    if isinstance(access, RunToolAccess):
        with access.lease(run) as connection:
            yield connection
    elif isinstance(access, GoTools):
        with access.access.lease(run):
            yield None
    else:
        yield None


def valid_go_plan(settings: Settings, provider: Provider, record: Run, plan: RunPlan) -> bool:
    """Whether the plan, provider and settings agree about OpenCode Go.

    A run that does not involve Go at all is valid. A Go run must use the
    Go provider and the Go settings, carry the public Go prompt with no
    private reply or prompt version, keep events the default way, and
    reach tools only as an owner chat (never a scheduled run).
    """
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
