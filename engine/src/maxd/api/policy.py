"""Device-authenticated permission policy routes (``docs/permissions.md``).

Both listeners mount these on the protected router, so either paired
device can read and tighten; per-run/MCP tokens and pending or revoked
devices never pass that router's device dependency. The gate enforces
the stored policy; a change to Block expires pending cards in that
category. Loosening answers 403 ``needs_device_proof`` until the
separate device-proof task lands.
"""

import re

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict

from maxd.approvals.broker import ApprovalBroker
from maxd.store.policy import (
    CATEGORIES,
    CHOICES,
    CategoryId,
    Choice,
    EffectiveResult,
    Policy,
    PolicyCorruptError,
    PolicyLooseningError,
    PolicyStore,
    StalePolicyRevisionError,
    StoredChoice,
    effective_result,
)

_STRONG_ETAG = re.compile(r'"(0|[1-9][0-9]*)"')


class EffectiveOut(BaseModel):
    """The resolved result of one choice under each approval mode."""

    ask_risky: EffectiveResult
    full_auto: EffectiveResult


class PolicyCategoryOut(BaseModel):
    """One catalog row: the stored choice and what it resolves to."""

    id: CategoryId
    choice: StoredChoice
    effective: EffectiveOut


class PolicyOut(BaseModel):
    """The whole policy at one revision, rows in catalog order."""

    revision: int
    categories: list[PolicyCategoryOut]


class PolicyPatchBody(BaseModel):
    """One complete category choice; partial or extra fields are refused."""

    model_config = ConfigDict(extra="forbid")

    # A plain string so an unknown choice answers with the wire code
    # ``unknown_choice`` instead of FastAPI's validation detail.
    choice: str


def _problem(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(
        status_code=status,
        detail={"code": code, "error": message},
        headers={"Cache-Control": "no-store"},
    )


def _out(policy: Policy, response: Response) -> PolicyOut:
    response.headers["Cache-Control"] = "no-store"
    response.headers["ETag"] = f'"{policy.revision}"'
    return PolicyOut(
        revision=policy.revision,
        categories=[
            PolicyCategoryOut(
                id=row.category,
                choice=row.choice,
                effective=EffectiveOut(
                    ask_risky=effective_result(row.category, row.choice, "ask_risky"),
                    full_auto=effective_result(row.category, row.choice, "full_auto"),
                ),
            )
            for row in policy.categories
        ],
    )


def _corrupt() -> HTTPException:
    return _problem(
        500,
        "policy_corrupt",
        "The permission policy is unreadable. Recover it on your Mac.",
    )


def _expected_revision(request: Request) -> int:
    """The revision named by a strong ``If-Match`` ETag, or the refusal."""
    header = request.headers.get("if-match")
    if header is None:
        raise _problem(428, "precondition_required", "Send If-Match with the policy ETag.")
    match = _STRONG_ETAG.fullmatch(header.strip())
    if match is None:
        # Weak tags, ``*`` and lists never satisfy the revision check.
        raise _problem(412, "stale_revision", "The permission policy has changed.")
    return int(match.group(1))


def register_policy(router: APIRouter, store: PolicyStore, broker: ApprovalBroker) -> None:
    """Mount the policy routes on the device-protected router."""

    @router.get("/v1/policy")
    def get_policy(response: Response) -> PolicyOut:
        try:
            return _out(store.read(), response)
        except PolicyCorruptError:
            raise _corrupt() from None

    @router.patch("/v1/policy/categories/{category_id}")
    def patch_policy(
        category_id: str, body: PolicyPatchBody, request: Request, response: Response
    ) -> PolicyOut:
        if request.headers.get("if-match") is None:
            raise _problem(428, "precondition_required", "Send If-Match with the policy ETag.")
        if category_id not in CATEGORIES:
            raise _problem(422, "unknown_category", "Unknown permission category.")
        category: CategoryId = next(item for item in CATEGORIES if item == category_id)
        if body.choice not in CHOICES:
            raise _problem(422, "unknown_choice", "Unknown permission choice.")
        choice: Choice = next(item for item in CHOICES if item == body.choice)
        try:
            policy = store.patch(category, choice, _expected_revision(request))
        except StalePolicyRevisionError:
            raise _problem(412, "stale_revision", "The permission policy has changed.") from None
        except PolicyLooseningError:
            raise _problem(
                403,
                "needs_device_proof",
                "Loosening permissions needs proof on this device.",
            ) from None
        except PolicyCorruptError:
            raise _corrupt() from None
        if choice == "block":
            # A new Block expires pending cards in the category and
            # wakes their waiters, which then refuse without dispatch.
            broker.expire_category(category)
        return _out(policy, response)
