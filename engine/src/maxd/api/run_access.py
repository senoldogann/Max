"""A run's tool endpoint and whether it offers the provider's web search."""

import logging
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass

from maxd.agent.run_context import RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.providers.base import McpConnection
from maxd.store.policy import PolicyCorruptError, PolicyStore, allows_web_search

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class RunToolAccess:
    """A run's tool endpoint; ``web_search`` says whether it offers the provider's search.

    The search is offered per run, and a run can only narrow (task
    386): it is on only when the run's start rule did not block Web
    browsing -- a missing start rule or category blocks -- and the
    policy read at lease time still allows it, so a Block set between
    claim and lease turns it off and a loosening in that window does
    not turn it on. An unreadable policy fails closed. A Block set
    after the lease cannot reach a CLI that is already running; Max's
    own browser tools still refuse at once.
    """

    url: str
    tokens: RunTokens
    web_search: bool
    policy: PolicyStore

    @contextmanager
    def lease(self, run: RunContext) -> Generator[McpConnection]:
        web_search = self.web_search and self._search_allowed(run)
        token = self.tokens.mint(run)
        try:
            yield McpConnection(self.url, token, web_search=web_search)
        finally:
            self.tokens.revoke(token)

    def _search_allowed(self, run: RunContext) -> bool:
        start = dict(run.start_rule) if run.start_rule is not None else {}
        if start.get("web_browsing", "block") == "block":
            return False
        try:
            return allows_web_search(self.policy.read(), run.approval_mode)
        except PolicyCorruptError as error:
            logger.warning(
                "web_search_off_policy_unreadable",
                extra={"run_id": run.run_id, "error": str(error)},
            )
            return False
