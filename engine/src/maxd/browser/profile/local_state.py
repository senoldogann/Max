"""Pure parsing of Chrome's ``Local State`` file.

Chrome keeps one ``Local State`` JSON file in its user data directory. Its
``profile.info_cache`` object maps each profile directory name (``Default``,
``Profile 1``, ...) to display metadata, including the signed-in account
email under ``user_name`` when the profile is signed in.
"""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import cast

LOCAL_STATE_NAME = "Local State"


@dataclass(frozen=True, slots=True)
class SourceProfile:
    """One Chrome profile that cookies can be imported from."""

    directory_name: str
    display_name: str
    email: str | None


def _as_object(value: object) -> dict[str, object] | None:
    if not isinstance(value, dict):
        return None
    result: dict[str, object] = {}
    for key, item in cast(dict[object, object], value).items():
        if isinstance(key, str):
            result[key] = item
    return result


def _as_text(value: object) -> str | None:
    if isinstance(value, str) and value:
        return value
    return None


def parse_local_state(content: str) -> tuple[SourceProfile, ...]:
    """Parse ``Local State`` JSON into the source profiles it lists.

    Profiles keep the order Chrome stored them in. Entries that are not
    objects are skipped; a missing display name falls back to the directory
    name and a missing or empty ``user_name`` means no signed-in email.
    Malformed JSON raises ``json.JSONDecodeError``.
    """
    root = _as_object(cast(object, json.loads(content)))
    if root is None:
        return ()
    profile = _as_object(root.get("profile"))
    if profile is None:
        return ()
    info_cache = _as_object(profile.get("info_cache"))
    if info_cache is None:
        return ()
    profiles: list[SourceProfile] = []
    for directory_name, raw_entry in info_cache.items():
        entry = _as_object(raw_entry)
        if entry is None:
            continue
        profiles.append(
            SourceProfile(
                directory_name=directory_name,
                display_name=_as_text(entry.get("name")) or directory_name,
                email=_as_text(entry.get("user_name")),
            )
        )
    return tuple(profiles)


def list_source_profiles(source_user_data_dir: Path) -> tuple[SourceProfile, ...]:
    """List the profiles in a Chrome user data directory.

    A missing ``Local State`` file means no profiles are known, so this
    returns an empty tuple instead of raising.
    """
    local_state = source_user_data_dir / LOCAL_STATE_NAME
    if not local_state.is_file():
        return ()
    return parse_local_state(local_state.read_text(encoding="utf-8"))
