"""The Chrome driver adapter: launch, navigate, snapshot, act and settle."""

from maxd.browser.driver.act import parse_snapshot_refs
from maxd.browser.driver.session import ChromeSession
from maxd.browser.driver.types import (
    ActResult,
    BrowserConfig,
    BrowserDriverError,
    ElementRef,
    NavigationTimeoutError,
    RawSnapshot,
    StaleRefError,
    Step,
    StepResult,
    TargetNotActionableError,
)

__all__ = [
    "ActResult",
    "BrowserConfig",
    "BrowserDriverError",
    "ChromeSession",
    "ElementRef",
    "NavigationTimeoutError",
    "RawSnapshot",
    "StaleRefError",
    "Step",
    "StepResult",
    "TargetNotActionableError",
    "parse_snapshot_refs",
]
