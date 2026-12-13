"""Structured copy hints for the engine's own legacy terminal diagnostics.

The database and old clients keep the original messages. Match only fixed
engine templates and known provider IDs; neither arbitrary provider text
nor a user message is interpreted as a template by the client.
"""

import re
from typing import Literal

from pydantic import BaseModel, Field

from maxd.agent.progress import SILENCE_MESSAGE

STOPPED_MESSAGE = "Stopped by the owner."
INTERRUPTED_MESSAGE = "maxd stopped before this run finished"
NOT_SAVED_MESSAGE = "the result could not be saved"
CRASHED_MESSAGE = "maxd could not finish this run"
_PROVIDER = r"(claude-subscription|opencode-go|scripted)"
_MISMATCH = re.compile(rf"Schedule requires {_PROVIDER}; Max is configured for {_PROVIDER}\.")


RunErrorDetailKind = Literal[
    "owner_stopped",
    "engine_restarted",
    "schedule_provider_mismatch",
    "desktop_locked",
    "display_asleep",
    "allow_accessibility",
    "allow_screen_recording",
    "quota",
    "timed_out_chat",
    "timed_out_scheduled",
    "timed_out_tidy",
    "timed_out_text_job",
    "timed_out_silent",
]
_ACCESSIBILITY_MESSAGE = (
    "Allow Accessibility for Max in System Settings → Privacy & Security → Accessibility."
)
_SCREEN_RECORDING_MESSAGE = (
    "Allow Screen Recording for Max in "
    "System Settings → Privacy & Security → Screen & System Audio Recording."
)
#: The watchdog's fixed ``timed_out`` text per run kind
#: (``maxd.api.run_limits.timed_out_message``), so the apps can word the
#: timeout by kind instead of calling every run a scheduled one. The
#: silence watch's text (``maxd.agent.progress.SILENCE_MESSAGE``) is a
#: timeout of its own kind: no output at all, not a wall clock expiring.
_TIMED_OUT: dict[str, RunErrorDetailKind] = {
    "Timed out: the reply did not finish within 30 minutes.": "timed_out_chat",
    "Timed out: the scheduled run did not finish within 30 minutes.": "timed_out_scheduled",
    "Timed out: the memory tidy run did not finish within 5 minutes.": "timed_out_tidy",
    "Timed out: the job did not finish within 5 minutes.": "timed_out_text_job",
    SILENCE_MESSAGE: "timed_out_silent",
}
_DESKTOP: dict[str, RunErrorDetailKind] = {
    "Unlock the Mac before using desktop controls.": "desktop_locked",
    "Wake the Mac display before using desktop controls.": "display_asleep",
    _ACCESSIBILITY_MESSAGE: "allow_accessibility",
    _SCREEN_RECORDING_MESSAGE: "allow_screen_recording",
}


class RunErrorDetail(BaseModel):
    kind: RunErrorDetailKind
    required_provider: str | None
    configured_provider: str | None
    #: The epoch second a used-up usage window resets, when the provider
    #: said so. Only a ``quota`` error carries one; the apps format it in
    #: the owner's language and time zone instead of parsing the message.
    #: Absent when unknown, so older readers see the same shape as before.
    resets_at: int | None = Field(default=None, exclude_if=lambda value: value is None)


def error_detail(code: str, message: str, resets_at: int | None) -> RunErrorDetail | None:
    if code == "quota" and resets_at is not None:
        return RunErrorDetail(
            kind="quota",
            required_provider=None,
            configured_provider=None,
            resets_at=resets_at,
        )
    if code == "interrupted" and message == STOPPED_MESSAGE:
        return RunErrorDetail(
            kind="owner_stopped", required_provider=None, configured_provider=None
        )
    if code == "interrupted" and message == INTERRUPTED_MESSAGE:
        return RunErrorDetail(
            kind="engine_restarted", required_provider=None, configured_provider=None
        )
    if code == "unavailable" and (match := _MISMATCH.fullmatch(message)):
        return RunErrorDetail(
            kind="schedule_provider_mismatch",
            required_provider=match[1],
            configured_provider=match[2],
        )
    if code == "unavailable" and (kind := _DESKTOP.get(message)) is not None:
        return RunErrorDetail(kind=kind, required_provider=None, configured_provider=None)
    if code == "timed_out" and (kind := _TIMED_OUT.get(message)) is not None:
        return RunErrorDetail(kind=kind, required_provider=None, configured_provider=None)
    return None
