"""Read the Mac's IANA time zone and locale for the model's context block.

The zone is read from the system each time it is used, so a Mac that moves
to another zone is seen on the next run. The locale is not: see
:func:`system_locale`. The parsing is pure; :func:`system_zone` and
:func:`system_locale` are the thin adapters that touch the system.
"""

import os
import sys
from importlib import import_module
from typing import Protocol, cast
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

#: The system's zone link: ``/var/db/timezone/zoneinfo/Europe/Istanbul`` on
#: macOS, ``/usr/share/zoneinfo/Europe/Istanbul`` on Linux.
LOCALTIME_LINK = "/etc/localtime"
_ZONEINFO_DIR = "zoneinfo/"
#: Linux variant trees that hold the same zone names.
_VARIANT_DIRS = ("posix/", "right/")
#: The POSIX locale variables, most specific first.
_LOCALE_VARIABLES = ("LC_ALL", "LC_MESSAGES", "LANG")


class LocalTimeUnavailable(RuntimeError):
    """The system's time zone cannot be read as an IANA name."""


class _NSLocale(Protocol):
    def localeIdentifier(self) -> str: ...


class _NSLocaleClass(Protocol):
    def currentLocale(self) -> _NSLocale: ...


class _Foundation(Protocol):
    NSLocale: _NSLocaleClass


def is_zone(name: str) -> bool:
    """Whether ``name`` is an IANA zone this Python's tz database knows."""
    try:
        ZoneInfo(name)
    except (ValueError, ZoneInfoNotFoundError):
        return False
    return True


def zone_from_link(target: str) -> str | None:
    """The IANA name at the end of a zoneinfo path, or None when it has none."""
    index = target.rfind(_ZONEINFO_DIR)
    if index < 0:
        return None
    name = target[index + len(_ZONEINFO_DIR) :]
    for variant in _VARIANT_DIRS:
        name = name.removeprefix(variant)
    return name if name and is_zone(name) else None


def bcp47_locale(value: str) -> str:
    """``tr_FI``, ``en_US.UTF-8`` or ``en_US@rg=trzzzz`` as a BCP 47 tag (``en-US``)."""
    base = value.split("@", 1)[0].split(".", 1)[0].strip()
    return base.replace("_", "-")


def system_zone() -> str:
    """The IANA zone the system runs in: ``TZ`` when set, else ``/etc/localtime``.

    Raises :class:`LocalTimeUnavailable` instead of guessing a zone.
    """
    variable = os.environ.get("TZ", "")
    if variable:
        name = variable.removeprefix(":")
        if not is_zone(name):
            raise LocalTimeUnavailable(f"TZ={variable!r} is not an IANA time zone name.")
        return name
    try:
        target = os.readlink(LOCALTIME_LINK)
    except OSError as error:
        raise LocalTimeUnavailable(
            f"{LOCALTIME_LINK} is not a link into a zoneinfo directory; set the time zone "
            "in System Settings → General → Date & Time."
        ) from error
    name = zone_from_link(target)
    if name is None:
        raise LocalTimeUnavailable(f"{LOCALTIME_LINK} points to {target!r}, not an IANA zone.")
    return name


def system_locale() -> str:
    """The owner's locale as a BCP 47 tag.

    On macOS it is the Mac's own setting (``NSLocale``); a launchd agent
    gets no ``LANG``, and a terminal's ``LANG`` is not the owner's choice.
    Foundation caches the current locale for the process at its first
    read, so after the owner changes the Mac's language or region maxd
    reports the old one until it restarts. Elsewhere it comes from the
    POSIX variables, and none set means the POSIX ``C`` locale.
    """
    if sys.platform == "darwin":
        foundation = cast(_Foundation, import_module("Foundation"))
        return bcp47_locale(str(foundation.NSLocale.currentLocale().localeIdentifier()))
    for variable in _LOCALE_VARIABLES:
        value = os.environ.get(variable, "")
        if value:
            return bcp47_locale(value)
    return "C"
