"""Vault tools: list the saved logins for the current site, fill one by reference.

``vault_list`` returns metadata only (ref, kind, label, host, username
hint, card brand/last4) for the current tab's top-level host — that is
the only way the model learns refs. ``fill_secret`` takes an entry ref
and a target element ref, reads the secret from the helper first, then
fills it in one evaluate in the element's own frame (see
``browser.driver.fill_secret``). The model never sees the value, its
length or the account.

Passwords (task 310) plus address/personal_info (task 376, by autocomplete
role; first fill per host asks) and cards (task 311: a card fill is a
payment, always asks, and its field may live in a fixed payment-processor
iframe — Stripe, Adyen, Braintree — named on the approval card).
"""

import asyncio
import json
import logging
import sqlite3
from typing import cast
from urllib.parse import urlsplit

from playwright.async_api import Error as PlaywrightError
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from maxd.action_identity import TARGET_CHANGED
from maxd.agent.run_context import RunContext
from maxd.agent.tools.gate import Gate, GateDecision, ToolTarget
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult, ToolSpec
from maxd.browser.driver import BrowserDriverError, StaleRefError, origin_refusal
from maxd.browser.driver.fill_secret_logic import processor_frame_allowed
from maxd.browser.driver.types import ElementRef
from maxd.browser.failures import log_browser_failure
from maxd.browser.service import BrowserErasing, BrowserService
from maxd.erase_generation import ERASE_GENERATION
from maxd.net.addresses import browser_host
from maxd.providers.base import VaultFill
from maxd.store.runs import RunStore
from maxd.vault.errors import (
    UnknownVaultEntryError,
    VaultEntryMissingError,
    VaultErasedError,
    VaultError,
)
from maxd.vault.fill_fields import field_role_for, value_for_role
from maxd.vault.store import VaultEntry, VaultStore, refuse_if_erased

_LOG = logging.getLogger(__name__)


class _NoArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _FillSecret(_NoArguments):
    ref: str = Field(min_length=1, max_length=128)
    field: str = Field(min_length=1, max_length=32)


def _spec(name: str, description: str, model: type[BaseModel]) -> ToolSpec:
    return ToolSpec(name, description, model.model_json_schema())


#: Fixed fill refusals: the code the model reads, and the one sentence
#: that explains it. The secret, its length and Playwright text never
#: appear in any of them.
FILL_REFUSALS: dict[str, str] = {
    "bad_frame": (
        "error [vault_bad_frame]: The field is in a blank or embedded frame, "
        "so the saved login was not filled."
    ),
    "opaque_origin": (
        "error [vault_opaque_origin]: The field's frame has no origin to check, "
        "so the saved login was not filled."
    ),
    "cross_origin_frame": (
        "error [vault_cross_origin_frame]: The field is in a frame from another "
        "site, so the saved login was not filled."
    ),
    "not_https": (
        "error [vault_not_https]: This page is not served over HTTPS, "
        "so the saved login was not filled."
    ),
    "host_mismatch": (
        "error [vault_host_mismatch]: The saved login belongs to another site, "
        "so it was not filled on this page."
    ),
    "wrong_field": (
        "error [vault_wrong_field]: That field does not match the saved entry, "
        "so nothing was filled."
    ),
    "not_visible": ("error [vault_not_visible]: That field is not visible, so nothing was filled."),
    "fill_mismatch": (
        "error [vault_fill_mismatch]: The field did not keep the value, so it was not filled."
    ),
    "fill_failed": ("error [vault_fill_failed]: The browser could not fill the field. Look again."),
    "bad_port": (
        "error [vault_bad_port]: This page is not on the default HTTPS port, "
        "so the saved login was not filled."
    ),
    "owner_control": (
        "error [owner_has_control]: The owner has taken control of this run's live view, "
        "so the saved login was not filled. Repeat the call; do not answer, ask or "
        "finish while the owner holds control."
    ),
    "run_ended": ("error [vault_run_ended]: This run has ended. The action was not taken."),
    # The same words browser_act refuses with when the page moved on
    # after the gate judged it.
    "changed": TARGET_CHANGED,
    "payment_changed": (
        "error [vault_payment_changed]: The amount or destination changed or could not "
        "be confirmed. This field was not filled. Review the checkout before trying again."
    ),
    # Not a driver code: the store refuses a read an erase overtook
    # (task 637), and the refs the model holds may be stale.
    "erased": (
        "error [vault_erased]: An erase ran while this was waiting, so the saved "
        "login was not used. List the saved logins for this site again first."
    ),
}


class VaultTools:
    """The vault tools, on the calling run's own tab and vault store."""

    def __init__(
        self, store: VaultStore, browser: BrowserService, runs: RunStore, gate: Gate
    ) -> None:
        self._store = store
        self._browser = browser
        self._runs = runs
        self._gate = gate

    def registry(self) -> ToolRegistry:
        return ToolRegistry(
            (
                (
                    _spec(
                        "vault_list",
                        "List the saved entries for the site in the run's tab (logins, "
                        "cards, address, personal info): ref, kind, label, host, "
                        "username hint, card brand/last4, never a value. "
                        "Use the ref with fill_secret.",
                        _NoArguments,
                    ),
                    self.list_entries,
                ),
                (
                    _spec(
                        "fill_secret",
                        "Fill a saved entry into a field by reference (entry ref from "
                        "vault_list, field ref from the latest view). A password must "
                        "belong to this site; address/personal info fills by "
                        "autocomplete role, first fill per site asks; a card fill "
                        "asks as a payment. HTTPS only.",
                        _FillSecret,
                    ),
                    self.fill_secret,
                ),
            )
        )

    async def list_entries(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        # Captured at entry, so an erase during the URL read or the
        # store read refuses instead of returning rows across it.
        read_at = ERASE_GENERATION.current()
        try:
            _NoArguments.model_validate(arguments)
        except ValidationError:
            return ToolResult("vault_list takes no arguments.", True)
        if not self._browser.has_tab(run.run_id):
            return ToolResult("Open a page first.", True)
        try:
            session = await self._browser.session()
            url = await session.current_url(run.run_id)
        except BrowserErasing:
            # An erase in progress refuses the session itself; that is
            # the same fixed refusal as a read an erase overtook.
            return ToolResult(FILL_REFUSALS["erased"], True)
        except BrowserDriverError:
            return ToolResult("Open a page first.", True)
        try:
            host = browser_host(urlsplit(url).hostname or "")
        except (UnicodeError, ValueError):
            return ToolResult("No saved logins for this site.", False)
        try:
            entries = await self._store.list_entries(read_at=read_at)
        except VaultErasedError:
            return ToolResult(FILL_REFUSALS["erased"], True)
        rows: list[JsonObject] = []
        for entry in entries:
            # Hostless address/personal_info and cards list anywhere.
            if entry.kind == "password":
                if entry.host is None:
                    continue
                try:
                    entry_host = browser_host(entry.host)
                except (UnicodeError, ValueError):
                    continue
                if entry_host != host:
                    continue
            elif entry.kind not in ("address", "personal_info", "card"):
                continue
            row: JsonObject = {
                "ref": entry.id,
                "kind": entry.kind,
                "label": entry.label,
                "host": entry.host,
                "username_hint": entry.username_hint,
            }
            if entry.kind == "card":
                row["card_brand"] = entry.card_brand
                row["card_last4"] = entry.card_last4
            rows.append(row)
        if not rows:
            return ToolResult("No saved logins for this site.", False)
        return ToolResult(json.dumps(rows, ensure_ascii=False), False)

    async def fill_secret(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        try:
            args = _FillSecret.model_validate(arguments)
        except ValidationError:
            return ToolResult("Give fill_secret a saved login ref and a field ref.", True)
        view = self._browser.view(run.run_id, run.activity.redact)
        issued = view.issued_ref(args.field)
        if issued is None:
            return ToolResult("Look again and use an element from the latest browser view.", True)
        async with self._browser.actions(run.run_id):
            return await self._fill_checked(run, args, issued)

    async def _fill_checked(
        self, run: RunContext, args: _FillSecret, issued: ElementRef
    ) -> ToolResult:
        """The fill after the ref check: metadata, gate, helper read, fill.

        The entry's metadata is read first (no secret), so a fill
        whose entry belongs to another host refuses before the gate:
        in Ask mode the card can then never name one site while the
        fill lands on another. The gate is checked before the secret
        is read from the helper, the URL it judged travels into the
        fill, and the gate's ``live`` check is re-checked inside the
        browser fill, immediately before the secret is sent (see
        :meth:`BrowserService.fill_secret`), so a Stop or a policy
        change to Block that arrives during the helper read — or
        during the snapshot that resolves the field — refuses the
        fill instead of filling it. The erase generation is captured
        before all of it — before the metadata read and the gate,
        whose Ask wait is unbounded — the store rechecks it around
        the helper read, and the fill rechecks it again immediately
        before the secret is sent, so a fill approved across an
        owner erase fills nothing (task 637).
        """
        read_at = ERASE_GENERATION.current()
        try:
            session = await self._browser.session()
            url = await session.current_url(run.run_id)
        except BrowserErasing:
            return ToolResult(FILL_REFUSALS["erased"], True)
        except BrowserDriverError as error:
            _LOG.warning(
                "fill_secret_no_page",
                extra={"run_id": run.run_id, "error": type(error).__name__},
            )
            return ToolResult("Open a page first.", True)
        entry = await self._entry_metadata(args.ref)
        if isinstance(entry, ToolResult):
            return entry
        # Hostless kinds fill on the page host; a card binds its approval
        # to the merchant (page) host, never to a stored host (311).
        # https/default port still apply.
        host = (
            urlsplit(url).hostname if entry.kind == "card" else entry.host or urlsplit(url).hostname
        )
        if not host:
            return ToolResult(FILL_REFUSALS["bad_frame"], True)
        if refusal := origin_refusal(url, host):
            return ToolResult(FILL_REFUSALS[refusal], True)
        role: str | None = None
        if entry.kind != "password":
            try:
                autocomplete = await self._browser.field_autocomplete(
                    run.run_id, args.field, issued
                )
            except BrowserErasing:
                return ToolResult(FILL_REFUSALS["erased"], True)
            except StaleRefError:
                return ToolResult(
                    "Look again and use an element from the latest browser view.", True
                )
            except BrowserDriverError:
                return ToolResult(FILL_REFUSALS["fill_failed"], True)
            role = field_role_for(entry.kind, autocomplete or "")
            if role is None:
                return ToolResult(FILL_REFUSALS["wrong_field"], True)
        frame_host: str | None = None
        amount: str | None = None
        if entry.kind == "card":
            try:
                frame_host, amount = await self._browser.card_field_facts(
                    run.run_id, args.field, issued
                )
            except BrowserErasing:
                return ToolResult(FILL_REFUSALS["erased"], True)
            except StaleRefError:
                return ToolResult(
                    "Look again and use an element from the latest browser view.", True
                )
            except BrowserDriverError:
                return ToolResult(FILL_REFUSALS["fill_failed"], True)
            if frame_host == "" or (
                frame_host is not None
                and frame_host != host
                and not processor_frame_allowed(f"https://{frame_host}/")
            ):
                # Only the fixed processors may host a card field
                # cross-origin; refuse before the gate and any secret.
                return ToolResult(FILL_REFUSALS["cross_origin_frame"], True)
            # Never approve an amount or processor the card cannot show in full.
            if not amount or len(amount) > 80 or len(frame_host or "") > 160:
                return ToolResult(FILL_REFUSALS["payment_changed"], True)
            if frame_host == host:
                frame_host = None
        # A fill can sign in, so it goes through the gate like any
        # browser act: category web_browsing, target the top-level
        # host. Ask mode and per-host Block rules apply, and the
        # gate is checked before the secret is read from the helper.
        first_for_host = entry.kind in ("address", "personal_info") and not await asyncio.to_thread(
            self._runs.has_vault_fill, host, ("address", "personal_info")
        )
        target = ToolTarget.fill_secret(
            url,
            issued.role,
            issued.name,
            entry.label,
            entry.username_hint,
            args.field,
            kind=entry.kind,
            first_for_host=first_for_host,
            card_brand=entry.card_brand if entry.kind == "card" else None,
            card_last4=entry.card_last4 if entry.kind == "card" else None,
            frame_host=frame_host,
            amount=amount,
            entry_ref=args.ref if entry.kind == "card" else None,
        )
        decision = await self._gate.check(run, "fill_secret", target)
        if denied := decision.refused_result("Max did not allow this fill."):
            return denied
        if decision.live is None:
            # A fill without a live check cannot re-check a Stop or
            # a Block before the secret is sent, so it fails closed
            # instead of filling unchecked.
            return ToolResult(FILL_REFUSALS["run_ended"], True)
        loaded = await self._load_value(args.ref, read_at, entry.kind, role)
        if isinstance(loaded, ToolResult):
            return loaded
        secret = loaded
        # Remember the value for run-long redaction BEFORE the fill,
        # so a refused fill — or a cancellation after the setter
        # ran — still redacts a page echo of it. The host is recorded
        # with it (task 359): a screenshot there is refused for the
        # rest of the run, even if this fill is cut short after the
        # setter ran.
        run.activity.add_secret(secret)
        if entry.kind == "card":
            run.activity.add_card_filled_host(host)
        else:
            run.activity.add_filled_host(host)
        return await self._run_fill(
            run,
            args,
            issued,
            decision,
            entry.kind,
            role,
            host,
            secret,
            url,
            read_at,
            frame_host is not None,
            frame_host,
            target.fill_amount,
        )

    @staticmethod
    def _erased_refusal(ref: str, read_at: int) -> ToolResult | None:
        """The erased refusal when an erase overtook ``read_at``, else ``None``.

        Goes through the store's check, so the refusal logs exactly
        the one ``vault_read_after_erase`` line a refused read logs.
        """
        try:
            refuse_if_erased(ref, read_at)
        except VaultErasedError:
            return ToolResult(FILL_REFUSALS["erased"], True)
        return None

    async def _run_fill(
        self,
        run: RunContext,
        args: _FillSecret,
        issued: ElementRef,
        decision: GateDecision,
        kind: str,
        role: str | None,
        host: str,
        secret: str,
        url: str,
        read_at: int,
        allow_processor_frame: bool,
        approved_frame_host: str | None,
        approved_amount: str | None,
    ) -> ToolResult:
        """The browser fill and its fixed-code outcome as a tool result.

        The erase generation is rechecked here, after the store's
        post-read check: once before the browser is touched, and
        again folded into the ``live`` check the browser runs
        immediately before the secret is sent, so an erase
        completing anywhere between the helper read and the fill
        landing refuses instead of filling (task 637).
        """
        live = decision.live
        assert live is not None  # checked in _fill_checked, before the secret read
        if refusal := self._erased_refusal(args.ref, read_at):
            return refusal
        erased_during_fill = False

        def live_check() -> bool:
            nonlocal erased_during_fill
            if ERASE_GENERATION.moved_since(read_at):
                erased_during_fill = True
                return False
            return live()

        try:
            outcome = await self._browser.fill_secret(
                run.run_id,
                args.field,
                issued,
                host,
                secret,
                url,
                live_check,
                field_tokens=frozenset({role}) if role else None,
                allow_processor_frame=allow_processor_frame,
                approved_frame_host=approved_frame_host,
                approved_amount=approved_amount,
            )
        except BrowserErasing:
            return ToolResult(FILL_REFUSALS["erased"], True)
        except StaleRefError:
            return ToolResult("Look again and use an element from the latest browser view.", True)
        except BrowserDriverError as error:
            _LOG.warning(
                "fill_secret_failed",
                extra={"run_id": run.run_id, "error": type(error).__name__},
            )
            return ToolResult(FILL_REFUSALS["fill_failed"], True)
        except PlaywrightError as error:
            log_browser_failure("fill_secret", error)
            return ToolResult(FILL_REFUSALS["fill_failed"], True)
        if not outcome.ok and erased_during_fill:
            # The live check refused the fill as run-ended; the
            # refusal the model reads is the erased one, logged once.
            return self._erased_refusal(args.ref, read_at) or ToolResult(
                FILL_REFUSALS["erased"], True
            )
        if not outcome.ok:
            if outcome.code is None or outcome.code not in FILL_REFUSALS:
                return ToolResult(FILL_REFUSALS["fill_failed"], True)
            # A fill stopped before the secret was sent by a Block or
            # an owner take-over records its refusal (task 387).
            return ToolResult(
                FILL_REFUSALS[outcome.code], True, refusal=decision.dispatch_refusal()
            )
        if outcome.length is None:
            return ToolResult(FILL_REFUSALS["fill_failed"], True)
        await self._record_fill(run, args.ref, kind, host, role or issued.role, outcome.length)
        return ToolResult(json.dumps({"filled": True, "kind": kind, "host": host}), False)

    async def _entry_metadata(self, ref: str) -> VaultEntry | ToolResult:
        """The entry's metadata row for ``ref``, or the refusal.

        No secret is read here: an unknown ref and a non-password
        entry refuse before the gate, so the gate only ever judges
        a fill that could land on the page it names.
        """
        try:
            entry = await self._store.metadata(ref)
        except UnknownVaultEntryError:
            return ToolResult(
                "error [vault_unknown_entry]: No saved login with that ref. "
                "List the saved logins for this site first.",
                True,
            )
        if entry.kind == "password" and entry.host is None:
            return ToolResult(
                "error [vault_invalid_blob]: The saved login is damaged and cannot be filled.",
                True,
            )
        return entry

    async def _load_value(
        self, ref: str, read_at: int, kind: str, role: str | None
    ) -> str | ToolResult:
        """The one value of ``ref`` that may fill this field, or the refusal.

        The secret is read from the helper first, before the browser is
        touched, so a refusal never reaches the page. ``read_at`` is
        the erase generation from before the gate wait.
        """
        try:
            entry, blob = await self._store.get(ref, read_at=read_at)
        except UnknownVaultEntryError:
            return ToolResult(
                "error [vault_unknown_entry]: No saved login with that ref. "
                "List the saved logins for this site first.",
                True,
            )
        except VaultEntryMissingError:
            return ToolResult(
                "error [vault_entry_missing]: The saved login's Keychain item "
                "is missing, so it cannot be filled.",
                True,
            )
        except VaultErasedError:
            return ToolResult(FILL_REFUSALS["erased"], True)
        except VaultError as error:
            # The vault error messages name no secret (see vault/errors).
            return ToolResult(f"error [vault_unavailable]: The vault is unavailable: {error}", True)
        if entry.kind != kind:
            return ToolResult(
                "error [vault_wrong_kind]: That saved entry changed kind. "
                "List the saved entries for this site again first.",
                True,
            )
        secret = (
            _password_from_blob(blob)
            if kind == "password"
            else value_for_role(kind, blob, role or "")
        )
        if secret is None:
            return ToolResult(
                "error [vault_invalid_blob]: The saved entry has no value for "
                "that field, so it cannot be filled.",
                True,
            )
        return secret

    async def _record_fill(
        self, run: RunContext, ref: str, kind: str, host: str, field_role: str, length: int
    ) -> None:
        """The one trail event for a fill: length only, never the value.

        A trail write that fails must not un-fill the field, so it is
        logged and the success stands.
        """
        try:
            await asyncio.to_thread(
                self._runs.append_event,
                run.run_id,
                VaultFill(ref=ref, kind=kind, host=host, field_role=field_role, length=length),
            )
        except sqlite3.Error as error:  # the fill already happened
            _LOG.warning(
                "vault_fill_event_failed",
                extra={"run_id": run.run_id, "error": type(error).__name__},
            )


def _password_from_blob(blob: str) -> str | None:
    """The password a blob carries, or ``None`` when it carries no usable one.

    A password blob is ``{"password": "<value>"}``; anything else is
    damaged. An empty password fills nothing, so it counts as unusable.
    """
    try:
        parsed: object = json.loads(blob)
    except ValueError:
        return None
    if not isinstance(parsed, dict):
        return None
    password = cast(dict[str, object], parsed).get("password")
    return password if isinstance(password, str) and password else None


__all__ = ["VaultTools"]
