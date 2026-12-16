"""The profiles of Max's own Chrome: several, one in use, an Incognito one.

Ported from Dot's ``browser/profiles.py`` at c72dfdb3e (task 556, from
``docs/browser-parity.md``). Each profile keeps cookies and sign-ins of its
own in its own user data directory, so Chrome's ``SingletonLock`` — the
profile lock — covers each profile separately: two holders never share one
directory, and switching closes the current Chrome before the next starts.
``default`` is the profile Max always had (``chrome-profile`` in the data
directory); ``incognito`` keeps nothing, as its folder is emptied before
Chrome starts on it and after it closes; the profiles the owner adds live
under ``chrome-profiles``, a folder each, named as the profile. The choice
and each profile's zoom live in ``browser-profiles.json`` in the data
directory, so they survive a restart; the zoom is written into the
profile's Chrome preferences before Chrome starts on it.
"""

import json
import logging
import math
import os
import re
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, cast

logger = logging.getLogger(__name__)

DEFAULT_PROFILE = "default"
INCOGNITO_PROFILE = "incognito"
#: The most profiles that can be added beside Default and Incognito.
MAX_ADDED_PROFILES = 24
#: Zoom bounds, in percent of the page's own size (Chrome's own range).
MIN_ZOOM_PERCENT = 25
MAX_ZOOM_PERCENT = 500
DEFAULT_ZOOM_PERCENT = 100

STATE_FILE_NAME = "browser-profiles.json"
PROFILES_DIR_NAME = "chrome-profiles"
INCOGNITO_DIR_NAME = "chrome-incognito"

# Chrome keeps a profile's settings in ``Default/Preferences``; the default
# zoom level lives under ``partition.default_zoom_level.x``, as Chrome's own
# settings page writes it.
_PREFERENCES = Path("Default") / "Preferences"
_DEFAULT_PARTITION = "x"

type ProfileKind = Literal["default", "incognito", "added"]

# A profile name: letters, digits, spaces, dashes and underscores, from a
# letter or a digit, at most 44 of them. The name is a folder name, so
# nothing else may reach the disk.
_NAME = re.compile(r"[\w][\w -]{0,43}", re.UNICODE)


class ProfileError(Exception):
    """A profile request that cannot be done; the message is the answer."""


class ProfileNotFoundError(ProfileError):
    """There is no profile of that name."""


class ProfileInvalidError(ProfileError):
    """The name, or what was asked of that profile, is not allowed."""


@dataclass(frozen=True, slots=True)
class ProfileView:
    """One profile of Max's own Chrome, as the settings list shows it."""

    name: str
    kind: ProfileKind
    zoom_percent: int
    in_use: bool


def zoom_level(percent: int) -> float:
    """Chrome's word for a zoom of ``percent``: the level whose power of
    1.2 is the factor (100 % is 0, 125 % is about 1.22)."""
    return math.log(percent / 100) / math.log(1.2)


def valid_profile_name(name: str) -> bool:
    """Whether ``name`` may name an added profile (see ``_NAME``)."""
    return _NAME.fullmatch(name) is not None and name == name.strip()


def _reserved(name: str) -> bool:
    return name.casefold() in (DEFAULT_PROFILE, INCOGNITO_PROFILE)


@dataclass(frozen=True, slots=True)
class _State:
    profile: str
    zoom: dict[str, int]


class ProfileStore:
    """The profiles under one data directory, and the persisted choice.

    Blocking file work throughout: callers on the event loop run it in a
    thread. ``default_dir`` is the user data directory Max's Chrome has
    always used, so the existing profile and its sign-ins carry over.
    """

    def __init__(self, data_dir: Path, default_dir: Path) -> None:
        self._data_dir = data_dir
        self._default_dir = default_dir

    @property
    def _state_path(self) -> Path:
        return self._data_dir / STATE_FILE_NAME

    @property
    def _added_root(self) -> Path:
        return self._data_dir / PROFILES_DIR_NAME

    def profile_dir(self, name: str) -> Path:
        """The user data directory of the profile ``name``."""
        if name == DEFAULT_PROFILE:
            return self._default_dir
        if name == INCOGNITO_PROFILE:
            return self._data_dir / INCOGNITO_DIR_NAME
        return self._added_root / name

    def _added_names(self) -> list[str]:
        root = self._added_root
        if not root.is_dir():
            return []
        return sorted(
            entry.name
            for entry in root.iterdir()
            if entry.is_dir() and valid_profile_name(entry.name) and not _reserved(entry.name)
        )

    def _read_state(self) -> _State:
        """The saved choice; a missing or unreadable file means Default.

        A broken file never stops the engine: it is logged and the default
        profile at 100 % zoom is used, the same posture as the settings
        file.
        """
        try:
            raw = self._state_path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return _State(DEFAULT_PROFILE, {})
        except OSError as error:
            logger.warning(
                "browser_profiles_file_unreadable",
                extra={"path": str(self._state_path), "error": str(error)},
            )
            return _State(DEFAULT_PROFILE, {})
        try:
            data: object = json.loads(raw)
        except json.JSONDecodeError:
            logger.warning("browser_profiles_file_invalid", extra={"path": str(self._state_path)})
            return _State(DEFAULT_PROFILE, {})
        if not isinstance(data, dict):
            logger.warning("browser_profiles_file_invalid", extra={"path": str(self._state_path)})
            return _State(DEFAULT_PROFILE, {})
        data = cast(dict[str, object], data)
        profile = data.get("profile")
        zoom: dict[str, int] = {}
        raw_zoom = data.get("zoom")
        if isinstance(raw_zoom, dict):
            for key, value in cast(dict[str, object], raw_zoom).items():
                if (
                    isinstance(value, int)
                    and not isinstance(value, bool)
                    and MIN_ZOOM_PERCENT <= value <= MAX_ZOOM_PERCENT
                ):
                    zoom[key] = value
        return _State(profile if isinstance(profile, str) else DEFAULT_PROFILE, zoom)

    def _write_state(self, state: _State) -> None:
        """Save ``state`` atomically: a temp file beside it, fsync, rename."""
        self._data_dir.mkdir(parents=True, exist_ok=True)
        descriptor, temp = tempfile.mkstemp(
            dir=self._data_dir, prefix=".browser-profiles-", suffix=".tmp"
        )
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                json.dump({"profile": state.profile, "zoom": state.zoom}, stream, indent=2)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.chmod(temp, 0o600)
            os.replace(temp, self._state_path)
        except BaseException:
            Path(temp).unlink(missing_ok=True)
            raise

    def in_use(self) -> str:
        """The profile new browser work goes to; Default when the saved
        choice names a profile that is no longer there."""
        chosen = self._read_state().profile
        known = {DEFAULT_PROFILE, INCOGNITO_PROFILE, *self._added_names()}
        return chosen if chosen in known else DEFAULT_PROFILE

    def zoom_percent(self, name: str) -> int:
        """The zoom set for ``name``; 100 % when none was set."""
        return self._read_state().zoom.get(name, DEFAULT_ZOOM_PERCENT)

    def list_profiles(self) -> tuple[ProfileView, ...]:
        """Default, Incognito, then the added profiles by name."""
        state = self._read_state()
        in_use = self.in_use()
        views = [
            ProfileView(
                DEFAULT_PROFILE,
                "default",
                state.zoom.get(DEFAULT_PROFILE, 100),
                in_use == DEFAULT_PROFILE,
            ),
            ProfileView(
                INCOGNITO_PROFILE,
                "incognito",
                state.zoom.get(INCOGNITO_PROFILE, 100),
                in_use == INCOGNITO_PROFILE,
            ),
        ]
        views.extend(
            ProfileView(name, "added", state.zoom.get(name, 100), in_use == name)
            for name in self._added_names()
        )
        return tuple(views)

    def known(self, name: str) -> ProfileView:
        """The listed profile ``name``, or :class:`ProfileNotFoundError`."""
        for view in self.list_profiles():
            if view.name == name:
                return view
        raise ProfileNotFoundError("there is no profile of that name")

    def add(self, name: str) -> tuple[ProfileView, ...]:
        """Make the profile ``name``: an empty folder Chrome fills on its
        first start on it."""
        if not valid_profile_name(name):
            raise ProfileInvalidError(
                "a profile name is letters, digits, spaces, dashes and underscores, "
                "from a letter or a digit, at most 44 of them"
            )
        if _reserved(name):
            raise ProfileInvalidError(
                "Default and Incognito are there already; choose another name"
            )
        added = self._added_names()
        if any(existing.casefold() == name.casefold() for existing in added):
            raise ProfileInvalidError("a profile of that name is there already")
        if len(added) >= MAX_ADDED_PROFILES:
            raise ProfileInvalidError(f"at most {MAX_ADDED_PROFILES} profiles can be added")
        (self._added_root / name).mkdir(parents=True)
        return self.list_profiles()

    def delete(self, name: str) -> tuple[ProfileView, ...]:
        """Delete a profile the owner added, with what it kept; Default and
        Incognito stay, and the profile in use is not deleted under a
        running Chrome."""
        view = self.known(name)
        if view.kind != "added":
            raise ProfileInvalidError("only a profile you added can be deleted")
        if view.in_use:
            raise ProfileInvalidError("the profile in use cannot be deleted; switch first")
        shutil.rmtree(self._added_root / name)
        state = self._read_state()
        if name in state.zoom:
            zoom = {key: value for key, value in state.zoom.items() if key != name}
            self._write_state(_State(state.profile, zoom))
        return self.list_profiles()

    def select(self, name: str) -> tuple[ProfileView, ...]:
        """Make ``name`` the profile in use, persisted across a restart."""
        self.known(name)
        state = self._read_state()
        self._write_state(_State(name, state.zoom))
        return self.list_profiles()

    def set_zoom(self, name: str, percent: int) -> tuple[ProfileView, ...]:
        """Set the zoom ``name`` draws pages at, from its next start."""
        self.known(name)
        if not MIN_ZOOM_PERCENT <= percent <= MAX_ZOOM_PERCENT:
            raise ProfileInvalidError(
                f"zoom is between {MIN_ZOOM_PERCENT} and {MAX_ZOOM_PERCENT} percent"
            )
        state = self._read_state()
        self._write_state(_State(state.profile, {**state.zoom, name: percent}))
        return self.list_profiles()

    def empty_incognito(self) -> None:
        """Empty Incognito's folder: what a Chrome on it kept goes."""
        folder = self.profile_dir(INCOGNITO_PROFILE)
        if folder.exists():
            shutil.rmtree(folder)


def empty_profile_folder(folder: Path) -> None:
    """Empty a profile folder: what a Chrome on it kept goes (Incognito)."""
    if folder.exists():
        shutil.rmtree(folder)


def prepare_profile_folder(folder: Path, zoom_percent: int, incognito: bool) -> None:
    """Before Chrome starts on a profile: Incognito's folder is emptied,
    and the profile's zoom is written into its preferences (task 556).
    Blocking; callers run it in a thread."""
    if incognito:
        empty_profile_folder(folder)
    write_default_zoom(folder, zoom_percent)


def write_default_zoom(folder: Path, percent: int) -> None:
    """Have the Chrome that starts on the profile in ``folder`` draw pages
    at ``percent`` of their size: Chrome's default zoom, kept in the
    profile's preferences, which Chrome reads when it starts. Blocking, and
    while no Chrome holds the profile; the other preferences stay as they
    are, and a file that holds that zoom already is left as it is. What the
    preferences file holds is never put into an error: it can name the
    accounts signed in."""
    preferences = folder / _PREFERENCES
    kept = _preferences(preferences)
    partition = kept.get("partition", {})
    zooms = (
        cast(dict[str, object], partition).get("default_zoom_level", {})
        if isinstance(partition, dict)
        else None
    )
    if not isinstance(partition, dict) or not isinstance(zooms, dict):
        raise ProfileError(
            "Chrome's preferences of the profile keep the zoom in a way Max does not know"
        )
    partition = cast(dict[str, object], partition)
    zooms = cast(dict[str, object], zooms)
    wanted = zoom_level(percent)
    held = zooms.get(_DEFAULT_PARTITION, 0.0)
    if (
        isinstance(held, int | float)
        and not isinstance(held, bool)
        and math.isclose(held, wanted, abs_tol=1e-9)
    ):
        return
    changed = {
        **kept,
        "partition": {**partition, "default_zoom_level": {**zooms, _DEFAULT_PARTITION: wanted}},
    }
    try:
        preferences.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        _write_whole(preferences, json.dumps(changed))
    except OSError as error:
        raise ProfileError(
            f"the zoom could not be written into Chrome's preferences of the profile: {error}"
        ) from error


def _preferences(path: Path) -> dict[str, object]:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeDecodeError) as error:
        raise ProfileError(
            f"Chrome's preferences of the profile could not be read: {error}"
        ) from error
    try:
        data: object = json.loads(text)
    except json.JSONDecodeError as error:
        raise ProfileError("Chrome's preferences of the profile are not a JSON object") from error
    if not isinstance(data, dict):
        raise ProfileError("Chrome's preferences of the profile are not a JSON object")
    return cast(dict[str, object], data)


def _write_whole(path: Path, text: str) -> None:
    """Write ``text`` to ``path`` atomically, owner-only."""
    descriptor, temp = tempfile.mkstemp(dir=path.parent, prefix=".preferences-", suffix=".tmp")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temp, 0o600)
        os.replace(temp, path)
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise
