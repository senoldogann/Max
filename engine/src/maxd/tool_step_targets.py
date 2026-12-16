"""Which kind each tool records, and the target and counts it may name.

The table and the extractors are the allowlist: a step's target comes
only from here, one named argument of one named tool, so typed values,
queries and page text never enter a step. See ``maxd.tool_steps`` for
the step itself.
"""

from __future__ import annotations

import ipaddress
import logging
import re
from collections.abc import Mapping
from time import perf_counter
from typing import TYPE_CHECKING, cast
from urllib.parse import urlsplit
from uuid import uuid4

from maxd.net.addresses import browser_host
from maxd.tool_steps import (
    ToolStepCounts,
    ToolStepError,
    ToolStepEvent,
    ToolStepKind,
    ToolStepOutcome,
    ToolStepReason,
    approval_step,
)
from maxd.travel.kiwi import KIWI_HOST

if TYPE_CHECKING:
    from maxd.agent.run_context import RunContext
    from maxd.agent.tools.gate import ToolTarget
    from maxd.approvals.types import ApprovalResolution

_LOG = logging.getLogger(__name__)

#: The file a ``memory_write`` step or card names, by its ``file`` argument.
_MEMORY_WRITE_NAMES = {"identity": "IDENTITY.md", "soul": "SOUL.md", "memory": "MEMORY.md"}

#: Every registered tool's step kind; ``None`` records no step. The tidy
#: registry serves ``memory_write`` alone, under the same name and kind.
#: ``memory_write`` is refined by its ``file`` argument in ``step_kind``:
#: SOUL.md and IDENTITY.md writes are ``soul_write``/``identity_write``.
#: Sorted by tool name (a test keeps it so): one line per new tool.
TOOL_STEP_TOOLS: dict[str, ToolStepKind | None] = {
    # A script is a command_run step with no target (task 324): the
    # script text is the owner's content, never a step's target.
    "apple_script": "command_run",
    # A question is part of the answer itself, like a card: no step.
    "ask_owner": None,
    "browser_act": "page_act",
    # A saved recipe is Max's own record of a sequence, like memory; a
    # replay drives the page as browser_act does, step by step.
    "browser_action_run": "page_act",
    "browser_action_save": "memory_write",
    "browser_check": "page_act",
    "browser_console": "page_read",
    # A made login types a password into a sign-up form; the password and
    # the refs never name a step's target (task 634).
    "browser_create_login": "page_act",
    # An extension list reads the browser's loaded code; loading and
    # removing change it. The folder path and the extension id are
    # never a step's target.
    "browser_extension_list": "page_read",
    "browser_extension_load": "page_act",
    "browser_extension_remove": "page_act",
    "browser_extract": "page_read",
    "browser_find": "page_search",
    # Going back or forward opens the page there; a tab's kind follows its
    # action in ``step_kind`` (list reads, open opens, switch and close act).
    "browser_history": "page_open",
    "browser_links": "page_read",
    "browser_look": "page_read",
    "browser_navigate": "page_open",
    "browser_network": "page_read",
    "browser_screenshot": "page_read",
    "browser_tabs": "page_read",
    "browser_upload": "page_act",
    "browser_viewport": "page_act",
    "browser_wait_text": "page_read",
    "calendar_create_event": "calendar_write",
    "calendar_events": "calendar_read",
    # Record that Contacts was read, never the queried name or result.
    "contacts_lookup": "app_read",
    "desktop_act": "app_act",
    "desktop_apps": "app_read",
    "desktop_clipboard_read": "app_read",
    "desktop_clipboard_write": "app_act",
    "desktop_look": "app_read",
    "desktop_point": "app_read",
    "desktop_search": "app_read",
    # A vault fill types into a field on the page as browser_act does; its
    # target stays None, so neither the entry nor the field names a step.
    # Files on the owner's Mac (task 322); the step names the file's name
    # only, never its folder or its text.
    "file_edit": "file_write",
    "file_list": "file_read",
    "file_read": "file_read",
    "file_trash": "file_trash",
    "file_undo": "file_write",
    "file_write": "file_write",
    "fill_secret": "page_act",
    "find_help": None,
    # Kiwi.com's flight search is a public web read; the step names the
    # endpoint's host, never the route, the dates or the party (task 616).
    "flight_search": "web_search",
    # A drawn picture is part of the answer, like a card: no step.
    "generate_image": None,
    "goal_create": "goal_write",
    "goal_list": "goal_read",
    "goal_update_progress": "goal_write",
    # Searching imported history (task 679); the query and the rows it
    # finds are content, so the step names no target.
    "history_search": "page_search",
    # Mail is an app Max reads and drafts in (task 612); the step names
    # the app, never a query, an address or a subject.
    "mail_draft": "app_act",
    "mail_read": "app_read",
    "mail_search": "app_read",
    "memory_append": "memory_write",
    "memory_edit": "memory_write",
    "memory_recall": "memory_search",
    "memory_write": "memory_write",
    # Messages is a Mac app: reading chats or a code reads it, a send or draft acts
    # in it. No recipient, chat or code ever names a step (task 611, 866).
    "message_draft": "app_act",
    "messages_read": "app_read",
    "messages_send": "app_act",
    "office_file": "file_write",
    "one_time_code": "app_read",
    # Cards and a question are part of the answer itself, so they record
    # no step, like the activity feed reads them as a reply. The secret
    # card is one of those cards, and its label, reason and site never
    # enter a step.
    "present_items": None,
    "present_page": None,
    # Reminders have no read kind of their own; the list reads the same
    # Mac store the calendar does, so it shares the kind.
    "reminders_create": "reminder_write",
    "reminders_list": "calendar_read",
    # The help request is part of the answer itself, like the secret card;
    # its kind never enters a step.
    "request_owner_help": None,
    "request_secret": None,
    # The owner's own Safari opens, reads and acts like Chrome (task 634);
    # the tab's address is the target, never the page's text.
    "safari_act": "page_act",
    "safari_open": "page_open",
    "safari_read": "page_read",
    "schedule_create": "schedule_write",
    "schedule_delete": "schedule_write",
    "schedule_list": "schedule_read",
    # A shell command is a command_run step with no target: the command
    # line is the owner's content, never a step's target. A poll reads
    # the same job's output, so it records no step of its own.
    "shell_kill": "command_run",
    "shell_poll": None,
    "shell_run": "command_run",
    # The CLI's sub-agent start (task 547), named by its parser; its step comes
    # from the stream (``stream_step``), since it never reaches the MCP server.
    "subagent": "subagent_start",
    # The vault list answers with saved logins' labels and hosts; like the
    # secret card, nothing about the vault enters a step.
    "vault_list": None,
    # Captions are a public web read through the same fetch; the step
    # names the video's site, never the video.
    "watch_video": "web_fetch",
    "web_fetch": "web_fetch",
    "web_search": "web_search",
}


def step_kind(tool: str, arguments: Mapping[str, object]) -> ToolStepKind | None:
    """The kind of one call, or ``None`` when it records no step.

    Raises ``KeyError`` for a tool the table does not know: there is no
    catch-all kind, so an unclassified tool is a bug, not a fallback.
    Callers that meet a model-chosen name check the registry first.
    """
    kind = TOOL_STEP_TOOLS[tool]
    if tool == "memory_write":
        # Max's standing self, not a memory write (review-423).
        file = arguments.get("file")
        if file in ("soul", "identity"):
            return cast(ToolStepKind, f"{file}_write")
    if tool == "browser_tabs":
        match arguments.get("action"):
            case "open":
                return "page_open"
            case "switch" | "close":
                return "page_act"
            case _:
                return kind
    return kind


_HOST_LABEL = re.compile(r"[a-z0-9]([a-z0-9-]*[a-z0-9])?\Z")


def host_target(value: object) -> str | None:
    """The host a URL names, or ``None`` when naming it would say too much.

    Only http and https give a target: ``file:``, ``data:`` and every
    other scheme give ``None``. The port and any userinfo are stripped,
    the name is punycoded, and an IP literal or a single-label name
    (``localhost``, an intranet host) gives ``None``: a step may name a
    site, never an address on the owner's network.
    """
    if not isinstance(value, str) or not value or "\\" in value:
        return None
    if any(ord(char) < 33 or ord(char) == 127 for char in value):
        return None
    try:
        split = urlsplit(value)
        host = split.hostname
    except ValueError:
        return None
    if split.scheme not in ("http", "https") or not host:
        return None
    host = host.rstrip(".")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        return None
    try:
        folded = browser_host(host)
    except (UnicodeError, ValueError):
        return None
    try:
        ipaddress.ip_address(folded)
    except ValueError:
        pass
    else:
        return None
    labels = folded.split(".")
    if len(labels) < 2 or not all(_HOST_LABEL.match(label) for label in labels):
        return None
    if labels[-1] in ("local", "internal", "home", "lan", "intranet", "corp"):
        # A name that only resolves on the owner's network is an address
        # there, like the single-label names above.
        return None
    return folded


def file_target(value: object) -> str | None:
    """A file's name without its folder, or ``None`` for anything else."""
    if not isinstance(value, str) or not value:
        return None
    name = value.replace("\\", "/").rsplit("/", 1)[-1]
    if name in ("", ".", "..") or len(name) > 255:
        return None
    if any(ord(char) < 32 or ord(char) == 127 for char in name):
        return None
    return name


def app_target(value: object) -> str | None:
    """An app's name as the call named it, or ``None``.

    A name or a bundle id is the target; a path is a folder on the
    owner's Mac, so anything with a separator gives ``None``.
    """
    if not isinstance(value, str):
        return None
    name = value.strip()
    if not name or len(name) > 200 or "/" in name or "\\" in name:
        return None
    if any(ord(char) < 32 or ord(char) == 127 for char in name):
        return None
    return name


def step_target(tool: str, arguments: Mapping[str, object]) -> str | None:
    """The target one call may name, through the per-tool allowlist.

    Everything not listed gives ``None``: ``browser_act`` and
    ``desktop_act`` act on refs whose labels are page and screen text, a
    memory query is the owner's words, and goals, schedules, calendar
    ranges and search queries are content, not targets.
    """
    match tool:
        case "browser_navigate" | "web_fetch" | "watch_video":
            return host_target(arguments.get("url"))
        case "flight_search":
            # The one host the tool calls, from its fixed endpoint.
            return KIWI_HOST
        case "browser_tabs" if arguments.get("action") == "open":
            return host_target(arguments.get("url"))
        case "desktop_look" | "desktop_search":
            return app_target(arguments.get("app"))
        case "browser_upload":
            files = arguments.get("files")
            # One file names itself; several would need a list the step
            # does not carry, so the count says how many instead.
            if isinstance(files, list) and len(cast("list[object]", files)) == 1:
                return file_target(cast("list[object]", files)[0])
            return None
        case "memory_write":
            file = arguments.get("file")
            return _MEMORY_WRITE_NAMES.get(file) if isinstance(file, str) else None
        case "memory_append" | "memory_edit":
            return "MEMORY.md"
        case "mail_search" | "mail_read" | "mail_draft":
            return "Mail"
        case (
            "file_read"
            | "file_list"
            | "file_write"
            | "file_edit"
            | "file_trash"
            | "file_undo"
            | "office_file"
        ):
            return file_target(arguments.get("path"))
        case _:
            return None


def _list_len(value: object) -> int | None:
    return len(cast("list[object]", value)) if isinstance(value, list) else None


def step_counts(tool: str, arguments: Mapping[str, object]) -> ToolStepCounts:
    """The counts one call's arguments carry; nothing is read back."""
    match tool:
        case "browser_upload":
            return ToolStepCounts(files=_list_len(arguments.get("files")))
        case "browser_act" | "desktop_act":
            return ToolStepCounts(items=_list_len(arguments.get("steps")))
        case _:
            return ToolStepCounts()


def call_step(
    tool: str,
    arguments: Mapping[str, object],
    *,
    outcome: ToolStepOutcome,
    reason: ToolStepReason | None,
    started_at: str,
    duration_ms: int,
    error_code: ToolStepError | None = None,
) -> ToolStepEvent | None:
    """The step for one MCP call, or ``None`` when the tool records none."""
    kind = step_kind(tool, arguments)
    if kind is None:
        return None
    return ToolStepEvent(
        call_id=uuid4().hex,
        kind=kind,
        tool=tool,
        target=step_target(tool, arguments),
        outcome=outcome,
        reason=reason,
        started_at=started_at,
        duration_ms=duration_ms,
        counts=step_counts(tool, arguments),
        error_code=error_code,
    )


def _ask_outcome(
    status: ApprovalResolution | None,
) -> tuple[ToolStepOutcome, ToolStepReason | None]:
    """The decision as the approval step's outcome."""
    match status:
        case "allowed":
            return "ok", None
        case "denied":
            return "denied", "owner_denied"
        case "expired":
            return "timed_out", "approval_expired"
        case None:
            # The store refused to open a card: the run is not running.
            return "stopped", "run_ended"


def _ask_target(tool: str, target: ToolTarget) -> str | None:
    """The target an approval step may name, through the same allowlist.

    A control label, a goal title and a memory query ride in
    ``target.name`` and never enter a step.
    """
    match tool:
        case "browser_navigate" | "web_fetch" | "watch_video":
            return host_target(target.url)
        case "browser_history" | "browser_tabs" if target.action == "navigate":
            return host_target(target.url)
        case "desktop_look" | "desktop_search" | "desktop_point":
            return app_target(target.app_bundle_id)
        case "flight_search":
            # The card names the fixed endpoint host alone (task 616).
            return KIWI_HOST
        case "memory_write":
            return _MEMORY_WRITE_NAMES.get(target.name or "")
        case _:
            return None


def record_approval_step(
    run: RunContext,
    tool: str,
    target: ToolTarget,
    status: ApprovalResolution | None,
    started_at: str,
    started: float,
) -> None:
    """Persist the approval wait as its own ``approval_ask`` step.

    ``status`` is the broker's answer, or ``None`` when no card could
    open. A wait cancelled while its card was open records through
    ``record_cancelled_approval_step`` instead.
    """
    outcome, reason = _ask_outcome(status)
    _record(run, tool, target, outcome, reason, started_at, started)


def record_cancelled_approval_step(
    run: RunContext, tool: str, target: ToolTarget, started_at: str, started: float
) -> None:
    """Persist an approval wait a stop cut short: stopped, run ended."""
    _record(run, tool, target, "stopped", "run_ended", started_at, started)


def _record(
    run: RunContext,
    tool: str,
    target: ToolTarget,
    outcome: ToolStepOutcome,
    reason: ToolStepReason | None,
    started_at: str,
    started: float,
) -> None:
    try:
        run.activity.record_step(
            approval_step(
                tool,
                target=_ask_target(tool, target),
                outcome=outcome,
                reason=reason,
                started_at=started_at,
                duration_ms=round((perf_counter() - started) * 1000),
            )
        )
    except Exception as error:
        # The step is an account of the wait, never a reason to fail it.
        _LOG.warning(
            "tool_step_record_failed",
            extra={"run_id": run.run_id, "error": type(error).__name__},
        )
