"""Approval rows and their SSE events change in the same SQLite transaction."""

import json
import sqlite3
from collections.abc import Sequence
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, cast
from uuid import uuid4

from maxd.approvals.types import (
    Approval,
    ApprovalCategory,
    ApprovalOpenRefusal,
    ApprovalRequest,
    ApprovalRequested,
    ApprovalResolution,
    ApprovalResolved,
    ApprovalScope,
    ApprovalStatus,
    ScopeNotOfferedError,
    categories_of,
)
from maxd.json_types import JsonObject
from maxd.providers.events import event_to_dict
from maxd.store.approval_credential import decision_credential
from maxd.store.approval_rows import (
    COLUMNS,
    LIST_QUERY,
    DecideRow,
    ListRow,
    listed_approval,
    presentation_for,
    stored_categories,
    stored_forced,
    stored_scope_offered,
)
from maxd.store.db import connect
from maxd.store.device_proof import DeviceProof
from maxd.store.policy import policy_blocks, policy_never_ask
from maxd.store.run_wake import notify_run_changed
from maxd.store.site_rules import SiteRule, add_site_rule, stored_offer


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _append(
    db: sqlite3.Connection, run_id: str, event: ApprovalRequested | ApprovalResolved, now: str
) -> None:
    data = event_to_dict(event)
    db.execute(
        "INSERT INTO run_events (run_id, type, data, created_at) VALUES (?, ?, ?, ?)",
        (run_id, data["type"], json.dumps(data), now),
    )


def expire_run_approvals(db: sqlite3.Connection, run_id: str, now: str) -> None:
    pending = cast(
        list[tuple[str]],
        db.execute(
            "UPDATE approvals SET status='expired', decided_at=?"
            " WHERE run_id=? AND status='pending' RETURNING id",
            (now, run_id),
        ).fetchall(),
    )
    for (approval_id,) in pending:
        _append(db, run_id, ApprovalResolved(approval_id, "expired"), now)


def _offer_of_json(
    tool: str, categories: tuple[ApprovalCategory, ...], target_json: str
) -> SiteRule | None:
    try:
        target: object = json.loads(target_json)
    except ValueError:
        return None
    return (
        stored_offer(tool, categories, cast(JsonObject, target))
        if isinstance(target, dict)
        else None
    )


def _offer_wire(rule: SiteRule | None) -> str | None:
    return f"{rule.scheme}://{rule.host}" if rule is not None else None


@dataclass(frozen=True, slots=True)
class ApprovalStore:
    database_path: Path

    def open(self, request: ApprovalRequest, approval_id: str | None = None) -> Approval | None:
        """The opened card, or None when no card opened (see ``try_open``)."""
        approval, _refusal = self.try_open(request, approval_id)
        return approval

    def try_open(
        self, request: ApprovalRequest, approval_id: str | None = None
    ) -> tuple[Approval | None, ApprovalOpenRefusal | None]:
        """Open one pending card, or say why none opened (task 424).

        ``approval_id`` is the id the broker already registered its
        waiter under (task 397), so the waiter exists before this
        row can be seen.
        """
        # A malformed set never becomes a card the owner could allow.
        categories = categories_of(list(request.categories), request.category)
        now = _now()
        # The broker passes the id it already registered its waiter
        # under, so the waiter exists before this row can be seen.
        key = approval_id or uuid4().hex
        with closing(connect(self.database_path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            # Either mode may ask now: an explicit Ask applies in Full
            # Auto too, so only a running run is required.
            live = db.execute(
                "SELECT conversation_id FROM runs WHERE id=? AND status='running'",
                (request.run_id,),
            ).fetchone()
            if live is None:
                return None, "not_running"
            if policy_blocks(db, categories):
                return None, "blocked"
            # Mode on after the gate's read: resolve allowed in this
            # transaction, no push/rule/grant (task 830). A forced card
            # asks in every mode and stays pending.
            mode_resolved = policy_never_ask(db) and not request.forced
            # One at a time; a denied or timed-out risky action sticks for
            # this run. The refusal names which, so the gate never reports
            # an owner decision on a card that was never shown.
            earlier = cast(
                "tuple[ApprovalStatus] | None",
                db.execute(
                    "SELECT status FROM approvals WHERE run_id=?"
                    " AND status IN ('pending','denied','expired')"
                    " ORDER BY created_at DESC, id DESC LIMIT 1",
                    (request.run_id,),
                ).fetchone(),
            )
            if earlier is not None:
                match earlier[0]:
                    case "pending":
                        return None, "already_pending"
                    case "denied":
                        return None, "earlier_denied"
                    case _:
                        return None, "earlier_expired"
            db.execute(
                "INSERT INTO approvals "
                "(id, run_id, tool, category, categories_json, summary, target_json,"
                " status, created_at, decided_at, decided_credential_kind)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    key,
                    request.run_id,
                    request.tool,
                    request.category,
                    json.dumps(list(categories)),
                    request.summary,
                    json.dumps(
                        {
                            **request.target,
                            "scope_offered": request.scope_offered,
                            "forced": request.forced,
                        }
                    ),
                    "allowed" if mode_resolved else "pending",
                    now,
                    now if mode_resolved else None,
                    "never_ask" if mode_resolved else None,
                ),
            )
            _append(
                db,
                request.run_id,
                ApprovalRequested(
                    key,
                    request.category,
                    request.summary,
                    categories=categories,
                    title_key=request.title_key,
                    title_args=request.title_args,
                    icon=request.icon,
                    details=request.details,
                    full_text=request.full_text,
                    always_allow_site=_offer_wire(
                        stored_offer(request.tool, categories, request.target)
                    ),
                    scope_offered=request.scope_offered,
                ),
                now,
            )
            if mode_resolved:
                _append(db, request.run_id, ApprovalResolved(key, "allowed"), now)
        # The card is a run event: wake the run's SSE readers now, not
        # on their fallback poll.
        notify_run_changed(self.database_path, request.run_id)
        return Approval(
            key,
            request.run_id,
            request.tool,
            request.category,
            request.summary,
            "allowed" if mode_resolved else "pending",
            now,
            now if mode_resolved else None,
            None,
            decided_credential_kind="never_ask" if mode_resolved else None,
            categories=categories,
            conversation_id=str(live[0]),
            title_key=request.title_key,
            title_args=request.title_args,
            icon=request.icon,
            details=request.details,
            full_text=request.full_text,
            always_allow_site=_offer_wire(stored_offer(request.tool, categories, request.target)),
            scope_offered=request.scope_offered,
        ), None

    def status_of(self, approval_id: str) -> ApprovalStatus | None:
        """One card's stored status, or None when the row is gone."""
        with closing(connect(self.database_path)) as db:
            row = cast(
                "tuple[ApprovalStatus] | None",
                db.execute("SELECT status FROM approvals WHERE id=?", (approval_id,)).fetchone(),
            )
        return row[0] if row is not None else None

    def list(self, statuses: Sequence[ApprovalStatus], limit: int) -> list[Approval]:
        """The newest approvals in any of these statuses first, so a limit
        drops the oldest across them all.

        Each row carries its run's conversation and schedule, so the apps
        can say which chat or scheduled job it belongs to.
        """
        wanted = list(dict.fromkeys(statuses))
        if not wanted:
            return []
        placeholders = ", ".join("?" for _ in wanted)
        with closing(connect(self.database_path)) as db:
            rows = cast(
                list[ListRow],
                db.execute(
                    LIST_QUERY.format(
                        columns=", a.".join(COLUMNS.split(", ")),
                        placeholders=placeholders,
                    ),
                    (*wanted, limit),
                ).fetchall(),
            )
        return [listed_approval(row) for row in rows]

    def decide(
        self,
        approval_id: str,
        allow: bool,
        device_id: int,
        proof: DeviceProof | None,
        always_allow_site: bool = False,
        scope: ApprovalScope = "once",
    ) -> Approval | None:
        """Decide one pending approval; plain allows are bearer-only (task 717).

        ``decision_credential`` checks the credential; it, any site-rule
        proof consumption and the decision share one BEGIN IMMEDIATE
        transaction, the row records which credential decided it, and a
        refused site rule writes nothing and raises ``DeviceProofError``.
        None when the approval is no longer pending, its run ended, or
        the device is gone.
        """
        status: ApprovalResolution = "allowed" if allow else "denied"
        now = _now()
        with closing(connect(self.database_path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if scope == "run":
                # Unoffered ``run`` refuses whole; card stays pending (task 392).
                offered = db.execute(
                    "SELECT target_json FROM approvals WHERE id=?", (approval_id,)
                ).fetchone()
                if offered is None or not stored_scope_offered(str(offered[0])):
                    raise ScopeNotOfferedError("this card did not offer a run grant")

            # The rule this decision would create, revalidated before
            # the credential check so the proof can bind to it: rule
            # creation is still a loosening and needs that proof (task 246).
            pending = cast(
                "tuple[str, ApprovalCategory, str, str] | None",
                db.execute(
                    "SELECT tool, category, categories_json, target_json FROM approvals"
                    " WHERE id=? AND status='pending'",
                    (approval_id,),
                ).fetchone(),
            )
            rule = (
                _offer_of_json(pending[0], stored_categories(pending[1], pending[2]), pending[3])
                if pending is not None and allow and always_allow_site
                else None
            )
            kind = decision_credential(db, approval_id, allow, device_id, proof, rule)
            if kind is None:
                return None
            row = cast(
                DecideRow | None,
                db.execute(
                    "UPDATE approvals SET status=?, decided_at=?, decided_by_device=?,"
                    " decided_credential_kind=?"
                    " WHERE id=? AND status='pending'"
                    f" RETURNING {COLUMNS}, target_json",
                    (status, now, device_id, kind, approval_id),
                ).fetchone(),
            )
            if row is None:
                return None
            if scope == "run":  # recorded for history; grant is not stored
                target = json.dumps({**json.loads(row[11]), "scope": "run"})
                db.execute("UPDATE approvals SET target_json=? WHERE id=?", (target, approval_id))
            if rule is not None:
                add_site_rule(db, rule, now)
            presentation = presentation_for(row[2], row[3], row[11])
            approval = Approval(
                row[0],
                row[1],
                row[2],
                row[3],
                row[5],
                row[6],
                row[7],
                row[8],
                row[9],
                decided_credential_kind=row[10],
                categories=stored_categories(row[3], row[4]),
                title_key=presentation.title_key,
                title_args=presentation.title_args,
                icon=presentation.icon,
                details=presentation.details,
                full_text=presentation.full_text,
                always_allow_site=_offer_wire(
                    _offer_of_json(row[2], stored_categories(row[3], row[4]), row[11])
                ),
                scope_offered=stored_scope_offered(row[11]),
            )
            _append(db, approval.run_id, ApprovalResolved(approval_id, status), now)
        notify_run_changed(self.database_path, approval.run_id)
        return approval

    def expire(self, approval_id: str) -> None:
        now = _now()
        with closing(connect(self.database_path)) as db, db:
            row = cast(
                tuple[str] | None,
                db.execute(
                    "UPDATE approvals SET status='expired', decided_at=?"
                    " WHERE id=? AND status='pending' RETURNING run_id",
                    (now, approval_id),
                ).fetchone(),
            )
            if row is not None:
                _append(db, row[0], ApprovalResolved(approval_id, "expired"), now)
        if row is not None:
            notify_run_changed(self.database_path, row[0])

    def expire_run(self, run_id: str) -> None:
        with closing(connect(self.database_path)) as db, db:
            expire_run_approvals(db, run_id, _now())
        notify_run_changed(self.database_path, run_id)

    def expire_category(self, category: ApprovalCategory) -> tuple[str, ...]:
        """Expire pending cards carrying ``category``; return their ids.

        A card whose stored set is unreadable expires too: a new Block
        must never leave a card the owner could still allow.
        """
        now = _now()
        expired: list[str] = []
        touched: set[str] = set()
        with closing(connect(self.database_path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            pending = cast(
                list[tuple[str, str, str, ApprovalCategory]],
                db.execute(
                    "SELECT id, run_id, categories_json, category FROM approvals"
                    " WHERE status='pending'"
                ).fetchall(),
            )
            for approval_id, run_id, categories_json, primary in pending:
                try:
                    carries = category in stored_categories(primary, categories_json)
                except ValueError:
                    carries = True
                if not carries:
                    continue
                db.execute(
                    "UPDATE approvals SET status='expired', decided_at=?"
                    " WHERE id=? AND status='pending'",
                    (now, approval_id),
                )
                _append(db, run_id, ApprovalResolved(approval_id, "expired"), now)
                expired.append(approval_id)
                touched.add(run_id)
        for run_id in touched:
            notify_run_changed(self.database_path, run_id)
        return tuple(expired)

    def decided_kind_of(self, approval_id: str) -> str | None:
        """How one card was decided, or None while pending or gone."""
        with closing(connect(self.database_path)) as db:
            row = db.execute(
                "SELECT decided_credential_kind FROM approvals WHERE id=?", (approval_id,)
            ).fetchone()
        return str(row[0]) if row is not None and row[0] is not None else None

    def earlier_unanswered(
        self, run_id: str
    ) -> Literal["earlier_denied", "earlier_expired"] | None:
        """The owner's earlier Deny or an unanswered timeout in this run.

        Sticks for the rest of the run, so Never ask (task 830) must not
        run an action around it; None when the run has neither.
        """
        with closing(connect(self.database_path)) as db:
            row = db.execute(
                "SELECT status FROM approvals WHERE run_id=? AND status IN ('denied','expired')"
                " ORDER BY created_at DESC, id DESC LIMIT 1",
                (run_id,),
            ).fetchone()
        if row is None:
            return None
        return "earlier_denied" if row[0] == "denied" else "earlier_expired"

    def resolve_pending_never_ask(self) -> tuple[tuple[str, ...], tuple[str, ...]]:
        """Resolve pending cards as the mode allows (task 830).

        Unreadable, Blocked and forced cards (they ask in every mode)
        expire instead. Returns
        (allowed ids, expired ids); no rule or grant is created.
        """
        now = _now()
        allowed: list[str] = []
        expired: list[str] = []
        touched: set[str] = set()
        with closing(connect(self.database_path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if not policy_never_ask(db):
                return (), ()
            pending = cast(
                list[tuple[str, str, str, ApprovalCategory, str]],
                db.execute(
                    "SELECT id, run_id, categories_json, category, target_json FROM approvals"
                    " WHERE status='pending'"
                ).fetchall(),
            )
            for approval_id, run_id, categories_json, primary, target_json in pending:
                try:
                    categories = stored_categories(primary, categories_json)
                except ValueError:
                    categories = ()
                ok = (
                    bool(categories)
                    and not stored_forced(target_json)
                    and not policy_blocks(db, categories)
                )
                status = "allowed" if ok else "expired"
                db.execute(
                    "UPDATE approvals SET status=?, decided_at=?,"
                    " decided_credential_kind=? WHERE id=? AND status='pending'",
                    (status, now, "never_ask" if ok else None, approval_id),
                )
                _append(db, run_id, ApprovalResolved(approval_id, status), now)
                (allowed if ok else expired).append(approval_id)
                touched.add(run_id)
        for run_id in touched:
            notify_run_changed(self.database_path, run_id)
        return tuple(allowed), tuple(expired)

    def is_running(self, run_id: str) -> bool:
        with closing(connect(self.database_path)) as db:
            return (
                db.execute(
                    "SELECT 1 FROM runs WHERE id=? AND status='running'", (run_id,)
                ).fetchone()
                is not None
            )
