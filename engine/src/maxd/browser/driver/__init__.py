"""The Chrome driver adapter: launch, navigate, snapshot, act and settle."""

from maxd.browser.driver.act import parse_snapshot_refs
from maxd.browser.driver.check import CheckRefusedError, pass_human_check
from maxd.browser.driver.check_logic import (
    Check,
    CheckBox,
    CheckOutcome,
    Reading,
    front_check,
    render_check,
)
from maxd.browser.driver.session import ChromeSession
from maxd.browser.driver.types import (
    ActResult,
    BrowserConfig,
    BrowserDriverError,
    DownloadStartedError,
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
    "Check",
    "CheckBox",
    "CheckOutcome",
    "CheckRefusedError",
    "ChromeSession",
    "DownloadStartedError",
    "ElementRef",
    "NavigationTimeoutError",
    "RawSnapshot",
    "Reading",
    "StaleRefError",
    "Step",
    "StepResult",
    "TargetNotActionableError",
    "front_check",
    "parse_snapshot_refs",
    "pass_human_check",
    "render_check",
]
