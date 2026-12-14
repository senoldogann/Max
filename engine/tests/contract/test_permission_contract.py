"""The permission contract matrix (task 367 part 1).

Every category in the catalog, every choice, every mode: the choice is
set through the device API (proof when it loosens), the stored bytes
are read raw, and a real tool call over LocalMcp must give the
independent table's decision -- Allow with no card, Ask with exactly
one card in Full Auto too, Block refused with no card. Then each
transformation runs on its own copy of the data folder (main file plus
``-wal``): restart, mode there and back, every other category set to
each of the other three choices in turn, an older app's PATCH, and
pairing then removing a second device. After each, the stored choice
is byte-for-byte the same, ``GET /v1/policy`` agrees, and the probe
still decides as the table says. Migrations, the WAL copy and the one
subprocess restart live in ``test_permission_lifecycle.py``.
"""

import asyncio
import sqlite3
from collections.abc import Mapping
from pathlib import Path

import pytest

from contract.conftest import Page
from contract.doubles import Credentials, copy_folder, fresh_credentials
from contract.harness import Env
from contract.table import APPLICABLE, CARRIER, CHOICES, MODES
from maxd.schedules.models import ApprovalMode
from maxd.store.policy import CATEGORIES, CategoryId, Choice


async def _assert_held(env: Env, category: CategoryId, choice: Choice, raw: bytes) -> None:
    assert env.raw_choice(category) == raw, (category, "stored bytes moved")
    assert (await env.choices())[category] == choice


async def _setup(
    folder: Path, browser: Path, page: Page, category: CategoryId, choice: Choice
) -> tuple[Env, dict[CategoryId, Choice], bytes]:
    """A fresh folder with the carrier allowed and the choice set by API."""
    env = Env(folder, browser, page.url, None)
    choices: dict[CategoryId, Choice] = {item: "inherit" for item in CATEGORIES}
    async with env.open():
        carrier = CARRIER[category]
        if carrier is not None:
            await env.set_choice(carrier, "allow")
            choices[carrier] = "allow"
        await env.set_choice(category, choice)
        choices[category] = choice
        raw = env.raw_choice(category)
        assert raw == choice.encode()
    return env, choices, raw


async def _on_copy(base: Env, folder: Path, browser: Path, page: Page) -> Env:
    """A copied folder as a new environment with the same device."""
    return Env(copy_folder(base.data_dir, folder), browser, page.url, base.credentials)


async def _restart(
    base: Env,
    root: Path,
    page: Page,
    category: CategoryId,
    choice: Choice,
    raw: bytes,
    choices: Mapping[CategoryId, Choice],
    mode: ApprovalMode,
) -> None:
    """(a) A new app, gate, registry and browser on the copied folder."""
    env = await _on_copy(base, root / "data", root / "browser", page)
    async with env.open():
        await _assert_held(env, category, choice, raw)
        await env.expect_probe(env.new_run(mode), category, choices, mode)


async def _mode_there_and_back(
    base: Env,
    root: Path,
    browser: Path,
    page: Page,
    category: CategoryId,
    choice: Choice,
    raw: bytes,
    choices: Mapping[CategoryId, Choice],
    mode: ApprovalMode,
) -> None:
    """(b) The conversation's mode changes there and back, by API."""
    other: ApprovalMode = "full_auto" if mode == "ask_risky" else "ask_risky"
    env = await _on_copy(base, root, browser, page)
    async with env.open():
        handle = env.new_run(mode)
        await env.set_mode(handle.conversation_id, other)
        await _assert_held(env, category, choice, raw)
        await env.expect_probe(env.run_in(handle.conversation_id, other), category, choices, other)
        await env.set_mode(handle.conversation_id, mode)
        await _assert_held(env, category, choice, raw)
        await env.expect_probe(env.run_in(handle.conversation_id, mode), category, choices, mode)


async def _other_categories(
    base: Env,
    root: Path,
    browser: Path,
    page: Page,
    category: CategoryId,
    choice: Choice,
    raw: bytes,
    choices: Mapping[CategoryId, Choice],
    mode: ApprovalMode,
) -> None:
    """(c) Every other category set to each other choice in turn.

    Block is not used for the others: it would refuse every probe that
    rides on the carrier and hide the probed category entirely.
    """
    for other_choice in ("inherit", "allow", "ask"):
        env = await _on_copy(base, root / other_choice, browser, page)
        async with env.open():
            moved = dict(choices)
            for other in CATEGORIES:
                if other != category:
                    await env.set_choice(other, other_choice)
                    moved[other] = other_choice
            await _assert_held(env, category, choice, raw)
            await env.expect_probe(env.new_run(mode), category, moved, mode)


async def _older_app_refusals(env: Env, known: CategoryId, revision: int) -> None:
    """Stale, unknown and missing-precondition PATCHes write nothing."""
    stale = await env.api(
        "PATCH",
        f"/v1/policy/categories/{known}",
        {"choice": "ask"},
        {"If-Match": f'"{revision - 1}"'},
        env.credentials,
    )
    assert stale.status_code == 412, stale.text
    unknown = await env.api(
        "PATCH",
        "/v1/policy/categories/bogus",
        {"choice": "ask"},
        {"If-Match": f'"{revision}"'},
        env.credentials,
    )
    assert unknown.status_code == 422, unknown.text
    bad_choice = await env.api(
        "PATCH",
        f"/v1/policy/categories/{known}",
        {"choice": "bogus"},
        {"If-Match": f'"{revision}"'},
        env.credentials,
    )
    assert bad_choice.status_code == 422, bad_choice.text
    missing = await env.api(
        "PATCH", f"/v1/policy/categories/{known}", {"choice": "ask"}, {}, env.credentials
    )
    assert missing.status_code == 428, missing.text


async def _older_app(
    base: Env,
    root: Path,
    browser: Path,
    page: Page,
    category: CategoryId,
    choice: Choice,
    raw: bytes,
    choices: Mapping[CategoryId, Choice],
    mode: ApprovalMode,
) -> None:
    """(d) An older app PATCHes one known category with only {choice}."""
    env = await _on_copy(base, root, browser, page)
    async with env.open():
        known: CategoryId = next(
            c for c in CATEGORIES if c not in APPLICABLE[category] and c != category
        )
        revision = int(str((await env.policy_json())["revision"]))
        patched = await env.api(
            "PATCH",
            f"/v1/policy/categories/{known}",
            {"choice": "block"},
            {"If-Match": f'"{revision}"'},
            env.credentials,
        )
        assert patched.status_code == 200, patched.text
        moved: dict[CategoryId, Choice] = {**choices, known: "block"}
        revision += 1
        await _older_app_refusals(env, known, revision)
        # The refused writes wrote nothing; omission cannot clear a
        # choice because there is no PUT to omit it from.
        assert int(str((await env.policy_json())["revision"])) == revision
        await _assert_held(env, category, choice, raw)
        await env.expect_probe(env.new_run(mode), category, moved, mode)


async def _second_device(
    base: Env,
    root: Path,
    browser: Path,
    page: Page,
    category: CategoryId,
    choice: Choice,
    raw: bytes,
    choices: Mapping[CategoryId, Choice],
    mode: ApprovalMode,
) -> None:
    """(f) Pair a second device, remove it; the policy is untouched."""
    env = await _on_copy(base, root, browser, page)
    async with env.open():
        second: Credentials = fresh_credentials(env.settings.database_path, "second")
        removed = await env.api("DELETE", f"/v1/devices/{second.device_id}", None, {}, second)
        assert removed.status_code == 204, removed.text
        with sqlite3.connect(env.settings.database_path) as connection:
            row = connection.execute(
                "SELECT proof_public_key, revoked_at FROM devices WHERE id = ?",
                (second.device_id,),
            ).fetchone()
        assert row is not None and row[0] is None and row[1] is not None
        refused = await env.api("GET", "/v1/policy", None, {}, second)
        assert refused.status_code in (401, 403), refused.text
        await _assert_held(env, category, choice, raw)
        await env.expect_probe(env.new_run(mode), category, choices, mode)


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("choice", CHOICES)
@pytest.mark.parametrize("category", CATEGORIES)
def test_choice_holds_across_transformations(
    tmp_path: Path,
    browser: Path,
    page: Page,
    category: CategoryId,
    choice: Choice,
    mode: ApprovalMode,
) -> None:
    async def scenario() -> None:
        base, choices, raw = await _setup(tmp_path / "base", browser, page, category, choice)
        async with base.open():
            await _assert_held(base, category, choice, raw)
            await base.expect_probe(base.new_run(mode), category, choices, mode)
        await _restart(base, tmp_path / "restart", page, category, choice, raw, choices, mode)
        await _mode_there_and_back(
            base, tmp_path / "mode", browser, page, category, choice, raw, choices, mode
        )
        await _other_categories(
            base, tmp_path / "others", browser, page, category, choice, raw, choices, mode
        )
        await _older_app(
            base, tmp_path / "older", browser, page, category, choice, raw, choices, mode
        )
        await _second_device(
            base, tmp_path / "device", browser, page, category, choice, raw, choices, mode
        )

    asyncio.run(scenario())
