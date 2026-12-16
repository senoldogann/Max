"""Settings routes: read the running values, save the file, restart the engine.

Only the Mac listener mounts the settings routes; the phone listener
answers 404. Two exceptions are device routes both listeners serve: the
instant-commands switch (task 698), guarded by the version answer's
``message_source``, and the Claude model choice (task 629), guarded by
``claude_choice_phone`` and limited to the two Claude fields. Only maxd
writes ``<data_dir>/settings.json``, so the app never has to validate or
serialize anything itself.
"""

import logging
from collections.abc import Callable
from typing import Annotated, cast

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from maxd.api.auth import require_local_device
from maxd.model_choice import DEFAULT_EFFORT
from maxd.settings import (
    SETTINGS,
    SETTINGS_FILE_VERSION,
    BadValue,
    Settings,
    check_value,
    masked,
    read_settings_file,
    write_settings_file,
)
from maxd.store import RunStore
from maxd.store.tokens import Device

logger = logging.getLogger(__name__)
_LOCAL = Annotated[Device, Depends(require_local_device)]


class RestartSignal:
    """Stops this engine so launchd starts it again with the saved settings."""

    def __init__(self, begin_closing: Callable[[], None]) -> None:
        self._begin_closing = begin_closing
        self._stop: Callable[[], None] | None = None

    def attach(self, stop: Callable[[], None]) -> None:
        """Give the signal the running server's stop call; tests attach a spy."""
        self._stop = stop

    def request(self) -> None:
        if self._stop is None:
            logger.warning("restart_requested_without_a_server")
            return
        logger.info("restart_requested")
        # Close admission first: the server keeps accepting on kept-alive
        # connections until its next tick, and a message admitted in that
        # window would be cancelled by the restart the 409 guard was
        # meant to keep it out of.
        self._begin_closing()
        self._stop()


class SettingsProblemOut(BaseModel):
    """Why the settings file could not be used; never a value from it."""

    path: str
    #: The setting name; ``key`` would be redacted by the log formatter.
    setting: str | None
    reason: str


class SettingsOut(BaseModel):
    """Every file setting, its value, its source and any problem with the file."""

    values: dict[str, str | int | None]
    sources: dict[str, str]
    #: Why the file was ignored, or null when it loaded cleanly.
    file_problem: SettingsProblemOut | None


class SettingsPutOut(BaseModel):
    """The saved file. The engine stops after this response and starts again."""

    restart_follows: bool = Field(
        description=(
            "True when the engine now stops so launchd starts it again with the new values. "
            "Under a dev `uv run maxd` it only stops."
        )
    )
    path: str


class SettingsBody(BaseModel):
    """A partial update: only the keys in the body change in the file."""

    model_config = ConfigDict(extra="forbid")

    version: int | None = None
    provider: str | None = None
    opencode_go_model: str | None = None
    public_url: str | None = None
    tailnet_port: int | None = None
    apns_key_id: str | None = None
    apns_team_id: str | None = None
    apns_topic: str | None = None
    #: 1 or 0 (task 698); absent keeps the file's value.
    instant_commands: int | None = None
    restart_now: bool = False


class InstantCommandsBody(BaseModel):
    """The instant-commands switch: 1 on, 0 off (task 698)."""

    model_config = ConfigDict(extra="forbid")

    instant_commands: int


class InstantCommandsOut(BaseModel):
    """The switch as the running engine resolved it: 1 on, 0 off."""

    instant_commands: int


class ClaudeSettingsBody(BaseModel):
    """Only Claude settings, separate from the stable API 3 write body."""

    model_config = ConfigDict(extra="forbid")

    claude_model: str | None = None
    claude_effort: str | None = None


class ClaudeChoiceOut(BaseModel):
    """The one phone-readable Claude choice: model and effort, nothing else."""

    claude_model: str
    claude_effort: str


class ClaudeChoiceBody(BaseModel):
    """The phone write: only the Claude model and effort, both required."""

    model_config = ConfigDict(extra="forbid")

    claude_model: str
    claude_effort: str


def _values(settings: Settings) -> dict[str, str | int | None]:
    """The running values; a masked setting never leaves the Mac in full."""
    values: dict[str, str | int | None] = {}
    for spec in SETTINGS:
        raw = getattr(settings, spec.key)
        value = cast("str | int | None", int(raw) if isinstance(raw, bool) else raw)
        values[spec.key] = masked(value) if spec.masked and isinstance(value, str) else value
    return values


def _file_problem(settings: Settings) -> SettingsProblemOut | None:
    """The first reason the current file was ignored, so Mac Settings can show it."""
    problems = read_settings_file(settings.settings_path).problems
    if not problems:
        return None
    problem = problems[0]
    return SettingsProblemOut(
        path=str(problem.path), setting=problem.setting, reason=problem.reason
    )


def _cleared(key: str) -> str:
    """What a JSON null in the body stores for one text setting."""
    return DEFAULT_EFFORT if key == "claude_effort" else ""


def _sent(body: SettingsBody | ClaudeSettingsBody) -> dict[str, object]:
    """The values the body sets; a JSON null clears a text setting."""
    sent: dict[str, object] = {}
    for key in body.model_fields_set:
        if key == "version" or key == "restart_now":
            continue
        raw: object = getattr(body, key)
        cleared = raw is None and key not in ("tailnet_port", "instant_commands")
        sent[key] = _cleared(key) if cleared else raw
    return sent


def _checked(sent: dict[str, object]) -> dict[str, str | int]:
    """Validate the body with the schema startup uses; 422 lists every bad key."""
    values: dict[str, str | int] = {}
    problems: list[dict[str, str]] = []
    for key, raw in sent.items():
        try:
            values[key] = check_value(key, raw)
        except BadValue as error:
            problems.append({"setting": key, "reason": str(error)})
    if problems:
        raise HTTPException(status_code=422, detail={"problems": problems})
    return values


def register_settings(
    router: APIRouter, settings: Settings, runs: RunStore, restart: RestartSignal
) -> None:
    """Mount the settings routes on the Mac listener only."""

    @router.get("/v1/settings")
    async def get_settings(_local: _LOCAL) -> SettingsOut:
        return SettingsOut(
            values=_values(settings),
            sources=dict(settings.sources),
            file_problem=_file_problem(settings),
        )

    @router.put("/v1/settings")
    async def put_settings(body: SettingsBody, _local: _LOCAL) -> SettingsPutOut:
        """Save the body into the file, then stop: launchd starts maxd again.

        Under a dev ``uv run maxd`` there is no supervisor, so it only stops.
        A file that is broken now is replaced, which clears its problem.
        """
        if "version" in body.model_fields_set and body.version != SETTINGS_FILE_VERSION:
            raise HTTPException(
                status_code=422,
                detail={
                    "problems": [
                        {"setting": "version", "reason": f"must be {SETTINGS_FILE_VERSION}"}
                    ]
                },
            )
        return _save(settings, runs, restart, _checked(_sent(body)), body.restart_now)

    @router.put("/v1/settings/claude")
    async def put_claude_settings(body: ClaudeSettingsBody, _local: _LOCAL) -> SettingsPutOut:
        """Save the Claude choice without restarting over an active run."""
        return _save(settings, runs, restart, _checked(_sent(body)), False)


def _save(
    settings: Settings,
    runs: RunStore,
    restart: RestartSignal,
    values: dict[str, str | int],
    restart_now: bool,
) -> SettingsPutOut:
    """Write values into the settings file, then stop for the restart."""
    path = settings.settings_path
    current = read_settings_file(path)
    for problem in current.problems:
        logger.warning(
            "settings_file_problem",
            extra={
                "path": str(problem.path),
                "setting": problem.setting,
                "reason": problem.reason,
            },
        )
    # No await between this check, the write and restart.request():
    # chat admission runs on this loop thread, so the three are one
    # step. A suspension point here would let a message in after the
    # check and have the restart cancel its run.
    if not restart_now and runs.list_in_flight():
        raise HTTPException(
            status_code=409,
            detail="A run is active. Send restart_now to restart the engine now.",
        )
    try:
        write_settings_file(path, {**current.values, **values})
    except OSError as error:
        raise HTTPException(
            status_code=500, detail=f"The settings file could not be written: {error}"
        ) from None
    restart.request()
    return SettingsPutOut(restart_follows=True, path=str(path))


def register_claude_choice(
    router: APIRouter, settings: Settings, runs: RunStore, restart: RestartSignal
) -> None:
    """Mount the phone-writable Claude choice on the device router (task 629).

    Same device token as the rest of the phone API. Reads and writes only
    ``claude_model`` and ``claude_effort``: never the settings file's other
    fields, a path, or a CLI argument. The Mac's ``/v1/settings`` routes
    stay local to the Mac listener. The app reaches these routes only when
    the version answer reports ``claude_choice_phone``.
    """

    @router.get("/v1/settings/claude-choice")
    async def get_claude_choice() -> ClaudeChoiceOut:
        return ClaudeChoiceOut(
            claude_model=settings.claude_model, claude_effort=settings.claude_effort
        )

    @router.put("/v1/settings/claude-choice")
    async def put_claude_choice(body: ClaudeChoiceBody) -> ClaudeChoiceOut:
        values = _checked({"claude_model": body.claude_model, "claude_effort": body.claude_effort})
        _save(settings, runs, restart, values, False)
        return ClaudeChoiceOut(
            claude_model=str(values["claude_model"]), claude_effort=str(values["claude_effort"])
        )


def register_instant_commands(
    router: APIRouter, settings: Settings, runs: RunStore, restart: RestartSignal
) -> None:
    """Mount the instant-commands switch on the device router (task 698).

    Both apps show the switch, so unlike the settings routes this one
    answers a paired phone too. The app reaches it only when the
    version answer reports ``message_source``; an older engine has no
    such route and is never asked. A save writes the file and stops
    the engine, as every settings save does.
    """

    @router.get("/v1/settings/instant-commands")
    async def get_instant_commands() -> InstantCommandsOut:
        return InstantCommandsOut(instant_commands=int(settings.instant_commands))

    @router.put("/v1/settings/instant-commands")
    async def put_instant_commands(body: InstantCommandsBody) -> SettingsPutOut:
        return _save(
            settings,
            runs,
            restart,
            _checked({"instant_commands": body.instant_commands}),
            False,
        )
