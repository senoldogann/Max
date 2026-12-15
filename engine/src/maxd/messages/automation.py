"""Whether MaxAgent may script Messages, read without ever prompting.

``AEDeterminePermissionToAutomateTarget`` with ``askUserIfNeeded`` false
answers from the TCC database only. It cannot answer for an app that is
not running (``procNotFound``), so that state is ``None`` and the report
leaves the row out rather than guess. The C call goes through ``ctypes``;
any failure to reach it also reads as ``None``.
"""

import ctypes
import sys

from maxd.desktop.permissions import MESSAGES_BUNDLE_ID, AutomationGrant

_CORE_SERVICES = "/System/Library/Frameworks/CoreServices.framework/CoreServices"


def automation_state(status: int) -> AutomationGrant | None:
    """Map the OSStatus of the permission check to a report state."""
    match status:
        case 0:
            return "granted"
        case -1743:  # errAEEventNotPermitted
            return "denied"
        case -1744:  # errAEEventWouldRequireUserConsent
            return "not_asked"
        case _:  # procNotFound (-600) and anything unexpected
            return None


def _four_cc(code: bytes) -> int:
    return int.from_bytes(code, "big")


class _AEDesc(ctypes.Structure):
    _fields_ = (("descriptorType", ctypes.c_uint32), ("dataHandle", ctypes.c_void_p))


def messages_automation() -> AutomationGrant | None:
    """The Automation grant for Messages, or ``None`` when it cannot be read."""
    if sys.platform != "darwin":
        return None
    try:
        services = ctypes.CDLL(_CORE_SERVICES)
        bundle = MESSAGES_BUNDLE_ID.encode()
        target = _AEDesc()
        created = services.AECreateDesc(
            ctypes.c_uint32(_four_cc(b"bund")),
            ctypes.c_char_p(bundle),
            ctypes.c_long(len(bundle)),
            ctypes.byref(target),
        )
        if created != 0:
            return None
        try:
            services.AEDeterminePermissionToAutomateTarget.restype = ctypes.c_int32
            status = services.AEDeterminePermissionToAutomateTarget(
                ctypes.byref(target),
                ctypes.c_uint32(_four_cc(b"****")),
                ctypes.c_uint32(_four_cc(b"****")),
                ctypes.c_bool(False),
            )
        finally:
            services.AEDisposeDesc(ctypes.byref(target))
    except (OSError, AttributeError):
        return None
    return automation_state(int(status))
