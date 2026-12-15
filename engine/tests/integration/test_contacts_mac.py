"""Task 459: exercise real Contacts bridge objects with an in-memory contact only."""

import asyncio
import json
import plistlib
import sys
from importlib import import_module
from pathlib import Path
from types import SimpleNamespace
from typing import Protocol, cast

import pytest

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.contacts import ContactTools
from maxd.contacts import ContactsFramework, ContactStore
from support.gates import FullAutoGate

pytestmark = [
    pytest.mark.mac,
    pytest.mark.skipif(sys.platform != "darwin", reason="requires macOS Contacts framework"),
]


class _MutableContact(Protocol):
    def setGivenName_(self, name: str) -> None: ...
    def setFamilyName_(self, name: str) -> None: ...
    def setEmailAddresses_(self, addresses: list[object]) -> None: ...


class _ContactAllocation(Protocol):
    def init(self) -> _MutableContact: ...


class _MutableContactClass(Protocol):
    def alloc(self) -> _ContactAllocation: ...


class _LabeledValueClass(Protocol):
    def labeledValueWithLabel_value_(self, label: str, value: str) -> object: ...


class _NativeFramework(ContactsFramework, Protocol):
    CNMutableContact: _MutableContactClass
    CNLabeledValue: _LabeledValueClass
    CNLabelHome: str


def test_contacts_bridge_and_tool_with_an_in_memory_fixture() -> None:
    native = cast(_NativeFramework, import_module("Contacts"))
    fixture = native.CNMutableContact.alloc().init()
    fixture.setGivenName_("Casey")
    fixture.setFamilyName_("Fixture")
    fixture.setEmailAddresses_(
        [
            native.CNLabeledValue.labeledValueWithLabel_value_(
                native.CNLabelHome, "casey@example.test"
            )
        ]
    )

    def find(predicate: object, keys: tuple[str, ...], error: None) -> tuple[list[object], None]:
        assert predicate is not None
        assert keys == (
            native.CNContactGivenNameKey,
            native.CNContactFamilyNameKey,
            native.CNContactEmailAddressesKey,
        )
        return [fixture], None

    def authorization(_entity: int) -> int:
        return native.CNAuthorizationStatusAuthorized

    bridge = cast(
        ContactsFramework,
        SimpleNamespace(
            CNContactStore=SimpleNamespace(
                authorizationStatusForEntityType_=authorization,
                alloc=lambda: SimpleNamespace(
                    init=lambda: SimpleNamespace(
                        unifiedContactsMatchingPredicate_keysToFetch_error_=find
                    )
                ),
            ),
            CNContact=native.CNContact,
            CNEntityTypeContacts=native.CNEntityTypeContacts,
            CNAuthorizationStatusAuthorized=native.CNAuthorizationStatusAuthorized,
            CNAuthorizationStatusNotDetermined=native.CNAuthorizationStatusNotDetermined,
            CNContactGivenNameKey=native.CNContactGivenNameKey,
            CNContactFamilyNameKey=native.CNContactFamilyNameKey,
            CNContactPhoneNumbersKey=native.CNContactPhoneNumbersKey,
            CNContactEmailAddressesKey=native.CNContactEmailAddressesKey,
        ),
    )
    tools = ContactTools(FullAutoGate(), ContactStore(lambda: bridge)).registry()
    result = asyncio.run(
        tools.call(
            RunContext(
                "contacts-fixture", "full_auto", None, "fixture-chat", ConversationTaint(False)
            ),
            "contacts_lookup",
            {"name": "Casey Fixture", "field": "email"},
        )
    )
    assert not result.is_error, result.text
    assert json.loads(result.text.splitlines()[1])["contacts"] == [
        {"name": "Casey Fixture", "values": ["casey@example.test"]}
    ]


def test_maxagent_declares_contacts_usage() -> None:
    plist = Path(__file__).resolve().parents[3] / "apps/agent/Info.plist"
    with plist.open("rb") as file:
        data = plistlib.load(file)
    assert data["NSContactsUsageDescription"]
