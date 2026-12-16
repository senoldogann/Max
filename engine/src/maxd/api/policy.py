"""Device-authenticated permission policy routes (``docs/permissions.md``).

Both listeners mount these on the protected router, so either paired
device can read and tighten; per-run/MCP tokens and pending or revoked
devices never pass that router's device dependency. The gate enforces
the stored policy; a change to Block expires pending cards in that
category. Loosening needs a device proof (``docs/device-proof.md``):
a fresh challenge, signed over the exact diff, revision and purpose.
"""

import logging
import re
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StrictBool

from maxd.api.auth import require_device_token
from maxd.approvals.broker import ApprovalBroker
from maxd.response_model import ResponseModel
from maxd.schedules.models import ProofBody
from maxd.store.policy import (
    CATEGORIES,
    CHOICES,
    CategoryId,
    Choice,
    EffectiveResult,
    Policy,
    PolicyChallengeLimitError,
    PolicyCorruptError,
    PolicyLooseningError,
    PolicyProof,
    PolicyProofError,
    PolicyStore,
    StalePolicyRevisionError,
    StoredChoice,
    effective_result,
)
from maxd.store.site_rules import normalize_site

_LOG = logging.getLogger(__name__)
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


class SiteRuleOut(BaseModel):
    """One stored per-site Web rule (task 246): exact scheme and host."""

    scheme: str
    host: str


class PolicyOut(ResponseModel):
    """The whole policy at one revision, rows in catalog order."""

    revision: int
    categories: list[PolicyCategoryOut]
    # Additive optional (API stays 3): empty when absent in older apps.
    site_rules: list[SiteRuleOut] = Field(default_factory=list)
    # Never ask mode (task 830), additive and omitted while off: a new
    # app decoding an older engine's reply (or this engine's off reply)
    # reads absent as false, and the per-category effective results
    # keep reporting the stored choices without the override.
    never_ask: bool = Field(default=False, exclude_if=lambda value: not value)


class PolicyPatchBody(BaseModel):
    """One complete category choice; partial or extra fields are refused."""

    model_config = ConfigDict(extra="forbid")

    # A plain string so an unknown choice answers with the wire code
    # ``unknown_choice`` instead of FastAPI's validation detail.
    choice: str
    proof: ProofBody | None = None


class NeverAskPatchBody(BaseModel):
    """The Never ask switch (task 830); extra fields are refused and a
    non-boolean ``enabled`` never coerces. ``proof`` rides beside it
    only when turning the mode on, like a category loosening."""

    model_config = ConfigDict(extra="forbid")

    enabled: StrictBool
    proof: ProofBody | None = None


class ChallengeOut(BaseModel):
    """A single-use loosening challenge, bound to the calling device."""

    challenge_id: str
    nonce: str
    expires_at: AwareDatetime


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
        site_rules=[SiteRuleOut(scheme=rule.scheme, host=rule.host) for rule in policy.site_rules],
        never_ask=policy.never_ask,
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


def _apply_patch(
    store: PolicyStore,
    broker: ApprovalBroker,
    category: CategoryId,
    choice: Choice,
    expected: int,
    proof: ProofBody | None,
    device_id: int,
) -> Policy:
    """Apply one category change, verifying a device proof when it loosens."""
    try:
        policy = store.patch(category, choice, expected)
    except StalePolicyRevisionError:
        raise _problem(412, "stale_revision", "The permission policy has changed.") from None
    except PolicyLooseningError:
        if proof is None:
            raise _problem(
                403,
                "needs_device_proof",
                "Loosening permissions needs proof on this device.",
            ) from None
        try:
            policy = store.patch_with_proof(
                category,
                choice,
                expected,
                PolicyProof(device_id, proof.challenge_id, proof.signature),
            )
        except StalePolicyRevisionError:
            raise _problem(412, "stale_revision", "The permission policy has changed.") from None
        except PolicyProofError as error:
            # Every proof failure answers the same 403; the reason goes
            # only to the structured log, never to the client.
            _LOG.info("policy_proof_rejected", extra={"reason": str(error)})
            raise _problem(
                403,
                "needs_device_proof",
                "Loosening permissions needs proof on this device.",
            ) from None
        except PolicyCorruptError:
            raise _corrupt() from None
    except PolicyCorruptError:
        raise _corrupt() from None
    if choice == "block":
        # A new Block expires pending cards in the category and wakes
        # their waiters, which then refuse without dispatch.
        broker.expire_category(category)
    return policy


def register_policy(router: APIRouter, store: PolicyStore, broker: ApprovalBroker) -> None:
    """Mount the policy routes on the device-protected router."""

    @router.get("/v1/policy")
    def get_policy(response: Response) -> PolicyOut:
        try:
            return _out(store.read(), response)
        except PolicyCorruptError:
            raise _corrupt() from None

    @router.post("/v1/policy/challenges", status_code=201)
    def create_challenge(
        device_id: Annotated[int, Depends(require_device_token)],
        response: Response,
    ) -> ChallengeOut:
        try:
            challenge = store.create_challenge(device_id, datetime.now(UTC))
        except PolicyChallengeLimitError:
            raise _problem(
                429,
                "too_many_challenges",
                "Too many pending challenges for this device.",
            ) from None
        response.headers["Cache-Control"] = "no-store"
        return ChallengeOut(
            challenge_id=challenge.challenge_id,
            nonce=challenge.nonce,
            expires_at=challenge.expires_at,
        )

    @router.patch("/v1/policy/categories/{category_id}")
    def patch_policy(
        category_id: str,
        body: PolicyPatchBody,
        request: Request,
        response: Response,
        device_id: Annotated[int, Depends(require_device_token)],
    ) -> PolicyOut:
        if request.headers.get("if-match") is None:
            raise _problem(428, "precondition_required", "Send If-Match with the policy ETag.")
        if category_id not in CATEGORIES:
            raise _problem(422, "unknown_category", "Unknown permission category.")
        category: CategoryId = next(item for item in CATEGORIES if item == category_id)
        if body.choice not in CHOICES:
            raise _problem(422, "unknown_choice", "Unknown permission choice.")
        choice: Choice = next(item for item in CHOICES if item == body.choice)
        policy = _apply_patch(
            store,
            broker,
            category,
            choice,
            _expected_revision(request),
            body.proof,
            device_id,
        )
        return _out(policy, response)

    @router.patch(
        "/v1/policy/never-ask",
        openapi_extra={"x-max-requires-capability": "never_ask"},
    )
    def patch_never_ask(
        body: NeverAskPatchBody,
        request: Request,
        response: Response,
        device_id: Annotated[int, Depends(require_device_token)],
    ) -> PolicyOut:
        """Move the Never ask switch (task 830). On needs the device
        proof a loosening takes and resolves every pending card as
        allowed; off is tightening and instant."""
        if request.headers.get("if-match") is None:
            raise _problem(428, "precondition_required", "Send If-Match with the policy ETag.")
        proof = (
            PolicyProof(device_id, body.proof.challenge_id, body.proof.signature)
            if body.proof is not None
            else None
        )
        try:
            policy = store.set_never_ask(body.enabled, _expected_revision(request), proof)
        except StalePolicyRevisionError:
            raise _problem(412, "stale_revision", "The permission policy has changed.") from None
        except PolicyLooseningError:
            raise _problem(
                403,
                "needs_device_proof",
                "Loosening permissions needs proof on this device.",
            ) from None
        except PolicyProofError as error:
            _LOG.info("policy_proof_rejected", extra={"reason": str(error)})
            raise _problem(
                403,
                "needs_device_proof",
                "Loosening permissions needs proof on this device.",
            ) from None
        except PolicyCorruptError:
            raise _corrupt() from None
        if policy.never_ask:
            broker.resolve_never_ask()
        # Who moved the switch stays answerable from the log, naming
        # the device (task 830).
        _LOG.info(
            "policy_never_ask_changed",
            extra={
                "enabled": policy.never_ask,
                "device_id": device_id,
                "revision": policy.revision,
            },
        )
        return _out(policy, response)

    @router.delete("/v1/policy/site-rules/{scheme}/{host}")
    def delete_site_rule(scheme: str, host: str, request: Request, response: Response) -> PolicyOut:
        """Remove one per-site rule; tightening, so no proof is needed.
        ``If-Match`` must match, like a category PATCH."""
        if request.headers.get("if-match") is None:
            raise _problem(428, "precondition_required", "Send If-Match with the policy ETag.")
        rule = normalize_site(scheme, host)
        if rule is None:
            raise _problem(404, "unknown_site_rule", "No such site rule.")
        try:
            policy = store.remove_site_rule(rule, _expected_revision(request))
        except StalePolicyRevisionError:
            raise _problem(412, "stale_revision", "The permission policy has changed.") from None
        except PolicyCorruptError:
            raise _corrupt() from None
        if policy is None:
            raise _problem(404, "unknown_site_rule", "No such site rule.")
        return _out(policy, response)
