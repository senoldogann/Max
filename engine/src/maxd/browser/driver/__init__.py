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
from maxd.browser.driver.secret_fields import FieldFacts, is_secret_field
from maxd.browser.driver.session import ChromeSession
from maxd.browser.driver.types import (
    ActResult,
    ApprovalTargetChangedError,
    BrowserClosedError,
    BrowserConfig,
    BrowserDriverError,
    DownloadStartedError,
    ElementRef,
    NavigationTimeoutError,
    RawSnapshot,
    SecretFieldError,
    StaleRefError,
    Step,
    StepResult,
    TargetNotActionableError,
    UploadRefusal,
    UploadRefusedError,
    UploadReplacedError,
    UploadUnconfirmedError,
)

__all__ = [
    "ActResult",
    "ApprovalTargetChangedError",
    "BrowserClosedError",
    "BrowserConfig",
    "BrowserDriverError",
    "Check",
    "CheckBox",
    "CheckOutcome",
    "CheckRefusedError",
    "ChromeSession",
    "DownloadStartedError",
    "ElementRef",
    "FieldFacts",
    "NavigationTimeoutError",
    "RawSnapshot",
    "Reading",
    "SecretFieldError",
    "StaleRefError",
    "Step",
    "StepResult",
    "TargetNotActionableError",
    "UploadRefusal",
    "UploadRefusedError",
    "UploadReplacedError",
    "UploadUnconfirmedError",
    "front_check",
    "is_secret_field",
    "parse_snapshot_refs",
    "pass_human_check",
    "render_check",
]
