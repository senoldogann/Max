"""``browser_create_login``: a new account's password, made and kept by Max (task 634).

Given a sign-up form's password field (and the field that repeats it), and
the username the owner wants, Max makes the password itself, keeps the login
in the vault, and fills both fields. The model never chooses, sees or records
the password: it is held as a secret from the moment it is made, so a page
echo of it is redacted, and it never stands in a tool result, a log line or
the prompt.

It writes the owner's vault and types a password into a page, as a fill
does: it always asks, Full Auto included, and the vault must be available.
The password goes into the Keychain before the page is touched, so a vault
that cannot be written refuses first; the login's row is added only once
every field filled, in one transaction with the removal of the login it
replaces. A fill that fails empties the fields already filled and takes the
password back, so the old login stays and no form holds a password that
nothing kept.
"""

import asyncio
import json
import logging
import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime
from typing import cast
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from maxd.action_identity import TARGET_CHANGED
from maxd.agent.run_context import RunContext
from maxd.agent.tools.gate import Gate, ToolTarget, refused_result_off_loop
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult, ToolSpec
from maxd.browser.driver import BrowserDriverError, StaleRefError
from maxd.browser.driver.types import ElementRef
from maxd.browser.service import BrowserService
from maxd.providers.base import VaultFill
from maxd.store.runs import RunStore
from maxd.vault.errors import VaultDuplicateEntryError, VaultError
from maxd.vault.passwords import new_password
from maxd.vault.store import VaultEntry, VaultStore

_LOG = logging.getLogger(__name__)

#: The default port of the one scheme a login is made on.
_HTTPS_PORT = 443


class _CreateLogin(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=1, max_length=200)
    password_field: str = Field(min_length=1, max_length=32)
    repeat_field: str | None = Field(default=None, max_length=32)
    #: Make a new login when one already exists for this site and username.
    replace: bool = False


def _spec() -> ToolSpec:
    model = _CreateLogin
    return ToolSpec(
        "browser_create_login",
        "Make a password for a new account, keep the login in the vault, and "
        "fill the sign-up form's password field (and its repeat field) with it "
        "by ref. Never make up a password yourself. It always asks, and the "
        "vault must be available.",
        cast(JsonObject, model.model_json_schema()),
    )


#: Fixed refusals: the code the model reads, and the one sentence it gets.
LOGIN_REFUSALS: dict[str, str] = {
    "vault_unavailable": (
        "error [vault_unavailable]: The vault is unavailable, so no login was made."
    ),
    "duplicate": (
        "error [vault_duplicate]: A login already exists for this site and username. "
        "Use vault_list to see it, or pass replace true to make a new one."
    ),
    "not_https": (
        "error [vault_not_https]: This page is not served over HTTPS, so no login was made."
    ),
    "bad_port": (
        "error [vault_bad_port]: This page is not on the default HTTPS port, so no login was made."
    ),
    "wrong_field": (
        "error [vault_wrong_field]: That field is not a password field, so no login was made."
    ),
    "not_visible": (
        "error [vault_not_visible]: That password field is not visible, so no login was made."
    ),
    "fill_mismatch": (
        "error [vault_fill_mismatch]: The field did not keep the password, "
        "so the login was removed."
    ),
    "fill_failed": (
        "error [vault_fill_failed]: The browser could not fill the field, so the login was removed."
    ),
    "owner_control": (
        "error [owner_has_control]: The owner has taken control of this run's "
        "live view, so no login was made."
    ),
    "run_ended": ("error [vault_run_ended]: This run has ended. The action was not taken."),
    "changed": TARGET_CHANGED,
}


class BrowserLoginTools:
    """The create-login tool, on the calling run's own tab and vault store."""

    def __init__(self, browser: BrowserService, gate: Gate, store: VaultStore, runs: RunStore):
        self._browser = browser
        self._gate = gate
        self._store = store
        self._runs = runs

    def registry(self) -> ToolRegistry:
        return ToolRegistry(((_spec(), self.create),))

    async def create(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        try:
            args = _CreateLogin.model_validate(arguments)
        except ValidationError:
            return ToolResult(
                "Give browser_create_login a username, a password field ref and, "
                "when the form has one, its repeat field ref.",
                True,
            )
        view = self._browser.view(run.run_id, run.activity.redact)
        password = view.issued_ref(args.password_field)
        repeat = view.issued_ref(args.repeat_field) if args.repeat_field is not None else None
        if password is None or (args.repeat_field is not None and repeat is None):
            return ToolResult("Look again and use an element from the latest browser view.", True)
        try:
            session = await self._browser.session()
            url = await session.current_url(run.run_id)
        except BrowserDriverError:
            return ToolResult("Open the sign-up page first.", True)
        if refusal := _page_problem(url):
            return ToolResult(LOGIN_REFUSALS[refusal], True)
        host = cast(str, urlsplit(url).hostname)
        existing = await self._existing(host, args.username)
        if existing is not None and not args.replace:
            return ToolResult(LOGIN_REFUSALS["duplicate"], True)
        target = ToolTarget(
            url,
            "create_login",
            password.role,
            password.name,
            fill_entry_label=host,
            fill_username=args.username,
            fill_field_ref=args.password_field,
        )
        decision = await self._gate.check(run, "browser_create_login", target)
        if denied := await refused_result_off_loop(
            decision, "Max did not allow this login to be made."
        ):
            return denied
        if decision.live is None:
            return ToolResult(LOGIN_REFUSALS["run_ended"], True)
        try:
            await self._browser.session()
        except BrowserDriverError:
            return ToolResult("Open the sign-up page first.", True)
        fields: list[tuple[str, ElementRef]] = [(args.password_field, password)]
        if args.repeat_field is not None and repeat is not None:
            fields.append((args.repeat_field, repeat))
        return await self._make(run, args.username, fields, existing, url, decision.live)

    async def _make(
        self,
        run: RunContext,
        username: str,
        fields: list[tuple[str, ElementRef]],
        existing: VaultEntry | None,
        url: str,
        live: Callable[[], bool],
    ) -> ToolResult:
        """Make the password, stage it, fill every field, then keep the login."""
        host = cast(str, urlsplit(url).hostname)
        secret = new_password()
        # Held before either field is filled, so a page echo of it is
        # redacted for the rest of the run, and a screenshot on this host
        # is refused (the same rule a vault fill follows).
        run.activity.add_secret(secret)
        run.activity.add_filled_host(host)
        entry = await self._stage(host, username, secret)
        if isinstance(entry, ToolResult):
            return entry
        refusal = await self._fill_and_keep(run, entry, fields, existing, secret, url, live)
        if refusal is not None:
            return ToolResult(LOGIN_REFUSALS[refusal], True)
        body = {"created": True, "host": host, "username": username, "fields_filled": len(fields)}
        return ToolResult(json.dumps(body, ensure_ascii=False), False)

    async def _fill_and_keep(
        self,
        run: RunContext,
        entry: VaultEntry,
        fields: list[tuple[str, ElementRef]],
        existing: VaultEntry | None,
        secret: str,
        url: str,
        live: Callable[[], bool],
    ) -> str | None:
        """Fill every field, then keep the login; a refusal code, or ``None``.

        A refusal, or a run Stop that cancels the call midway, empties
        the fields and takes the staged password back before it ends,
        so neither the page nor the Keychain is left holding a password
        no vault row keeps (recheck-634-r2). The commit itself is
        carried to its end, since its row is written in a thread a Stop
        cannot halt, and every clean-up and the trail event after it are
        shielded, so another Stop cannot cut them short (recheck-634-r3).
        """
        host = cast(str, urlsplit(url).hostname)
        filled: list[tuple[str, ElementRef]] = []
        touched: list[tuple[str, ElementRef]] = []
        refusal: str | None = None
        try:
            for field, issued in fields:
                touched.append((field, issued))
                if refusal := await self._fill(run, field, issued, host, secret, url, live):
                    break
                filled.append((field, issued))
        except asyncio.CancelledError:
            await asyncio.shield(self._undo(run, entry, touched, host, url))
            raise
        if refusal is None:
            # The old login (``replace``) goes only now, with the new row in
            # the same transaction: a fill that failed above kept it.
            commit = asyncio.ensure_future(self._commit(entry, existing))
            refusal, stopped = await _carried(commit)
        else:
            stopped = False
        if refusal is not None:
            await asyncio.shield(self._undo(run, entry, filled, host, url))
        else:
            await asyncio.shield(self._record(run, entry, host, len(secret)))
        if stopped:
            raise asyncio.CancelledError
        return refusal

    async def _existing(self, host: str, username: str) -> VaultEntry | None:
        """The login this site and username already have, if one does."""
        wanted = username.strip().casefold()
        for entry in await self._store.list_entries():
            if entry.kind != "password" or entry.host != host:
                continue
            if (entry.username_hint or "").strip().casefold() == wanted:
                return entry
        return None

    async def _stage(self, host: str, username: str, secret: str) -> VaultEntry | ToolResult:
        """Put the password in the Keychain before the page is touched; no row yet."""
        try:
            return await self._store.stage(
                kind="password",
                label=host,
                blob=json.dumps({"password": secret}),
                host=host,
                username_hint=username,
                card_brand=None,
                card_last4=None,
                source="chrome",
                now=datetime.now(UTC).isoformat(),
            )
        except VaultError as error:
            _LOG.warning("create_login_vault_failed", extra={"error": type(error).__name__})
            return ToolResult(LOGIN_REFUSALS["vault_unavailable"], True)

    async def _commit(self, entry: VaultEntry, replacing: VaultEntry | None) -> str | None:
        """Add the login's row, swapping out ``replacing``; a refusal code, or ``None``."""
        try:
            await self._store.commit(entry, replacing)
        except VaultDuplicateEntryError:
            return "duplicate"
        except (VaultError, sqlite3.Error) as error:
            _LOG.warning("create_login_vault_failed", extra={"error": type(error).__name__})
            return "vault_unavailable"
        return None

    async def _undo(
        self,
        run: RunContext,
        entry: VaultEntry,
        filled: list[tuple[str, ElementRef]],
        host: str,
        url: str,
    ) -> None:
        """Empty the fields already filled, then take the staged password back.

        A field left holding a password nothing kept could still be sent
        (task 634 review), so each is filled with nothing through the
        same checked path. A failure there is logged; the page moved on.
        """
        for field, issued in reversed(filled):
            try:
                outcome = await self._browser.fill_secret(
                    run.run_id, field, issued, host, "", url, lambda: True
                )
                cleared = outcome.ok
            except BrowserDriverError:
                cleared = False
            if not cleared:
                _LOG.warning("create_login_clear_failed", extra={"run_id": run.run_id})
        try:
            await self._store.discard(entry)
        except VaultError as error:
            _LOG.warning("create_login_cleanup_failed", extra={"error": type(error).__name__})

    async def _fill(
        self,
        run: RunContext,
        field: str,
        issued: ElementRef,
        host: str,
        secret: str,
        url: str,
        live: Callable[[], bool],
    ) -> str | None:
        """Fill one password field; the refusal code, or ``None`` when it filled."""
        try:
            outcome = await self._browser.fill_secret(
                run.run_id, field, issued, host, secret, url, live
            )
        except StaleRefError:
            return "changed"
        except BrowserDriverError:
            _LOG.warning("create_login_fill_failed", extra={"run_id": run.run_id})
            return "fill_failed"
        if not outcome.ok:
            return outcome.code if outcome.code in LOGIN_REFUSALS else "fill_failed"
        return None if outcome.length is not None else "fill_failed"

    async def _record(self, run: RunContext, entry: VaultEntry, host: str, length: int) -> None:
        """The one trail event for a made login: its length, never its value."""
        try:
            await asyncio.to_thread(
                self._runs.append_event,
                run.run_id,
                VaultFill(
                    ref=entry.id, kind="password", host=host, field_role="password", length=length
                ),
            )
        except sqlite3.Error as error:  # the login is made and kept
            _LOG.warning(
                "create_login_event_failed",
                extra={"run_id": run.run_id, "error": type(error).__name__},
            )


async def _carried[T](task: "asyncio.Future[T]") -> tuple[T, bool]:
    """``task``'s result once it ends, whatever Stops land meanwhile, and
    whether one did; the caller raises it again after its clean-up."""
    stopped = False
    while True:
        try:
            return await asyncio.shield(task), stopped
        except asyncio.CancelledError:
            if task.cancelled():
                raise
            stopped = True


def _page_problem(url: str) -> str | None:
    """Why a login may not be made on ``url``, as a refusal code, or ``None``."""
    try:
        split = urlsplit(url)
        port = split.port
    except ValueError:
        return "not_https"
    if split.scheme != "https" or not split.hostname:
        return "not_https"
    if port is not None and port != _HTTPS_PORT:
        return "bad_port"
    return None


__all__ = ["LOGIN_REFUSALS", "BrowserLoginTools"]
