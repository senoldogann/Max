"""Whether one address may be fetched for a picture (task 626 review, task 909).

Card pictures and feed item pictures share this rule, so a picture fetch
never reaches a host the permission gate would not let a look reach.
"""

from urllib.parse import urlsplit

from maxd.agent.run_context import RunContext
from maxd.agent.tools.gate import Gate, ToolTarget, refusal_off_loop
from maxd.net.fetch import FetchAuthorizer


def is_https_address(url: str) -> bool:
    """Absolute ``https`` with a host and no userinfo; anything else is refused, never upgraded."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    return parts.scheme == "https" and bool(parts.netloc) and "@" not in parts.netloc


def picture_authorizer(gate: Gate | None, run: RunContext) -> FetchAuthorizer:
    """The authorizer for one run's picture fetches.

    Https only, and the gate must allow the host: the check never
    prompts, so a Block or an Ask both answer no and the picture is
    left out. The gate is asked on every call, with no per-host cache:
    an Allow flipped to Block mid-call, or racing concurrent fetches,
    must not reuse the first decision for a host. Without a gate
    nothing is fetched (fail closed).
    """

    async def authorize(url: str) -> bool:
        if gate is None or not is_https_address(url):
            return False
        decision = await gate.check(run, "present_items", ToolTarget(url, "look"))
        return await refusal_off_loop(decision, "Not fetched.") is None

    return authorize
