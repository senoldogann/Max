"""Device-authenticated push switches (task 334).

``GET /v1/push-preferences`` lists the four switches the apps show, in
their order, each with its saved value and why it cannot move when it
cannot. ``PUT /v1/push-preferences/{kind}`` moves one switch. An approval
push cannot be turned off while an approval waits: the write answers 409
``approval_waiting`` and changes nothing.
"""

from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, StrictBool

from maxd.response_model import ResponseModel
from maxd.store.push_preferences import (
    PUSH_KINDS,
    ApprovalWaitingError,
    PushKind,
    PushLockReason,
    PushPreferenceStore,
    UnknownPushKind,
    kind_of,
)


class PushPreferenceOut(ResponseModel):
    """One switch: its saved value, and why it cannot move when it cannot."""

    kind: PushKind
    enabled: bool
    locked: PushLockReason | None


class PushPreferencesOut(ResponseModel):
    """The four switches, in the order the apps show them."""

    kinds: list[PushPreferenceOut]


class PushPreferenceBody(BaseModel):
    """A switch move: the new value and nothing else."""

    model_config = ConfigDict(extra="forbid")

    enabled: StrictBool


def _out(store: PushPreferenceStore) -> PushPreferencesOut:
    values = store.read()
    return PushPreferencesOut(
        kinds=[
            PushPreferenceOut(kind=kind, enabled=values[kind], locked=store.lock_reason(kind))
            for kind in PUSH_KINDS
        ]
    )


def register_push_preferences(router: APIRouter, database_path: Path) -> None:
    """Register the push switch routes on a protected router."""

    @router.get(
        "/v1/push-preferences",
        openapi_extra={"x-max-requires-capability": "push_preferences"},
    )
    def get_push_preferences() -> PushPreferencesOut:
        return _out(PushPreferenceStore(database_path))

    @router.put(
        "/v1/push-preferences/{kind}",
        openapi_extra={"x-max-requires-capability": "push_preferences"},
    )
    def put_push_preference(kind: str, body: PushPreferenceBody) -> PushPreferencesOut:
        store = PushPreferenceStore(database_path)
        try:
            named: PushKind = kind_of(kind)
        except UnknownPushKind:
            raise HTTPException(status_code=404, detail="unknown push kind") from None
        try:
            store.set(named, body.enabled)
        except ApprovalWaitingError:
            # The switch says so: an approval waits, so its push stays on.
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "approval_waiting",
                    "error": "An approval is waiting, so its push stays on until you answer it.",
                    "kind": named,
                },
            ) from None
        return _out(store)
