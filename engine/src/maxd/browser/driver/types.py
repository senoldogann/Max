"""Types and typed errors for the Chrome driver."""

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import ClassVar, Literal, Self

from maxd.browser.driver.files_logic import MAX_DOWNLOAD_BYTES
from maxd.settings import Settings

StepAction = Literal[
    "click", "type", "press", "select", "scroll", "wait_for", "click_at", "drag_at"
]


class BrowserDriverError(Exception):
    """A browser driver failure with a stable machine-readable code."""

    code: ClassVar[str] = "browser_error"


class StaleRefError(BrowserDriverError):
    """The ref is not in the issuing snapshot, or its role/name changed."""

    code: ClassVar[str] = "stale_ref"


class NavigationTimeoutError(BrowserDriverError):
    """A navigation did not reach DOMContentLoaded within its timeout."""

    code: ClassVar[str] = "navigation_timeout"


class TargetNotActionableError(BrowserDriverError):
    """The step target could not be acted on (hidden, disabled, missing text)."""

    code: ClassVar[str] = "target_not_actionable"


class DownloadStartedError(BrowserDriverError):
    """The address started a download instead of opening a page."""

    code: ClassVar[str] = "download_started"


class ApprovalTargetChangedError(BrowserDriverError):
    """The live browser target no longer matches the gate decision."""

    code = "approval_target_changed"


class UploadUnconfirmedError(BrowserDriverError):
    """The upload step itself failed or timed out after the bytes may have left.

    Distinct from target-changed (task 327 round 7): the page may
    already hold the files, so the result must not say nothing was
    uploaded. The message is the whole tool result.
    """

    code = "upload_unconfirmed"


class UploadReplacedError(BrowserDriverError):
    """The file input was no longer in the page when the files were given.

    The record installed on the input before the fill read the
    ``input`` event's composed path without the window in it.
    Whether the page got the files is not known from that: a page
    that still holds the detached input and listens on it has
    them. Distinct from unconfirmed, where no record was read:
    this result tells the agent to look, and to upload again only
    if the page does not show the files. The message is the whole
    tool result.
    """

    code = "upload_replaced"


class BrowserClosedError(BrowserDriverError):
    """The browser closed during the operation; the message is the whole result."""

    code = "browser_closed"


class UploadRefusedError(BrowserDriverError):
    """The live refusal turned true between the fill's two steps (round 8).

    The owner took control, or the run ended, while the bounded
    ``owner_frame`` step waited; nothing was sent. The message is the
    refusal itself, the whole tool result.
    """

    code = "upload_refused"


#: The gate decision's live refusal, read again between the upload
#: fill's two bounded steps: the refusal text, or ``None`` to go on.
#: A callable, not a split driver call (round 8), so the driver keeps
#: owning the fill's steps and the chooser's consumption, and the
#: tool only hands over the decision it already holds.
type UploadRefusal = Callable[[], str | None]


class SecretFieldError(BrowserDriverError):
    """The step would type into a password or one-time-code field."""

    code: ClassVar[str] = "secret_field"


@dataclass(frozen=True)
class BrowserConfig:
    """How ChromeSession launches Chrome.

    Production uses the branded Chrome channel, headed, on the Max profile.
    CI uses the bundled Chromium (channel None) headless.
    """

    profile_dir: Path
    #: Each run's files: ``<runs_dir>/<run_id>/downloads`` and ``/screenshots``.
    runs_dir: Path
    #: The data directory the profile choice lives in (task 556); ``None``
    #: derives it from ``profile_dir``'s parent, as tests lay it out.
    data_dir: Path | None = None
    #: The profile in use draws pages at this zoom from its next start.
    zoom_percent: int = 100
    #: The Incognito profile: its folder is emptied before Chrome starts on
    #: it and after it closes, so it keeps nothing (task 556).
    incognito: bool = False
    channel: str | None = "chrome"
    headless: bool = False
    viewport_width: int = 1280
    viewport_height: int = 800
    navigation_timeout_ms: int = 30_000
    action_timeout_ms: int = 5_000
    #: maxd's own listening ports; the browser never opens a local page on them.
    engine_ports: frozenset[int] = frozenset()
    #: The largest download a run keeps; a larger one is cancelled.
    max_download_bytes: int = MAX_DOWNLOAD_BYTES
    #: Accept pages with certificate errors. Tests only, for a local HTTPS
    #: fixture with a self-signed certificate; production never sets it.
    ignore_https_errors: bool = False
    #: Chromium ``--host-resolver-rules`` (``MAP host:port ip:port, ...``).
    #: Tests only, so a local HTTPS fixture can serve a named host on
    #: the default port without binding 443; production never sets it.
    host_resolver_rules: str | None = None
    #: Register a completed download for the device API, when the engine owns the run.
    publish_download: Callable[[str, str], str | None] | None = None

    @classmethod
    def from_settings(cls, settings: Settings) -> Self:
        """Branded Chrome on the Max profile.

        Headed, so the owner sees what Max does; headless in test mode, where
        a Chrome window would cover the app the UI tests drive (the Mac live
        panel starts the browser as soon as it opens).
        """
        # Load the store here: the driver owns the callback, not the database.
        from maxd.store.run_artifacts import ArtifactStore

        return cls(
            profile_dir=settings.chrome_profile_dir,
            data_dir=settings.data_dir,
            headless=settings.test_mode,
            runs_dir=settings.runs_dir,
            engine_ports=frozenset({settings.port, settings.tailnet_port}),
            publish_download=ArtifactStore(settings).publish_download,
        )


@dataclass(frozen=True)
class ElementRef:
    """The role and accessible name a snapshot issued for one ref."""

    role: str
    name: str


@dataclass(frozen=True)
class RawSnapshot:
    """The raw AI aria snapshot, document title, viewport and server it was read at.

    The pure snapshot pipeline (task #11) consumes ``text``; the driver does
    not prune or rewrite it.
    """

    text: str
    url: str
    title: str
    viewport_width: int
    viewport_height: int
    scroll_x: int
    scroll_y: int
    #: The refs of password and card fields that show a value (task 310):
    #: the view hides their values, so a filled — or owner-typed — secret
    #: never reaches the model in a snapshot. A caller that did not
    #: check passes an empty frozenset explicitly; the default hid
    #: unchecked snapshots.
    secret_refs: frozenset[str]
    #: The IP address the document was served from, when the driver saw it.
    served_from: str | None = None
    #: Boxes of links and frames outside the viewport that no scroll reveals;
    #: None when not read. Read for ``browser_links`` only (review 523 r2).
    unreachable_links: tuple[tuple[int, int, int, int], ...] | None = None


@dataclass(frozen=True)
class Step:
    """One act step. Which fields apply depends on ``action``:

    click: ref. type: ref and text. press: key, optional ref.
    select: ref and option (value or label). scroll: scroll_x/scroll_y,
    or ref to scroll into view. wait_for: text. click_at: x/y, drag_at:
    x/y to to_x/to_y, all CSS pixels of the main-frame viewport (the
    coordinates a snapshot ``[box=...]`` is measured in).
    """

    action: StepAction
    ref: str | None = None
    text: str | None = None
    key: str | None = None
    option: str | None = None
    scroll_x: int = 0
    scroll_y: int = 0
    x: float | None = None
    y: float | None = None
    to_x: float | None = None
    to_y: float | None = None


@dataclass(frozen=True)
class StepResult:
    """The outcome of one executed step, including its settle."""

    index: int
    action: StepAction
    ok: bool
    settled: bool
    settle_ms: int
    elapsed_ms: int
    error_code: str | None
    error: str | None


@dataclass(frozen=True)
class ActResult:
    """Per-step results up to the first failure, and whether the page settled."""

    results: tuple[StepResult, ...]
    settled: bool


@dataclass(frozen=True, slots=True)
class Screenshot:
    """A PNG of a run's tab and the file it was saved to."""

    png: bytes = field(repr=False)
    path: Path
