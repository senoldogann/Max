"""Scheduled runs, consolidation and store lifecycles (task 367 part 1).

A scheduled run under its schedule's own mode, a goal-made schedule
(always Ask Risky), and the nightly memory tidy under the same policy;
a fresh store (all Inherit), a store last written by the stable engine
(15 migrations, seven categories) and by the pre-``run_commands``
engine (21) migrated forward with choices intact; a downgrade refused
by ``NewerDatabaseError``; the WAL copy replacing the dropped
backup/restore transformation; and the suite's one subprocess restart.
"""

import asyncio
import os
import shutil
import sqlite3
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast

import pytest

from contract.conftest import Page
from contract.doubles import Handle, copy_folder
from contract.harness import Env
from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.memory import consolidation_registry
from maxd.memory import MEMORY_BUDGET_BYTES
from maxd.memory.consolidation import COOLDOWN, MemoryConsolidation
from maxd.schedules.due import DueSlot
from maxd.schedules.models import ApprovalMode, ScheduleOut, ScheduleSpec
from maxd.store import db, migrations
from maxd.store.db import NewerDatabaseError
from maxd.store.goals import ScheduleStore
from maxd.store.policy import CATEGORIES, CategoryId, Choice, PolicyStore
from maxd.store.run_queue import MessageRun, enqueue

ALL_ALLOW: dict[CategoryId, Choice] = {item: "allow" for item in CATEGORIES}


def _schedule(env: Env, mode: ApprovalMode) -> ScheduleOut:
    spec = ScheduleSpec(
        prompt="contract schedule",
        kind="once",
        run_at=datetime.now(UTC) + timedelta(days=1),
        timezone="Etc/UTC",
        approval_mode=mode,
        enabled=True,
    )
    return ScheduleStore(env.settings.database_path).create(spec, datetime.now(UTC))


def _scheduled_run(env: Env, schedule: ScheduleOut) -> Handle:
    due = DueSlot(schedule, datetime.now(UTC))
    record = enqueue(
        env.settings.database_path,
        MessageRun(None, schedule.prompt, schedule.provider, schedule.approval_mode, due),
    )
    assert record is not None
    run = RunContext(
        record.id,
        schedule.approval_mode,
        schedule.id,
        ConversationTaint(False),
        start_rule=record.start_rule,
    )
    return Handle(run, env.tokens.mint(run), record.conversation_id)


async def _send_probe(env: Env, handle: Handle, want: str) -> None:
    env.driver.label = "Send reply"
    assert not (await env.call(handle, "desktop_look", {})).is_error
    task = asyncio.create_task(
        env.call(handle, "desktop_act", {"steps": [{"action": "click", "ref": "a1"}]})
    )
    pending = await env.await_card(task, handle)
    if want == "ask":
        assert pending is not None and pending.categories == ("desktop_control", "send")
        await env.decide(pending.id, False)
        assert (await task).is_error
        return
    assert pending is None
    result = await task
    if want == "block":
        assert result.is_error and "Blocked by permissions: send" in result.text
    else:
        assert not result.is_error, result


async def _scheduled(env: Env) -> None:
    """The schedule's own mode decides, under the same policy."""
    env.write_policy({**ALL_ALLOW, "send": "inherit"})
    await _send_probe(env, _scheduled_run(env, _schedule(env, "full_auto")), "allow")
    await _send_probe(env, _scheduled_run(env, _schedule(env, "ask_risky")), "ask")
    env.write_policy({**ALL_ALLOW, "send": "block"})
    await _send_probe(env, _scheduled_run(env, _schedule(env, "full_auto")), "block")


async def _goal_made_schedule(env: Env) -> None:
    """A schedule the model creates is always Ask Risky."""
    env.write_policy({**ALL_ALLOW, "send": "inherit"})
    handle = env.new_run("full_auto")
    created = await env.call(
        handle,
        "schedule_create",
        {
            "prompt": "goal made contract",
            "kind": "once",
            "run_at": (datetime.now(UTC) + timedelta(days=1)).isoformat(),
            "timezone": "Etc/UTC",
        },
    )
    assert not created.is_error, created
    schedules = ScheduleStore(env.settings.database_path).list(None)
    [schedule] = [row for row in schedules if row.prompt == "goal made contract"]
    assert schedule.approval_mode == "ask_risky"
    # Its run asks for Send under Inherit, whatever the chat's mode was.
    await _send_probe(env, _scheduled_run(env, schedule), "ask")


async def _consolidation(env: Env) -> None:
    """The nightly tidy honors Memory Block and Ask through the broker."""
    consolidation = MemoryConsolidation(env.data_dir, env.files, env.policy, COOLDOWN)
    registry = consolidation_registry(consolidation, env.gate)
    launched: list[str] = []

    async def launch(text: str) -> None:
        launched.append(text)

    def start(text: str) -> asyncio.Task[None]:
        return asyncio.create_task(launch(text))

    consolidation.start_with(start, None)
    env.write_policy({**ALL_ALLOW, "memory": "block"})
    consolidation.changed(MEMORY_BUDGET_BYTES + 1)
    assert launched == [], "a Memory Block dispatched the tidy"
    for choice in ("ask", "block"):
        env.write_policy({**ALL_ALLOW, "memory": choice})
        run = env.new_run("full_auto")
        task = asyncio.create_task(
            registry.call(run.run, "memory_write", {"file": "memory", "content": "tidy\n"})
        )
        pending = await env.await_card(task, run)
        if choice == "ask":
            assert pending is not None and pending.categories == ("memory",)
            await env.decide(pending.id, False)
            assert (await task).is_error
        else:
            assert pending is None
            result = await task
            assert result.is_error and "Blocked by permissions: memory" in result.text


def test_scheduled_goal_and_consolidation(tmp_path: Path, browser: Path, page: Page) -> None:
    async def scenario() -> None:
        env = Env(tmp_path / "scheduled", browser, page.url, None)
        async with env.open():
            await _scheduled(env)
            await _goal_made_schedule(env)
            await _consolidation(env)

    asyncio.run(scenario())


def test_fresh_store_is_all_inherit(tmp_path: Path, browser: Path, page: Page) -> None:
    async def scenario() -> None:
        env = Env(tmp_path / "fresh", browser, page.url, None)
        async with env.open():
            assert set((await env.choices()).values()) == {"inherit"}
            for category in CATEGORIES:
                assert env.raw_choice(category) == b"inherit"

    asyncio.run(scenario())


@pytest.mark.parametrize("written_by", [15, 21])
def test_migrations_preserve_choices(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, written_by: int
) -> None:
    """(e) A store the stable (15) or pre-run_commands (21) engine wrote.

    The seven choices stored then survive migration to the current
    schema; ``run_commands`` arrives as Inherit, since its choice
    cannot exist before migration 22.
    """
    path = tmp_path / "maxd.sqlite3"
    shipped = migrations.MIGRATIONS
    monkeypatch.setattr(migrations, "MIGRATIONS", shipped[:written_by])
    db.initialize_database(path)
    seven: dict[str, str] = {
        "web_browsing": "block",
        "desktop_control": "ask",
        "memory": "block",
        "payment": "ask",
        "send": "block",
        "delete": "ask",
        "system_settings": "block",
    }
    assignments = ", ".join(f'"{name}" = ?' for name in seven)
    with sqlite3.connect(path) as connection, connection:
        connection.execute(
            f"UPDATE permission_policy SET {assignments}, revision = 7 WHERE id = 1",
            tuple(seven.values()),
        )
    monkeypatch.setattr(migrations, "MIGRATIONS", shipped)
    db.initialize_database(path)
    policy = PolicyStore(path).read()
    assert policy.revision == 7
    for name, choice in seven.items():
        assert policy.choice_for(cast(CategoryId, name)) == choice
    assert policy.choice_for("run_commands") == "inherit"


def test_downgrade_is_refused(tmp_path: Path) -> None:
    """An engine older than the store refuses it, untouched."""
    path = tmp_path / "maxd.sqlite3"
    db.initialize_database(path)
    with sqlite3.connect(path) as connection, connection:
        connection.execute("UPDATE permission_policy SET send = 'block', revision = 3 WHERE id = 1")
        connection.execute(f"PRAGMA user_version = {len(migrations.MIGRATIONS) + 1}")
    # A new process has no init cache; a copied file (new inode) is
    # checked the same way.
    copied = tmp_path / "downgrade.sqlite3"
    shutil.copy(path, copied)
    wal = path.with_suffix(".sqlite3-wal")
    if wal.exists():
        shutil.copy(wal, copied.with_suffix(".sqlite3-wal"))
    with pytest.raises(NewerDatabaseError):
        db.initialize_database(copied)
    with sqlite3.connect(path) as connection:
        row = connection.execute(
            "SELECT send, revision FROM permission_policy WHERE id = 1"
        ).fetchone()
    assert row == ("block", 3)


def test_wal_copy_preserves_choices(tmp_path: Path, browser: Path, page: Page) -> None:
    """(g) replaced: copy main file plus -wal while the engine runs."""

    async def scenario() -> None:
        env = Env(tmp_path / "wal", browser, page.url, None)
        async with env.open():
            await env.set_choice("send", "block")
            await env.set_choice("memory", "ask")
            # Hold a connection open so the last writes stay in -wal,
            # as they may when the app backs the folder up mid-run.
            held = sqlite3.connect(env.settings.database_path)
            held.execute("UPDATE permission_policy SET revision = revision + 1 WHERE id = 1")
            held.commit()
            wal = env.settings.database_path.with_suffix(".sqlite3-wal")
            assert wal.exists() and wal.stat().st_size > 0
            copied = Env(
                copy_folder(env.data_dir, tmp_path / "wal-copy"),
                browser,
                page.url,
                env.credentials,
            )
            held.close()
            async with copied.open():
                assert await copied.choices() == await env.choices()
                for category in CATEGORIES:
                    assert copied.raw_choice(category) == env.raw_choice(category)
                choices = await copied.choices()
                await copied.expect_probe(copied.new_run("full_auto"), "send", choices, "full_auto")

    asyncio.run(scenario())


def test_subprocess_restart(tmp_path: Path, browser: Path, page: Page) -> None:
    """The one subprocess restart: a new process on the same folder."""

    async def setup() -> Env:
        env = Env(tmp_path / "subprocess", browser, page.url, None)
        async with env.open():
            await env.set_choice("desktop_control", "block")
        return env

    env = asyncio.run(setup())
    script = (
        "import asyncio, sys\n"
        "from pathlib import Path\n"
        "from contract.harness import Env\n"
        "from contract.doubles import Credentials\n"
        "from cryptography.hazmat.primitives.asymmetric import ec\n"
        "async def main():\n"
        "    key = ec.generate_private_key(ec.SECP256R1())\n"
        "    creds = Credentials(sys.argv[3], int(sys.argv[4]), key)\n"
        "    env = Env(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[5], creds)\n"
        "    async with env.open():\n"
        "        assert env.raw_choice('desktop_control') == b'block'\n"
        "        choices = await env.choices()\n"
        "        run = env.new_run('full_auto')\n"
        "        await env.expect_probe(run, 'desktop_control', choices, 'full_auto')\n"
        "    print('subprocess restart ok')\n"
        "asyncio.run(main())\n"
    )
    engine = Path(__file__).resolve().parents[2]
    environment = {
        **os.environ,
        "PYTHONPATH": f"{engine / 'src'}:{engine / 'tests'}",
    }
    done = subprocess.run(
        [
            sys.executable,
            "-c",
            script,
            str(env.data_dir),
            str(browser),
            env.credentials.token,
            str(env.credentials.device_id),
            page.url,
        ],
        capture_output=True,
        text=True,
        timeout=120,
        env=environment,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert "subprocess restart ok" in done.stdout
