"""The policy routes: device-only reads, tightening-only writes, ETags."""

import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast

import httpx
from fastapi.testclient import TestClient

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.api import create_app
from maxd.api.auth import API_VERSION
from maxd.settings import Settings
from maxd.store import DeviceTokenStore


def _client(tmp_path: Path) -> tuple[httpx.Client, Settings, dict[str, str]]:
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, None)
    token = DeviceTokenStore(settings.database_path).create_device_token("fixture")
    return (
        cast(httpx.Client, TestClient(app)),
        settings,
        {"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {token}"},
    )


def test_get_policy_returns_the_catalog_with_a_strong_etag(tmp_path: Path) -> None:
    client, _, headers = _client(tmp_path)
    with client:
        response = client.get("/v1/policy", headers=headers)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["etag"] == '"1"'
    body = response.json()
    assert body["revision"] == 1
    assert [row["id"] for row in body["categories"]] == [
        "web_browsing",
        "desktop_control",
        "memory",
        "payment",
        "send",
        "delete",
        "system_settings",
        "run_commands",
    ]
    assert {row["choice"] for row in body["categories"]} == {"inherit"}
    by_id = {row["id"]: row for row in body["categories"]}
    assert by_id["payment"]["effective"] == {"ask_risky": "ask", "full_auto": "allow"}
    assert by_id["web_browsing"]["effective"] == {"ask_risky": "allow", "full_auto": "allow"}
    assert by_id["run_commands"]["effective"] == {"ask_risky": "ask", "full_auto": "allow"}


def test_patch_tightens_run_commands_and_refuses_to_loosen_it(tmp_path: Path) -> None:
    """Task 320: the new category is a full policy row on the wire."""
    client, _, headers = _client(tmp_path)
    with client:
        asked = client.patch(
            "/v1/policy/categories/run_commands",
            json={"choice": "ask"},
            headers={**headers, "If-Match": '"1"'},
        )
        assert asked.status_code == 200
        row = next(r for r in asked.json()["categories"] if r["id"] == "run_commands")
        assert row == {
            "id": "run_commands",
            "choice": "ask",
            "effective": {"ask_risky": "ask", "full_auto": "ask"},
        }
        loosened = client.patch(
            "/v1/policy/categories/run_commands",
            json={"choice": "allow"},
            headers={**headers, "If-Match": '"2"'},
        )
        assert loosened.status_code == 403


def test_patch_tightens_and_bumps_the_revision(tmp_path: Path) -> None:
    client, _, headers = _client(tmp_path)
    with client:
        patched = client.patch(
            "/v1/policy/categories/send",
            json={"choice": "block"},
            headers={**headers, "If-Match": '"1"'},
        )
        assert patched.status_code == 200
        assert patched.headers["cache-control"] == "no-store"
        assert patched.headers["etag"] == '"2"'
        assert patched.json()["revision"] == 2
        row = next(r for r in patched.json()["categories"] if r["id"] == "send")
        assert row == {
            "id": "send",
            "choice": "block",
            "effective": {"ask_risky": "block", "full_auto": "block"},
        }
        reread = client.get("/v1/policy", headers=headers)
        assert reread.headers["etag"] == '"2"'


def test_patch_requires_if_match_and_rejects_stale_revisions(tmp_path: Path) -> None:
    client, _, headers = _client(tmp_path)
    path = "/v1/policy/categories/memory"
    with client:
        missing = client.patch(path, json={"choice": "ask"}, headers=headers)
        assert missing.status_code == 428
        assert missing.json()["detail"]["code"] == "precondition_required"
        for stale in ('"99"', 'W/"1"', "*", "1", '"01"'):
            refused = client.patch(
                path, json={"choice": "ask"}, headers={**headers, "If-Match": stale}
            )
            assert refused.status_code == 412, stale
            assert refused.json()["detail"]["code"] == "stale_revision"
        # Nothing was written by the refused attempts.
        assert client.get("/v1/policy", headers=headers).json()["revision"] == 1


def test_patch_rejects_unknown_category_and_choice(tmp_path: Path) -> None:
    client, _, headers = _client(tmp_path)
    with client:
        unknown_id = client.patch(
            "/v1/policy/categories/files",
            json={"choice": "block"},
            headers={**headers, "If-Match": '"1"'},
        )
        assert unknown_id.status_code == 422
        assert unknown_id.json()["detail"]["code"] == "unknown_category"
        unknown_choice = client.patch(
            "/v1/policy/categories/memory",
            json={"choice": "sometimes"},
            headers={**headers, "If-Match": '"1"'},
        )
        assert unknown_choice.status_code == 422
        assert unknown_choice.json()["detail"]["code"] == "unknown_choice"
        extra = client.patch(
            "/v1/policy/categories/memory",
            json={"choice": "ask", "payment": "allow"},
            headers={**headers, "If-Match": '"1"'},
        )
        assert extra.status_code == 422
        assert client.get("/v1/policy", headers=headers).json()["revision"] == 1


def test_loosening_needs_device_proof_and_writes_nothing(tmp_path: Path) -> None:
    client, _, headers = _client(tmp_path)
    with client:
        tightened = client.patch(
            "/v1/policy/categories/payment",
            json={"choice": "ask"},
            headers={**headers, "If-Match": '"1"'},
        )
        assert tightened.status_code == 200
        # Ask -> Inherit would free Full Auto, so it is a loosening.
        for choice in ("inherit", "allow"):
            refused = client.patch(
                "/v1/policy/categories/payment",
                json={"choice": choice},
                headers={**headers, "If-Match": '"2"'},
            )
            assert refused.status_code == 403, choice
            assert refused.json()["detail"]["code"] == "needs_device_proof"
        # Inherit -> Allow loosens Ask Risky for delete.
        refused = client.patch(
            "/v1/policy/categories/delete",
            json={"choice": "allow"},
            headers={**headers, "If-Match": '"2"'},
        )
        assert refused.status_code == 403
        body = client.get("/v1/policy", headers=headers).json()
        assert body["revision"] == 2
        by_id = {row["id"]: row["choice"] for row in body["categories"]}
        assert by_id["payment"] == "ask"
        assert by_id["delete"] == "inherit"


def test_run_pending_and_revoked_credentials_never_reach_the_routes(
    tmp_path: Path,
) -> None:
    client, settings, headers = _client(tmp_path)
    store = DeviceTokenStore(settings.database_path)
    run_token = RunTokens().mint(
        RunContext("fixture", "full_auto", None, "fixture-chat", ConversationTaint(False))
    )
    _, pending_token = store.create_pending(
        "Phone", None, datetime.now(UTC), approval_seconds=600, proof_public_key=None
    )
    revoked_token = store.create_device_token("gone")
    with sqlite3.connect(settings.database_path) as connection, connection:
        connection.execute(
            "UPDATE devices SET revoked_at = ? WHERE name = 'gone'",
            ((datetime.now(UTC) - timedelta(minutes=1)).isoformat(),),
        )
    cases = [
        (run_token, 401),
        (pending_token, 403),
        (revoked_token, 401),
    ]
    with client:
        assert client.get("/v1/policy").status_code == 401
        for token, expected in cases:
            auth = {"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {token}"}
            assert client.get("/v1/policy", headers=auth).status_code == expected
            patched = client.patch(
                "/v1/policy/categories/send",
                json={"choice": "block"},
                headers={**auth, "If-Match": '"1"'},
            )
            assert patched.status_code == expected
        # The real device still sees the untouched policy.
        assert client.get("/v1/policy", headers=headers).json()["revision"] == 1


def test_a_corrupt_policy_is_reported_as_invalid_and_blocked(tmp_path: Path) -> None:
    client, settings, headers = _client(tmp_path)
    with sqlite3.connect(settings.database_path) as connection, connection:
        connection.execute("PRAGMA ignore_check_constraints = ON")
        connection.execute("UPDATE permission_policy SET \"send\" = 'sometimes' WHERE id = 1")
    with client:
        response = client.get("/v1/policy", headers=headers)
        assert response.status_code == 200
        assert "sometimes" not in response.text
        row = next(r for r in response.json()["categories"] if r["id"] == "send")
        assert row == {
            "id": "send",
            "choice": "invalid",
            "effective": {"ask_risky": "block", "full_auto": "block"},
        }
        # Anything weaker than Block would loosen the corrupt row.
        refused = client.patch(
            "/v1/policy/categories/send",
            json={"choice": "ask"},
            headers={**headers, "If-Match": '"1"'},
        )
        assert refused.status_code == 403
        assert refused.json()["detail"]["code"] == "needs_device_proof"
        # Writing Block repairs it without loosening.
        repaired = client.patch(
            "/v1/policy/categories/send",
            json={"choice": "block"},
            headers={**headers, "If-Match": '"1"'},
        )
        assert repaired.status_code == 200
        assert repaired.headers["etag"] == '"2"'


def _seed_site_rule(settings: Settings, host: str = "example.com") -> None:
    """One stored rule, as a card decision would have written it."""
    with sqlite3.connect(settings.database_path) as connection, connection:
        connection.execute(
            "INSERT INTO permission_site_rules VALUES ('web_browsing', 'https',"
            " ?, '2026-12-15T00:00:00+00:00')",
            (host,),
        )
        connection.execute("UPDATE permission_policy SET revision = 2 WHERE id = 1")


def test_policy_lists_site_rules_and_delete_removes_one(tmp_path: Path) -> None:
    """Task 246: the Permissions surface reads and removes site rules."""
    client, settings, headers = _client(tmp_path)
    with client:
        assert client.get("/v1/policy", headers=headers).json()["site_rules"] == []
        _seed_site_rule(settings)
        listed = client.get("/v1/policy", headers=headers)
        assert listed.headers["etag"] == '"2"'
        assert listed.json()["site_rules"] == [{"scheme": "https", "host": "example.com"}]
        path = "/v1/policy/site-rules/https/example.com"
        removed = client.delete(path, headers={**headers, "If-Match": '"2"'})
        assert removed.status_code == 200
        assert removed.headers["etag"] == '"3"'
        assert removed.json()["revision"] == 3
        assert removed.json()["site_rules"] == []
        assert client.get("/v1/policy", headers=headers).json()["site_rules"] == []


def test_delete_site_rule_requires_current_revision_and_a_stored_rule(
    tmp_path: Path,
) -> None:
    client, settings, headers = _client(tmp_path)
    path = "/v1/policy/site-rules/https/example.com"
    with client:
        client.get("/v1/policy", headers=headers)
        _seed_site_rule(settings)
        missing = client.delete(path, headers=headers)
        assert missing.status_code == 428
        assert missing.json()["detail"]["code"] == "precondition_required"
        stale = client.delete(path, headers={**headers, "If-Match": '"1"'})
        assert stale.status_code == 412
        assert stale.json()["detail"]["code"] == "stale_revision"
        weak = client.delete(path, headers={**headers, "If-Match": 'W/"2"'})
        assert weak.status_code == 412
        for unknown in ("/v1/policy/site-rules/https/other.example", path + ".evil.example"):
            refused = client.delete(unknown, headers={**headers, "If-Match": '"2"'})
            assert refused.status_code == 404, unknown
            assert refused.json()["detail"]["code"] == "unknown_site_rule"
        ftp = "/v1/policy/site-rules/ftp/example.com"
        invalid = client.delete(ftp, headers={**headers, "If-Match": '"2"'})
        assert invalid.status_code == 404
        # Nothing was removed by the refused attempts.
        body = client.get("/v1/policy", headers=headers).json()
        assert body["revision"] == 2
        assert body["site_rules"] == [{"scheme": "https", "host": "example.com"}]


def test_delete_removes_a_rule_stored_in_another_case(tmp_path: Path) -> None:
    """Review: the list normalises a stored row, so removal matches it."""
    client, settings, headers = _client(tmp_path)
    with client:
        client.get("/v1/policy", headers=headers)
        _seed_site_rule(settings, host="EXAMPLE.com")
        listed = client.get("/v1/policy", headers=headers)
        assert listed.json()["site_rules"] == [{"scheme": "https", "host": "example.com"}]
        path = "/v1/policy/site-rules/https/example.com"
        removed = client.delete(path, headers={**headers, "If-Match": '"2"'})
        assert removed.status_code == 200 and removed.json()["site_rules"] == []


def test_never_ask_defaults_off_and_repeating_it_is_a_no_op(tmp_path: Path) -> None:
    """Task 830 slice 2: the wire field, and no revision bump on a repeat."""
    client, _, headers = _client(tmp_path)
    with client:
        body = client.get("/v1/policy", headers=headers).json()
        assert body.get("never_ask", False) is False
        repeated = client.patch(
            "/v1/policy/never-ask", json={"enabled": False}, headers={**headers, "If-Match": '"1"'}
        )
        assert repeated.status_code == 200
        assert repeated.json()["revision"] == 1
        assert repeated.json().get("never_ask", False) is False


def test_never_ask_on_needs_proof_and_strict_body(tmp_path: Path) -> None:
    """Task 830: on is a loosening; the body never coerces or takes extras."""
    client, _, headers = _client(tmp_path)
    with client:
        missing = client.patch("/v1/policy/never-ask", json={"enabled": True}, headers=headers)
        assert missing.status_code == 428
        stale = client.patch(
            "/v1/policy/never-ask", json={"enabled": True}, headers={**headers, "If-Match": '"9"'}
        )
        assert stale.status_code == 412
        unproved = client.patch(
            "/v1/policy/never-ask", json={"enabled": True}, headers={**headers, "If-Match": '"1"'}
        )
        assert unproved.status_code == 403
        assert unproved.json()["detail"]["code"] == "needs_device_proof"
        for bad in ({"enabled": "true"}, {"enabled": 1}, {"enabled": True, "extra": 1}):
            refused = client.patch(
                "/v1/policy/never-ask", json=bad, headers={**headers, "If-Match": '"1"'}
            )
            assert refused.status_code == 422, bad
        assert client.get("/v1/policy", headers=headers).json().get("never_ask", False) is False


def test_never_ask_on_with_proof_then_off_without(tmp_path: Path) -> None:
    """Task 830: one signed proof turns it on; off is instant tightening,
    and the stored category choices are untouched either way."""
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

    from maxd.store.device_proof import canonical_proof_bytes, encode_base64url

    client, settings, headers = _client(tmp_path)
    private = ec.generate_private_key(ec.SECP256R1())
    der = private.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
    with client:
        client.get("/v1/policy", headers=headers)
        with sqlite3.connect(settings.database_path) as connection, connection:
            device_id = connection.execute("SELECT id FROM devices").fetchone()[0]
            connection.execute(
                "UPDATE devices SET proof_public_key = ? WHERE id = ?",
                (encode_base64url(der), device_id),
            )
        challenge = client.post("/v1/policy/challenges", headers=headers).json()
        canonical = canonical_proof_bytes(
            device_id, "policy:never_ask", "off", "on", "1", "policy", challenge["nonce"]
        )
        proof = {
            "challenge_id": challenge["challenge_id"],
            "signature": encode_base64url(private.sign(canonical, ec.ECDSA(hashes.SHA256()))),
        }
        turned_on = client.patch(
            "/v1/policy/never-ask",
            json={"enabled": True, "proof": proof},
            headers={**headers, "If-Match": '"1"'},
        )
        assert turned_on.status_code == 200, turned_on.text
        assert turned_on.json()["never_ask"] is True
        assert turned_on.json()["revision"] == 2
        assert {row["choice"] for row in turned_on.json()["categories"]} == {"inherit"}
        turned_off = client.patch(
            "/v1/policy/never-ask", json={"enabled": False}, headers={**headers, "If-Match": '"2"'}
        )
        assert turned_off.status_code == 200
        assert turned_off.json().get("never_ask", False) is False
        assert turned_off.json()["revision"] == 3
