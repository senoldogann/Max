"""Per-site Web rules (task 246, item 3): "Always allow this site".

Web-only, exact scheme + host; payment/SOUL still ask, Block refuses.
"""

import asyncio
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.approvals.types import Approval
from maxd.store import site_rules
from maxd.store.db import connect
from maxd.store.device_proof import (
    DeviceProof,
    DeviceProofError,
    canonical_proof_bytes,
    encode_base64url,
)
from maxd.store.site_rules import SiteRule, add_site_rule, site_rule_for, stored_offer
from support.policy_fixture import PolicyFixture
from support.waits import HANG_GUARD_SECONDS

_WEB = ("web_browsing",)
_NAVIGATE = ToolTarget("https://example.com/", "navigate")
_RULE = SiteRule("https", "example.com")


@pytest.fixture(autouse=True)
def _enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    """Creation ships gated off until the UI slice; tests opt in."""
    monkeypatch.setattr(site_rules, "ALWAYS_ALLOW_SITE_ENABLED", True)


def test_site_rule_is_exact_scheme_and_host() -> None:
    cases = {
        "https://example.com/a?b=1": _RULE,
        "https://EXAMPLE.com.:443/": _RULE,  # case, trailing dot, default port
        "https://www.example.com/": SiteRule("https", "www.example.com"),
        "https://example.com.evil.example/": SiteRule("https", "example.com.evil.example"),
        "http://example.com/": SiteRule("http", "example.com"),
        "https://bücher.de/": SiteRule("https", "xn--bcher-kva.de"),  # punycode
        # UTS #46 non-transitional: faß.de is not fass.de.
        "https://faß.de/": SiteRule("https", "xn--fa-hia.de"),
        "https://fass.de/": SiteRule("https", "fass.de"),
    }
    for url, expected in cases.items():
        assert site_rule_for("browser_navigate", _WEB, url) == expected, url


def test_site_rule_is_never_offered_outside_web_alone() -> None:
    url = "https://example.com/"
    for categories in [("web_browsing", "payment"), ("web_browsing", "send"),
                       ("memory", "system_settings"), ()]:  # fmt: skip
        assert site_rule_for("browser_act", categories, url) is None, categories
    # Allowlist: fills, uploads, extensions, replay, fixed-endpoint
    # readers and any future tool are never offered a rule.
    for tool in ["fill_secret", "browser_upload", "browser_extension_load",
                 "browser_action_run", "web_search", "watch_video", "some_new_tool"]:  # fmt: skip
        assert site_rule_for(tool, _WEB, url) is None, tool
    assert site_rule_for("browser_navigate", _WEB, url, local_network=True) is None
    # ﬀ.com maps onto ff.com under UTS #46; ruling it would collide.
    assert site_rule_for("browser_navigate", _WEB, "https://ﬀ.com/") is None
    for bad in ["https://localhost/", "https://printer.local/", "https://intranet/",
                "https://127.0.0.1/", "https://example.com:8443/", "https://user@example.com/",
                "https://*.example.com/", "file:///etc/passwd"]:  # fmt: skip
        assert site_rule_for("browser_navigate", _WEB, bad) is None, bad
    # Local names never get a rule, on the act and fetch paths either.
    for tool in ["browser_act", "web_fetch", "browser_navigate"]:
        for bad in ["https://nas.lan/", "https://box.home/", "https://srv.corp/",
                    "https://abc.onion/", "https://printer.internal/"]:  # fmt: skip
            assert site_rule_for(tool, _WEB, bad) is None, (tool, bad)
        # A public name served from a local address is a LAN panel.
        assert site_rule_for(tool, _WEB, url, local_network=True) is None, tool


def test_stored_offer_revalidates_host_and_local_network() -> None:
    target = {"host": "example.com", "local_network": False,
              "site_rule": {"scheme": "https", "host": "example.com"}}  # fmt: skip
    assert stored_offer("browser_act", _WEB, target) == _RULE
    # The offer host must equal the host the card details showed.
    assert stored_offer("browser_act", _WEB, {**target, "host": "evil.example"}) is None
    # Decide-time revalidation must not drop the served-locally fact.
    assert stored_offer("browser_act", _WEB, {**target, "local_network": True}) is None
    assert stored_offer("web_fetch", _WEB, {**target, "local_network": True}) is None


def test_creation_is_gated_off_until_the_ui_slice(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(site_rules, "ALWAYS_ALLOW_SITE_ENABLED", False)
    assert site_rule_for("browser_navigate", _WEB, "https://example.com/") is None


async def _card(
    fixture: PolicyFixture, tool: str, target: ToolTarget
) -> tuple[Approval, "asyncio.Task[GateDecision]"]:
    task = asyncio.create_task(fixture.gate.check(fixture.run("full_auto"), tool, target))
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        while not (cards := fixture.store.list(["pending"], 10)):
            await asyncio.sleep(0.01)
    [card] = cards
    return card, task


async def _ask(
    fixture: PolicyFixture,
    tool: str,
    target: ToolTarget,
    allow: bool,
    always: bool = False,
    proof: ec.EllipticCurvePrivateKey | None = None,
) -> tuple[Approval, bool]:
    """One fresh run's card, decided; a denial sticks within a run.

    With ``proof`` the allow is signed the way the apps sign it: bound
    to the exact rule when ``always`` would create one, plain otherwise.
    """
    card, task = await _card(fixture, tool, target)
    signed = None
    if proof is not None:
        new = (
            f"allowed+site_rule:{card.always_allow_site}"
            if always and card.always_allow_site
            else "allowed"
        )
        signed = _sign(fixture, proof, card.id, new)
    decided = fixture.broker.decide(
        card.id, allow, fixture.device_id, signed, always_allow_site=always
    )
    assert decided is not None
    return card, (await task).allowed


def _enroll(fixture: PolicyFixture) -> ec.EllipticCurvePrivateKey:
    private = ec.generate_private_key(ec.SECP256R1())
    der = private.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
    with connect(fixture.settings.database_path) as connection, connection:
        connection.execute(
            "UPDATE devices SET proof_public_key = ? WHERE id = ?",
            (encode_base64url(der), fixture.device_id),
        )
    return private


def _sign(
    fixture: PolicyFixture, private: ec.EllipticCurvePrivateKey, approval_id: str, new: str
) -> DeviceProof:
    challenge = fixture.policy.create_challenge(fixture.device_id, datetime.now(UTC))
    canonical = canonical_proof_bytes(
        fixture.device_id, f"approval:{approval_id}", "pending", new, "none",
        "approval_decision", challenge.nonce,
    )  # fmt: skip
    signature = encode_base64url(private.sign(canonical, ec.ECDSA(hashes.SHA256())))
    return DeviceProof(fixture.device_id, challenge.challenge_id, signature)


def test_always_allow_this_site_answers_later_web_asks_only(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 30)
        fixture.set_policy("web_browsing", "ask")
        fixture.set_policy("payment", "ask")
        revision = fixture.policy.read().revision

        _, allowed = await _ask(fixture, "browser_navigate", _NAVIGATE, False, always=True)
        assert not allowed and fixture.policy.site_rules() == ()
        soul = ToolTarget("", "memory_write", name="soul")
        _, allowed = await _ask(fixture, "memory_write", soul, True, always=True)
        assert allowed and fixture.policy.site_rules() == ()

        # Rule creation is a loosening: a keyless device cannot create
        # one, and the refusal decides nothing.
        card, task = await _card(fixture, "browser_navigate", _NAVIGATE)
        assert card.always_allow_site == "https://example.com"
        with pytest.raises(DeviceProofError):
            fixture.broker.decide(card.id, True, fixture.device_id, None, always_allow_site=True)
        assert fixture.policy.site_rules() == ()
        assert fixture.store.list(["pending"], 10)[0].id == card.id
        private = _enroll(fixture)
        # A plain-Allow signature does not verify for rule creation.
        plain = _sign(fixture, private, card.id, "allowed")
        with pytest.raises(DeviceProofError):
            fixture.broker.decide(card.id, True, fixture.device_id, plain, always_allow_site=True)
        assert fixture.policy.site_rules() == ()
        bound = _sign(fixture, private, card.id, "allowed+site_rule:https://example.com")
        decided = fixture.broker.decide(
            card.id, True, fixture.device_id, bound, always_allow_site=True
        )
        assert decided is not None and (await task).allowed
        assert card.categories == _WEB
        assert fixture.policy.site_rules() == (_RULE,)
        assert fixture.policy.read().revision == revision + 1
        with connect(fixture.settings.database_path) as connection:
            assert not add_site_rule(connection, _RULE, "2026-12-15T00:00:00+00:00")
            connection.commit()
            with pytest.raises(sqlite3.IntegrityError):
                connection.execute(
                    "INSERT INTO permission_site_rules VALUES ('payment','https','x.example','now')"
                )
        assert fixture.policy.read().revision == revision + 1

        run = fixture.run("full_auto")
        assert (await fixture.gate.check(run, "browser_navigate", _NAVIGATE)).allowed
        assert fixture.store.list(["pending"], 10) == []

        for url in ["https://www.example.com/", "http://example.com/"]:
            _, allowed = await _ask(fixture, "browser_navigate", ToolTarget(url, "navigate"), False)
            assert not allowed

        pay = ToolTarget("https://example.com/checkout", "click", "button", "Pay now")
        card, allowed = await _ask(fixture, "browser_act", pay, True, always=True, proof=private)
        assert allowed and "payment" in card.categories
        assert fixture.policy.site_rules() == (_RULE,)

        fixture.set_policy("web_browsing", "block")
        refused = await fixture.gate.check(run, "browser_navigate", _NAVIGATE)
        assert not refused.allowed
        assert "Blocked by permissions: web_browsing" in refused.reason

        # Removing the rule makes it ask again (Block -> Ask set directly).
        with connect(fixture.settings.database_path) as connection:
            connection.execute("UPDATE permission_policy SET web_browsing = 'ask' WHERE id = 1")
            connection.commit()
        removed = fixture.policy.remove_site_rule(_RULE, fixture.policy.read().revision)
        assert removed is not None and removed.site_rules == ()
        _, allowed = await _ask(fixture, "browser_navigate", _NAVIGATE, True, proof=private)
        assert allowed and fixture.policy.site_rules() == ()

    asyncio.run(scenario())


def test_ruled_name_served_locally_loads_then_asks(tmp_path: Path) -> None:
    """DNS residual (t3 msg 5606): navigate loads under the rule before
    served-from is knowable; the next local look/act asks, unmatched."""

    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 30)
        fixture.set_policy("web_browsing", "ask")
        fixture.set_policy("system_settings", "ask")
        with connect(fixture.settings.database_path) as connection:
            assert add_site_rule(connection, _RULE, "2026-12-15T00:00:00+00:00")
            connection.commit()
        run = fixture.run("full_auto")
        assert (await fixture.gate.check(run, "browser_navigate", _NAVIGATE)).allowed
        assert fixture.store.list(["pending"], 10) == []
        look = ToolTarget("https://example.com/", "look", local_network=True)
        card, allowed = await _ask(fixture, "browser_look", look, False)
        assert not allowed and card.always_allow_site is None
        assert card.categories == ("web_browsing", "system_settings")
        act = ToolTarget("https://example.com/", "click", "button", "Open", local_network=True)
        card, allowed = await _ask(fixture, "browser_act", act, False)
        assert not allowed and card.always_allow_site is None

    asyncio.run(scenario())
