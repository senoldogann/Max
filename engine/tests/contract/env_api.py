"""Device-API calls for the contract harness, proofs included."""

from __future__ import annotations

from typing import cast

import httpx
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec

from contract.doubles import Credentials
from maxd.agent.tools.registry import JsonObject
from maxd.approvals.broker import ApprovalBroker
from maxd.schedules.models import ApprovalMode
from maxd.settings import Settings
from maxd.store.device_proof import (
    DeviceProof,
    canonical_policy_bytes,
    canonical_proof_bytes,
    encode_base64url,
)
from maxd.store.policy import CategoryId, Choice
from support.approval_fixture import sign_decision


class ApiMixin:
    """The paired-device API surface of a contract environment."""

    client: httpx.AsyncClient | None
    credentials: Credentials
    broker: ApprovalBroker
    settings: Settings

    def headers(self, credentials: Credentials) -> dict[str, str]:
        return {"X-Max-API": "3", "Authorization": f"Bearer {credentials.token}"}

    async def api(
        self,
        method: str,
        path: str,
        body: JsonObject | None,
        extra: dict[str, str],
        credentials: Credentials,
    ) -> httpx.Response:
        assert self.client is not None, "open the env first"
        return await self.client.request(
            method, path, json=body, headers={**self.headers(credentials), **extra}
        )

    async def policy_json(self) -> dict[str, object]:
        response = await self.api("GET", "/v1/policy", None, {}, self.credentials)
        assert response.status_code == 200, response.text
        return cast(dict[str, object], response.json())

    async def choices(self) -> dict[CategoryId, Choice]:
        rows = cast(list[dict[str, str]], (await self.policy_json())["categories"])
        return {cast(CategoryId, row["id"]): cast(Choice, row["choice"]) for row in rows}

    async def set_choice(self, category: CategoryId, choice: Choice) -> None:
        """Set one choice through the API, proving a loosening."""
        await self.patch_choice(category, choice, self.credentials)

    async def patch_choice(
        self, category: CategoryId, choice: Choice, credentials: Credentials
    ) -> None:
        policy = await self.policy_json()
        revision = cast(int, policy["revision"])
        rows = cast(list[dict[str, str]], policy["categories"])
        old = cast(Choice, next(row["choice"] for row in rows if row["id"] == category))
        path = f"/v1/policy/categories/{category}"
        body: JsonObject = {"choice": choice}
        response = await self.api("PATCH", path, body, {"If-Match": f'"{revision}"'}, credentials)
        if response.status_code == 403:
            proof = await self._proof(credentials, category, old, choice, revision)
            body = {"choice": choice, "proof": cast(JsonObject, proof)}
            response = await self.api(
                "PATCH", path, body, {"If-Match": f'"{revision}"'}, credentials
            )
        assert response.status_code == 200, (category, choice, response.text)

    async def _proof(
        self,
        credentials: Credentials,
        category: CategoryId,
        old: Choice,
        new: Choice,
        revision: int,
    ) -> dict[str, str]:
        challenge = await self.api("POST", "/v1/policy/challenges", None, {}, credentials)
        assert challenge.status_code == 201, challenge.text
        payload = cast(dict[str, str], challenge.json())
        canonical = canonical_policy_bytes(
            credentials.device_id, category, old, new, revision, payload["nonce"]
        )
        signature = credentials.private.sign(canonical, ec.ECDSA(hashes.SHA256()))
        return {"challenge_id": payload["challenge_id"], "signature": encode_base64url(signature)}

    async def set_mode(self, conversation_id: str, mode: ApprovalMode) -> None:
        """Change a conversation's mode through the API, proving Full Auto."""
        path = f"/v1/conversations/{conversation_id}"
        body: JsonObject = {"approval_mode": mode}
        response = await self.api("PATCH", path, body, {}, self.credentials)
        if response.status_code == 403:
            current = await self.api("GET", path, None, {}, self.credentials)
            old = cast(dict[str, object], current.json())["approval_mode"]
            challenge = await self.api("POST", "/v1/policy/challenges", None, {}, self.credentials)
            assert challenge.status_code == 201, challenge.text
            payload = cast(dict[str, str], challenge.json())
            canonical = canonical_proof_bytes(
                self.credentials.device_id,
                f"conversation:{conversation_id}",
                str(old),
                mode,
                "none",
                "conversation_mode",
                payload["nonce"],
            )
            signature = self.credentials.private.sign(canonical, ec.ECDSA(hashes.SHA256()))
            proof: JsonObject = {
                "challenge_id": payload["challenge_id"],
                "signature": encode_base64url(signature),
            }
            body = {"approval_mode": mode, "proof": proof}
            response = await self.api("PATCH", path, body, {}, self.credentials)
        assert response.status_code == 200, response.text
        assert cast(dict[str, object], response.json())["approval_mode"] == mode

    async def decide(self, approval_id: str, allow: bool) -> None:
        """Decide a card as the paired device, proving an Allow.

        The device has a proof key enrolled (policy loosening needs
        it), so an Allow decision must carry a device proof too.
        """
        assert self.client is not None, "open the env first"
        proof = None
        if allow:
            challenge = await self.api("POST", "/v1/policy/challenges", None, {}, self.credentials)
            assert challenge.status_code == 201, challenge.text
            signed = sign_decision(
                self.credentials.private,
                self.credentials.device_id,
                approval_id,
                cast(dict[str, str], challenge.json()),
            )
            proof = DeviceProof(
                self.credentials.device_id, signed["challenge_id"], signed["signature"]
            )
        decided = self.broker.decide(approval_id, allow, self.credentials.device_id, proof)
        assert decided is not None, approval_id
