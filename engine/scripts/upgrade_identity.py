"""IDENTITY.md in the upgrade test (review-423).

Standard library only (see upgrade_client.py). An OLD engine that serves
IDENTITY.md (``identity_file`` in /v1/version) gets it seeded like SOUL.md
and MEMORY.md, and the memory comparison then covers it under the name
``identity``. An OLD engine without it (every stable tag before task 540)
has nothing to keep, so verify checks instead that NEW seeded the file
from the template this checkout ships, byte for byte.
"""

import hashlib
from dataclasses import replace
from pathlib import Path

from upgrade_checks import Check
from upgrade_client import ApiError, Client
from upgrade_json import JsonObject, as_object, optional_text, text
from upgrade_manifest import Manifest

IDENTITY = "identity"
#: The template NEW seeds when the data dir has no IDENTITY.md.
TEMPLATE = Path(__file__).resolve().parents[1] / "src" / "maxd" / "defaults" / "IDENTITY.md"
SEEDED_CONTENT = "# IDENTITY.md\n\n- **Name:** Seed\n- **Vibe:** Seeded for the upgrade test.\n"


def serves_identity(client: Client) -> bool:
    return client.version.get("identity_file") is True


def seed_identity(client: Client) -> None:
    """Write a seed IDENTITY.md when the engine serves one; else nothing."""
    if not serves_identity(client):
        return
    current = as_object(client.get(f"/v1/memory/{IDENTITY}"))
    client.request(
        "PUT",
        f"/v1/memory/{IDENTITY}",
        {"content": SEEDED_CONTENT, "base_sha256": text(current, "sha256")},
        {},
    )


def with_identity(client: Client, manifest: Manifest) -> Manifest:
    """``manifest`` with IDENTITY.md's digest beside the other memory files,
    when the engine serves it."""
    if not serves_identity(client):
        return manifest
    digest = text(as_object(client.get(f"/v1/memory/{IDENTITY}")), "sha256")
    return replace(manifest, memory_sha256={**manifest.memory_sha256, IDENTITY: digest})


def identity_check(before: Manifest, now: Manifest, template: bytes) -> Check:
    """The IDENTITY.md line verify prints.

    Seeded on OLD: the memory comparison already covers it, and this line
    says so. Absent on OLD: NEW must serve it, holding the shipped template.
    """
    if IDENTITY in before.memory_sha256:
        return Check("IDENTITY.md compared with the memory files", True, "")
    name = "IDENTITY.md seeded from the shipped template (OLD had none)"
    found = now.memory_sha256.get(IDENTITY)
    if found is None:
        return Check(name, False, "the new engine does not serve IDENTITY.md")
    expected = hashlib.sha256(template).hexdigest()
    return Check(name, found == expected, f"sha256 {found[:12]}, template {expected[:12]}")


def same_engine(seeded: JsonObject, serving: JsonObject) -> bool:
    """Whether the engine being verified is the one the data was seeded on:
    the same build id and version. True on the rollback leg, where OLD
    serves the restored data again."""
    keys = ("engine_build", "engine_version")
    return all(optional_text(seeded, key) == optional_text(serving, key) for key in keys)


def unchanged_identity_check(before: Manifest, now: Manifest) -> Check:
    """The IDENTITY.md line when the seeding engine verifies its own data
    (the rollback leg): the file is where it was, absent or the same bytes."""
    name = "IDENTITY.md as the seeding engine left it"
    was, found = before.memory_sha256.get(IDENTITY), now.memory_sha256.get(IDENTITY)
    return Check(name, was == found, f"before {str(was)[:12]}, now {str(found)[:12]}")


def verify_identity(client: Client, before: Manifest, now: Manifest) -> Check:
    """Read the serving engine's IDENTITY.md and check it: against the
    template when the engine is newer than the seeding one, unchanged when it
    is the seeding engine itself. A failed read is a failed line, never a
    silent pass."""
    try:
        current = with_identity(client, now)
    except ApiError as error:
        return Check("IDENTITY.md readable on the serving engine", False, str(error))
    if same_engine(before.engine_version, client.version):
        return unchanged_identity_check(before, current)
    return identity_check(before, current, TEMPLATE.read_bytes())
