"""One name-scoped, read-only Contacts query, and the setup grant request.

The lookup never asks for a grant; only ``request_access``, called from
Mac setup through the local permissions route, may prompt (task 857).
"""

import logging
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from importlib import import_module
from threading import Event
from typing import Literal, Protocol, cast

logger = logging.getLogger(__name__)

#: How long the setup request may block its thread on an unanswered
#: prompt, matching the EventKit request in the calendar adapter.
_WAIT_SECONDS = 85.0

type ContactGrant = Literal["granted", "limited", "denied", "not_asked"]
type ContactField = Literal["phone", "email"]

MAX_CONTACTS = 5
MAX_VALUES = 4
MAX_VALUE_CHARS = 320


class ContactAccessError(RuntimeError):
    """macOS has not granted read access to Contacts."""


class ContactUnavailable(RuntimeError):
    """Contacts could not be queried on this Mac."""


@dataclass(frozen=True, slots=True)
class Contact:
    name: str
    values: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ContactMatches:
    contacts: tuple[Contact, ...]
    more: bool


class _LabeledValue[T](Protocol):
    def value(self) -> T: ...


class _Phone(Protocol):
    def stringValue(self) -> str: ...


class _Contact(Protocol):
    def givenName(self) -> str: ...
    def familyName(self) -> str: ...
    def phoneNumbers(self) -> Sequence[_LabeledValue[_Phone]]: ...
    def emailAddresses(self) -> Sequence[_LabeledValue[str]]: ...


class _ContactClass(Protocol):
    def predicateForContactsMatchingName_(self, name: str) -> object: ...


class NativeError(Protocol):
    """The slice of NSError that is safe to log: no message, no user info."""

    def domain(self) -> str: ...
    def code(self) -> int: ...


class _Store(Protocol):
    def unifiedContactsMatchingPredicate_keysToFetch_error_(
        self, predicate: object, keys: tuple[str, ...], error: None
    ) -> tuple[Sequence[_Contact] | None, NativeError | None]: ...
    def requestAccessForEntityType_completionHandler_(
        self, entity: int, handler: Callable[[bool, NativeError | None], None]
    ) -> None: ...


class _StoreAllocation(Protocol):
    def init(self) -> _Store: ...


class _StoreClass(Protocol):
    def authorizationStatusForEntityType_(self, entity: int) -> int: ...
    def alloc(self) -> _StoreAllocation: ...


class ContactsFramework(Protocol):
    CNContactStore: _StoreClass
    CNContact: _ContactClass
    CNEntityTypeContacts: int
    CNAuthorizationStatusNotDetermined: int
    CNAuthorizationStatusAuthorized: int
    CNContactGivenNameKey: str
    CNContactFamilyNameKey: str
    CNContactEmailAddressesKey: str
    CNContactPhoneNumbersKey: str


def _framework() -> ContactsFramework:
    if sys.platform != "darwin":
        raise ContactUnavailable("Contacts is only available on macOS.")
    try:
        return cast(ContactsFramework, import_module("Contacts"))
    except ImportError as error:
        raise ContactUnavailable("The Mac Contacts framework is not installed.") from error


def _authorization(framework: ContactsFramework) -> ContactGrant:
    status = framework.CNContactStore.authorizationStatusForEntityType_(
        framework.CNEntityTypeContacts
    )
    if status == framework.CNAuthorizationStatusAuthorized:
        return "granted"
    if status == framework.CNAuthorizationStatusNotDetermined:
        return "not_asked"
    if status == getattr(framework, "CNAuthorizationStatusLimited", None):
        return "limited"
    return "denied"


def _log_error(what: str, error: NativeError | None) -> None:
    """Name a native failure by domain and code only (task 857).

    The prompt once failed silently on the owner's Mac; the error's
    message and user info stay out of the log, as they may name contacts.
    """
    if error is not None:
        logger.warning("Contacts %s failed: domain %s, code %s", what, error.domain(), error.code())


def _require_access(framework: ContactsFramework) -> None:
    if _authorization(framework) not in ("granted", "limited"):
        raise ContactAccessError(
            "Contacts access is not granted. Check System Settings → Privacy & Security → "
            "Contacts for MaxAgent. No contacts were returned."
        )


def _contact(row: _Contact, field: ContactField) -> Contact:
    name = " ".join(part for part in (row.givenName(), row.familyName()) if part)
    if field == "phone":
        found = (entry.value().stringValue() for entry in row.phoneNumbers()[:MAX_VALUES])
    else:
        found = (entry.value() for entry in row.emailAddresses()[:MAX_VALUES])
    # Never hand back a partial phone number or email address that could refer to someone else.
    return Contact(
        name[:MAX_VALUE_CHARS], tuple(value for value in found if 0 < len(value) <= MAX_VALUE_CHARS)
    )


class ContactStore:
    def __init__(self, framework: Callable[[], ContactsFramework] = _framework) -> None:
        self._framework = framework

    def authorization(self) -> ContactGrant:
        return _authorization(self._framework())

    def request_access(self) -> ContactGrant:
        """Ask for the grant from setup, then report where it stands.

        Only a never-asked grant prompts: a denied one can only change
        in System Settings, and a granted or limited one needs nothing.
        An unanswered prompt reports ``not_asked`` again, never denied.
        """
        framework = self._framework()
        state = _authorization(framework)
        if state != "not_asked":
            return state
        done = Event()

        def completion(_granted: bool, error: NativeError | None) -> None:
            _log_error("request", error)
            done.set()

        store = framework.CNContactStore.alloc().init()
        store.requestAccessForEntityType_completionHandler_(
            framework.CNEntityTypeContacts, completion
        )
        done.wait(_WAIT_SECONDS)
        return _authorization(framework)

    def lookup(self, name: str, field: ContactField) -> ContactMatches:
        framework = self._framework()
        _require_access(framework)
        predicate = framework.CNContact.predicateForContactsMatchingName_(name)
        key = (
            framework.CNContactPhoneNumbersKey
            if field == "phone"
            else framework.CNContactEmailAddressesKey
        )
        keys = (framework.CNContactGivenNameKey, framework.CNContactFamilyNameKey, key)
        try:
            store = framework.CNContactStore.alloc().init()
            rows, error = store.unifiedContactsMatchingPredicate_keysToFetch_error_(
                predicate, keys, None
            )
        except Exception as error:
            _require_access(framework)
            # Do not expose native error details, which may contain private lookup data.
            raise ContactUnavailable("Contacts could not be read from macOS.") from error
        # Revocation during the fetch must not appear as a successful empty match.
        _require_access(framework)
        if rows is None or error is not None:
            _log_error("lookup", error)
            raise ContactUnavailable("Contacts could not be read from macOS.")
        return ContactMatches(
            tuple(_contact(row, field) for row in rows[:MAX_CONTACTS]),
            more=len(rows) > MAX_CONTACTS,
        )
