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
from upgrade_json import as_object, text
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


def verify_identity(client: Client, before: Manifest, now: Manifest) -> Check:
    """Read NEW's IDENTITY.md and the template, then check it; a failed read
    is a failed line, never a silent pass."""
    try:
        current = with_identity(client, now)
    except ApiError as error:
        return Check("IDENTITY.md readable on the new engine", False, str(error))
    return identity_check(before, current, TEMPLATE.read_bytes())
