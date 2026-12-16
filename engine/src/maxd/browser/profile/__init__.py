"""The Max Chrome profile: sign-in and history import, keychain marker, sign-in window."""

from maxd.browser.profile.errors import (
    ChromeRunningError,
    CookieImportError,
    CookiesNotFoundError,
    CookiesTooLargeError,
    ImportStagingLeftError,
    InvalidSourceProfileError,
    MaxProfileHeldError,
)
from maxd.browser.profile.holder import profile_holder_pid
from maxd.browser.profile.import_cookies import (
    MAX_COOKIE_FILE_BYTES,
    CopiedFile,
    ImportReport,
    ensure_max_profile,
    import_cookies,
    validate_source_profile,
)
from maxd.browser.profile.import_history import (
    HISTORY_CONSENT_WARNING,
    HistoryConsentError,
    HistoryImportError,
    HistoryImportReport,
    HistoryNotFoundError,
    import_history,
)
from maxd.browser.profile.keychain import (
    KeychainMarkerError,
    KeychainMode,
    keychain_switches,
    marker_path,
    parse_marker,
    playwright_defaults_to_drop,
    read_keychain_mode,
    write_keychain_mode,
)
from maxd.browser.profile.layout import (
    MaxProfileLayout,
    cookie_files_to_copy,
    max_profile_layout,
    minimal_local_state,
)
from maxd.browser.profile.local_state import (
    SourceProfile,
    list_source_profiles,
    parse_local_state,
)
from maxd.browser.profile.login import (
    ChromeNotInstalledError,
    InvalidSignInURLError,
    SignInWindowError,
    open_sign_in_window,
    sign_in_argv,
    validate_sign_in_url,
)
from maxd.browser.profile.preferences import keep_session_cookies, with_crashed_exit
from maxd.browser.profile.readable import count_context_cookies, readable_cookie_count

__all__ = [
    "HISTORY_CONSENT_WARNING",
    "MAX_COOKIE_FILE_BYTES",
    "ChromeNotInstalledError",
    "ChromeRunningError",
    "CookieImportError",
    "CookiesNotFoundError",
    "CookiesTooLargeError",
    "CopiedFile",
    "HistoryConsentError",
    "HistoryImportError",
    "HistoryImportReport",
    "HistoryNotFoundError",
    "ImportReport",
    "ImportStagingLeftError",
    "InvalidSignInURLError",
    "InvalidSourceProfileError",
    "KeychainMarkerError",
    "KeychainMode",
    "MaxProfileHeldError",
    "MaxProfileLayout",
    "SignInWindowError",
    "SourceProfile",
    "cookie_files_to_copy",
    "count_context_cookies",
    "ensure_max_profile",
    "import_cookies",
    "import_history",
    "keep_session_cookies",
    "keychain_switches",
    "list_source_profiles",
    "marker_path",
    "max_profile_layout",
    "minimal_local_state",
    "open_sign_in_window",
    "parse_local_state",
    "parse_marker",
    "playwright_defaults_to_drop",
    "profile_holder_pid",
    "read_keychain_mode",
    "readable_cookie_count",
    "sign_in_argv",
    "validate_sign_in_url",
    "validate_source_profile",
    "with_crashed_exit",
    "write_keychain_mode",
]
