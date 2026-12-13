"""Migration 20 (task 308, vault 3): the vault_entries table holds metadata only.

A fresh database carries the table with the CHECKs the lead reviewed:
only passwords carry a host, in canonical form; a card's four-digit
last4 and known brand; a unique random keychain account per row; and
one password login per host. Values never live here — only the opaque
model-visible ref (`id`) and the Keychain account it maps to.
"""

import sqlite3
from collections.abc import Iterator

import pytest

from maxd.store import db

_COLUMNS = (
    "id, kind, label, host, username_hint, card_brand, card_last4,"
    " source, keychain_account, created_at, updated_at, last_used_at"
)


def _insert(connection: sqlite3.Connection, **overrides: str | None) -> None:
    row: dict[str, str | None] = {
        "id": "vault_test_ref",
        "kind": "password",
        "label": "Example",
        "host": "example.com",
        "username_hint": None,
        "card_brand": None,
        "card_last4": None,
        "source": "chrome",
        "keychain_account": "vault_test_account",
        "created_at": "2026-12-12T00:00:00Z",
        "updated_at": "2026-12-12T00:00:00Z",
        "last_used_at": None,
    }
    row.update(overrides)
    connection.execute(
        f"INSERT INTO vault_entries ({_COLUMNS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        tuple(row[column] for column in _COLUMNS.split(", ")),
    )


def _card(**overrides: str | None) -> dict[str, str | None]:
    card: dict[str, str | None] = {
        "kind": "card",
        "host": None,
        "card_brand": "visa",
        "card_last4": "4242",
    }
    card.update(overrides)
    return card


@pytest.fixture()
def connection() -> Iterator[sqlite3.Connection]:
    with sqlite3.connect(":memory:") as connection:
        db.migrate(connection)
        yield connection


def test_only_passwords_carry_a_host(connection: sqlite3.Connection) -> None:
    _insert(connection)
    _insert(connection, **_card(id="vault_card", keychain_account="vault_card_account"))
    with pytest.raises(sqlite3.IntegrityError):
        _insert(connection, id="vault_no_host", host=None, keychain_account="vault_x")
    with pytest.raises(sqlite3.IntegrityError):
        _insert(
            connection,
            **_card(
                id="vault_card_host",
                host="shop.example",
                keychain_account="vault_card_host_account",
            ),
        )
    with pytest.raises(sqlite3.IntegrityError):
        _insert(
            connection,
            id="vault_address_host",
            kind="address",
            host="example.com",
            keychain_account="vault_y",
        )
    with pytest.raises(sqlite3.IntegrityError):
        _insert(
            connection,
            id="vault_personal_host",
            kind="personal_info",
            host="example.com",
            keychain_account="vault_z",
        )


def test_host_must_be_canonical(connection: sqlite3.Connection) -> None:
    for index, bad_host in enumerate(
        (
            "Example.COM",
            "example.com:8443",
            "https://example.com",
            ".example.com",
            "example.com.",
            "",
        )
    ):
        with pytest.raises(sqlite3.IntegrityError):
            _insert(
                connection,
                id=f"vault_bad_host_{index}",
                host=bad_host,
                keychain_account=f"vault_bad_host_account_{index}",
            )


def test_username_hint_only_on_passwords(connection: sqlite3.Connection) -> None:
    with pytest.raises(sqlite3.IntegrityError):
        _insert(
            connection,
            **_card(
                id="vault_card_user",
                username_hint="owner",
                keychain_account="vault_card_user_account",
            ),
        )
    with pytest.raises(sqlite3.IntegrityError):
        _insert(
            connection,
            id="vault_address_user",
            kind="address",
            host=None,
            username_hint="owner",
            keychain_account="vault_address_user_account",
        )


def test_id_and_keychain_account_must_differ(connection: sqlite3.Connection) -> None:
    with pytest.raises(sqlite3.IntegrityError):
        _insert(connection, id="vault_same", keychain_account="vault_same")


def test_card_brand_must_be_known(connection: sqlite3.Connection) -> None:
    with pytest.raises(sqlite3.IntegrityError):
        _insert(
            connection,
            **_card(
                id="vault_card_brand",
                card_brand="store",
                keychain_account="vault_card_brand_account",
            ),
        )


def test_password_logins_are_unique_per_host(connection: sqlite3.Connection) -> None:
    _insert(connection, username_hint="owner")
    with pytest.raises(sqlite3.IntegrityError):
        _insert(
            connection,
            id="vault_dup_login",
            username_hint="owner",
            keychain_account="vault_dup_login_account",
        )
    _insert(
        connection,
        id="vault_other_login",
        username_hint="other",
        keychain_account="vault_other_login_account",
    )
    _insert(
        connection,
        id="vault_no_hint",
        host="other.example",
        keychain_account="vault_no_hint_account",
    )
    with pytest.raises(sqlite3.IntegrityError):
        _insert(
            connection,
            id="vault_dup_no_hint",
            host="other.example",
            keychain_account="vault_dup_no_hint_account",
        )


def test_address_rows_carry_no_card_fields(connection: sqlite3.Connection) -> None:
    _insert(
        connection,
        id="vault_address",
        kind="address",
        host=None,
        keychain_account="vault_address_account",
    )
    with pytest.raises(sqlite3.IntegrityError):
        _insert(
            connection,
            id="vault_address_last4",
            kind="address",
            host=None,
            card_last4="4242",
            keychain_account="vault_address_last4_account",
        )


def test_card_last4_must_be_four_digits(connection: sqlite3.Connection) -> None:
    with pytest.raises(sqlite3.IntegrityError):
        _insert(
            connection,
            **_card(
                id="vault_card_no_last4",
                card_last4=None,
                keychain_account="vault_card_no_last4_account",
            ),
        )
    with pytest.raises(sqlite3.IntegrityError):
        _insert(
            connection,
            **_card(
                id="vault_card_bad_last4",
                card_last4="42x2",
                keychain_account="vault_card_bad_last4_account",
            ),
        )


def test_keychain_account_is_unique_per_row(connection: sqlite3.Connection) -> None:
    _insert(connection)
    with pytest.raises(sqlite3.IntegrityError):
        _insert(connection, id="vault_other_ref")
