"""The "always allow this site" Web rule through the decide path and the gate (task 246).

Creating a rule loosens the policy, so these run the real
``ApprovalStore.decide`` and ``ApprovalGate`` with the feature flag
patched on (security review of PR #647, finding 1): the proof binding,
the keyless-device refusal, the offer revalidation, the match limits
and the Web Block precedence. The flag ships on with the card option
(task 246); one case patches it off and keeps that path covered.
"""

import asyncio
import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from maxd.agent.tools.gate import ToolTarget
from maxd.approvals.types import Approval
from maxd.json_types import JsonObject
from maxd.store import DeviceTokenStore, connect
from maxd.store import site_rules as site_rules_module
from maxd.store.device_proof import (
    DeviceProof,
    DeviceProofError,
    canonical_proof_bytes,
    encode_base64url,
)
from maxd.store.policy import CategoryId
from maxd.store.site_rules import SiteRule, stored_offer
from support.policy_fixture import PolicyFixture
from support.waits import HANG_GUARD_SECONDS

_NEWS = ToolTarget("https://news.example/story", "navigate")
_OTHER_HOST = ToolTarget("https://other.example/story", "navigate")
_OTHER_SCHEME = ToolTarget("http://news.example/story", "navigate")
_RULE = SiteRule("https", "news.example")
_RULE_TARGET = "allowed+site_rule:https://news.example"


@pytest.fixture
def flag_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(site_rules_module, "ALWAYS_ALLOW_SITE_ENABLED", True)


def _rules(fixture: PolicyFixture) -> list[tuple[str, str, str]]:
    with closing(connect(fixture.settings.database_path)) as db:
        rows = db.execute(
            "SELECT category, scheme, host FROM permission_site_rules ORDER BY host"
        ).fetchall()
    return [(row[0], row[1], row[2]) for row in rows]


def _enroll_key(fixture: PolicyFixture, device_id: int) -> ec.EllipticCurvePrivateKey:
    private = ec.generate_private_key(ec.SECP256R1())
    der = private.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
    with sqlite3.connect(fixture.settings.database_path) as connection, connection:
        connection.execute(
            "UPDATE devices SET proof_public_key = ? WHERE id = ?",
            (encode_base64url(der), device_id),
        )
    return private


def _proof(
    fixture: PolicyFixture,
    private: ec.EllipticCurvePrivateKey,
    device_id: int,
    approval_id: str,
    new: str,
) -> DeviceProof:
    challenge = fixture.policy.create_challenge(device_id, datetime.now(UTC))
    canonical = canonical_proof_bytes(
        device_id,
        f"approval:{approval_id}",
        "pending",
        new,
        "none",
        "approval_decision",
        challenge.nonce,
    )
    signature = encode_base64url(private.sign(canonical, ec.ECDSA(hashes.SHA256())))
    return DeviceProof(device_id, challenge.challenge_id, signature)


def _local_device(fixture: PolicyFixture) -> int:
    devices = DeviceTokenStore(fixture.settings.database_path)
    device_id = devices.device_id(devices.replace_local_token("local fixture"))
    assert device_id is not None
    return device_id


async def _pending(fixture: PolicyFixture) -> Approval:
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        while not (pending := fixture.store.list(["pending"], 10)):
            await asyncio.sleep(0.01)
    [card] = pending
    return card


async def _finish(fixture: PolicyFixture, task: "asyncio.Task[object]") -> None:
    for card in fixture.store.list(["pending"], 10):
        fixture.broker.decide(card.id, False, fixture.device_id, None)
    await asyncio.wait_for(task, HANG_GUARD_SECONDS)


async def _ask_web(
    fixture: PolicyFixture, target: ToolTarget
) -> tuple[Approval, "asyncio.Task[object]"]:
    run = fixture.run("full_auto")
    task: asyncio.Task[object] = asyncio.create_task(
        fixture.gate.check(run, "browser_navigate", target)
    )
    return await _pending(fixture), task


def _web_ask_fixture(tmp_path: Path) -> PolicyFixture:
    fixture = PolicyFixture(tmp_path, HANG_GUARD_SECONDS + 30)
    fixture.set_policy("web_browsing", "ask")
    return fixture


def test_a_proved_allow_with_the_rule_proof_stores_one_exact_rule(
    tmp_path: Path, flag_on: None
) -> None:
    async def scenario() -> None:
        fixture = _web_ask_fixture(tmp_path)
        key = _enroll_key(fixture, fixture.device_id)
        card, task = await _ask_web(fixture, _NEWS)
        proof = _proof(fixture, key, fixture.device_id, card.id, _RULE_TARGET)
        assert (
            fixture.broker.decide(card.id, True, fixture.device_id, proof, None, True) is not None
        )
        assert _rules(fixture) == [("web_browsing", "https", "news.example")]
        assert (await asyncio.wait_for(task, HANG_GUARD_SECONDS)) is not None
        # The same site now passes without a card; another host or scheme still asks.
        run = fixture.run("full_auto")
        assert (await fixture.gate.check(run, "browser_navigate", _NEWS)).allowed
        assert fixture.store.list(["pending"], 10) == []
        for other in (_OTHER_HOST, _OTHER_SCHEME):
            asked, waiting = await _ask_web(fixture, other)
            assert asked.status == "pending"
            await _finish(fixture, waiting)

    asyncio.run(scenario())


def test_a_plain_allow_signature_does_not_verify_for_a_rule(tmp_path: Path, flag_on: None) -> None:
    async def scenario() -> None:
        fixture = _web_ask_fixture(tmp_path)
        key = _enroll_key(fixture, fixture.device_id)
        card, task = await _ask_web(fixture, _NEWS)
        plain = _proof(fixture, key, fixture.device_id, card.id, "allowed")
        with pytest.raises(DeviceProofError):
            fixture.broker.decide(card.id, True, fixture.device_id, plain, None, True)
        assert _rules(fixture) == []
        assert fixture.store.status_of(card.id) == "pending"
        # The same plain proof still allows the step when no rule is asked for.
        again = _proof(fixture, key, fixture.device_id, card.id, "allowed")
        assert (
            fixture.broker.decide(card.id, True, fixture.device_id, again, None, False) is not None
        )
        assert _rules(fixture) == []
        await asyncio.wait_for(task, HANG_GUARD_SECONDS)

    asyncio.run(scenario())


@pytest.mark.parametrize("local", [False, True])
def test_a_device_without_a_key_cannot_create_a_rule(
    tmp_path: Path, flag_on: None, local: bool
) -> None:
    async def scenario() -> None:
        fixture = _web_ask_fixture(tmp_path)
        device_id = _local_device(fixture) if local else fixture.device_id
        card, task = await _ask_web(fixture, _NEWS)
        with pytest.raises(DeviceProofError):
            fixture.broker.decide(card.id, True, device_id, None, None, True)
        assert _rules(fixture) == []
        assert fixture.store.status_of(card.id) == "pending"
        await _finish(fixture, task)

    asyncio.run(scenario())


def _tamper_target(fixture: PolicyFixture, approval_id: str, edit: dict[str, object]) -> None:
    with sqlite3.connect(fixture.settings.database_path) as connection, connection:
        row = connection.execute(
            "SELECT target_json FROM approvals WHERE id = ?", (approval_id,)
        ).fetchone()
        target = json.loads(row[0])
        target.update(edit)
        connection.execute(
            "UPDATE approvals SET target_json = ? WHERE id = ?", (json.dumps(target), approval_id)
        )


@pytest.mark.parametrize(
    "edit",
    [
        {"host": "other.example"},
        {"local_network": True},
        {"site_rule": {"scheme": "https", "host": "169.254.169.254"}},
        {"site_rule": {"scheme": "https", "host": "printer.local"}},
    ],
)
def test_a_forged_offer_is_ignored_and_needs_only_the_plain_proof(
    tmp_path: Path, flag_on: None, edit: dict[str, object]
) -> None:
    async def scenario() -> None:
        fixture = _web_ask_fixture(tmp_path)
        key = _enroll_key(fixture, fixture.device_id)
        card, task = await _ask_web(fixture, _NEWS)
        _tamper_target(fixture, card.id, edit)
        plain = _proof(fixture, key, fixture.device_id, card.id, "allowed")
        assert (
            fixture.broker.decide(card.id, True, fixture.device_id, plain, None, True) is not None
        )
        assert _rules(fixture) == []
        await asyncio.wait_for(task, HANG_GUARD_SECONDS)

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "target",
    [
        {"site_rule": {"scheme": "https", "host": "news.example"}, "host": "other.example"},
        {
            "site_rule": {"scheme": "https", "host": "news.example"},
            "host": "news.example",
            "local_network": True,
        },
    ],
)
def test_stored_offer_refuses_a_different_host_or_a_local_card(
    flag_on: None, target: dict[str, object]
) -> None:
    assert stored_offer("browser_navigate", ("web_browsing",), cast(JsonObject, target)) is None
    ok = {"site_rule": {"scheme": "https", "host": "news.example"}, "host": "news.example"}
    assert stored_offer("browser_navigate", ("web_browsing",), cast(JsonObject, ok)) == _RULE


@pytest.mark.parametrize(
    ("category", "target"),
    [
        ("send", ToolTarget("https://news.example/", "click", "button", "Send reply")),
        ("payment", ToolTarget("https://news.example/", "click", "button", "Pay now")),
        ("delete", ToolTarget("https://news.example/", "click", "button", "Delete account")),
    ],
)
def test_a_rule_never_answers_a_step_with_another_category(
    tmp_path: Path, flag_on: None, category: CategoryId, target: ToolTarget
) -> None:
    async def scenario() -> None:
        fixture = _web_ask_fixture(tmp_path)
        fixture.set_policy(category, "ask")
        with closing(connect(fixture.settings.database_path)) as db, db:
            db.execute(
                "INSERT INTO permission_site_rules VALUES (?, ?, ?, ?)",
                ("web_browsing", "https", "news.example", "2026-12-15T00:00:00+00:00"),
            )
        run = fixture.run("full_auto")
        task: asyncio.Task[object] = asyncio.create_task(
            fixture.gate.check(run, "browser_act", target)
        )
        card = await _pending(fixture)
        assert category in card.categories
        await _finish(fixture, task)

    asyncio.run(scenario())


def test_a_web_block_wins_over_a_stored_rule(tmp_path: Path, flag_on: None) -> None:
    async def scenario() -> None:
        fixture = _web_ask_fixture(tmp_path)
        with closing(connect(fixture.settings.database_path)) as db, db:
            db.execute(
                "INSERT INTO permission_site_rules VALUES (?, ?, ?, ?)",
                ("web_browsing", "https", "news.example", "2026-12-15T00:00:00+00:00"),
            )
        fixture.set_policy("web_browsing", "block")
        decision = await fixture.gate.check(fixture.run("full_auto"), "browser_navigate", _NEWS)
        assert not decision.allowed
        assert (
            "Blocked by permissions: web_browsing" in decision.reason
            or "Blocked" in decision.reason
        )
        assert fixture.store.list(["pending"], 10) == []

    asyncio.run(scenario())


def test_with_the_flag_off_the_rule_flag_stores_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Flag patched off: no offer on the card, ``always_allow_site`` stores no row.

    The shipped default is on (the card option ships with #674); the off
    path stays covered by patching the flag, not by shipping it off.
    """
    assert site_rules_module.ALWAYS_ALLOW_SITE_ENABLED is True
    monkeypatch.setattr(site_rules_module, "ALWAYS_ALLOW_SITE_ENABLED", False)

    async def scenario() -> None:
        assert not site_rules_module.ALWAYS_ALLOW_SITE_ENABLED
        fixture = _web_ask_fixture(tmp_path)
        key = _enroll_key(fixture, fixture.device_id)
        card, task = await _ask_web(fixture, _NEWS)
        assert card.always_allow_site is None
        plain = _proof(fixture, key, fixture.device_id, card.id, "allowed")
        assert (
            fixture.broker.decide(card.id, True, fixture.device_id, plain, None, True) is not None
        )
        assert _rules(fixture) == []
        await asyncio.wait_for(task, HANG_GUARD_SECONDS)
        # With no stored rule the same site asks again.
        again, waiting = await _ask_web(fixture, _NEWS)
        assert again.id != card.id
        await _finish(fixture, waiting)

    asyncio.run(scenario())
