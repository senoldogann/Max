"""Named diagnostic export scope; provided by the server, not the request."""

from typing import Literal
from uuid import UUID

from maxd.api.auth import require_local_device
from maxd.problem_reports import ReportBody
from maxd.store.reports import ReportStore
from maxd.store.tokens import Device

type DiagnosticsListener = Literal["mac", "tailnet"]


def select_diagnostic_report(
    store: ReportStore, key: UUID, device: Device, listener: DiagnosticsListener
) -> ReportBody | None:
    """Only the authenticated Mac device on its local listener may select any report."""
    if listener == "mac" and device.kind == "local":
        require_local_device(device)
        return store.for_local_diagnostics(key)
    return store.for_device_diagnostics(key, device.id)
