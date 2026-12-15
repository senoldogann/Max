"""Safe-class gaps closed before taint (task 589, from review-424-r2).

Every shell_run asks today, so these gaps are latent; they go live once
taint (task 319) lets ``safe`` commands run without a card. The orphan
sweep itself is macOS-only (responsible pids); its pure selection and
the runner's wiring of it run here, the real sweep in
``tests/integration/test_shell_mac_task589.py``.
"""

import asyncio
import contextlib
import os
import signal
import stat
from pathlib import Path

import pytest

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.shell import ShellTools
from maxd.shell import responsible as responsible_module
from maxd.shell import runner as runner_module
from maxd.shell.classify import classify_shell
from maxd.shell.env_filter import SAFE_PATH
from maxd.shell.orphans import Anchor, OrphanTargets, ProcessEntry, orphan_targets
from maxd.shell.runner import ShellRunner
from maxd.shell.sandbox import sandbox_profile
from support.gates import FullAutoGate
from support.waits import HANG_GUARD_SECONDS
from unit.test_shell_review424_r5 import assert_dead, fake_helper_runner


@pytest.mark.parametrize(
    "command",
    [
        "sort --out=v",
        "sort --outp v a",
        "sort --files0=list",
        "sort --compress-prog=sh a",
        "base64 -i a --out=b",
        "tree --out x",
        "file --comp m",
        "uniq a b",
        "uniq -c a b",
        # xxd reads each word by its first letter: -ps is -p, not -s
        # taking ``in`` as its value, so ``out`` is written.
        "xxd -ps in out",
        "xxd -p in out",
        # base64's second positional (or -i's value plus one) is an
        # output file on some builds.
        "base64 -i a b",
        "base64 a b",
        # mdls's -plist FILE writes the attributes to FILE; its options
        # take a single dash, so -p and any -p... word is a writer
        # (review-531-r1).
        "mdls -plist out /",
        "mdls -p out /",
        "mdls -plist=out /",
        # uniq and xxd stop parsing options at their first positional,
        # so a dash word after it is the output file (review-531-r1).
        "uniq in -x.zsh",
        "uniq in -c",
        "xxd in -c",
    ],
)
def test_writing_flags_and_output_positionals_are_not_safe(command: str) -> None:
    """review-424-r2 item 1 (task 589) and review-531-r1 2/3: long options
    match by any prefix getopt_long accepts, an output positional is
    never safe, and a dash word after uniq/xxd's first positional or a
    ``-p…`` word after mdls is the output file."""
    assert classify_shell(command).kinds == frozenset({"run_commands"})


@pytest.mark.parametrize(
    "command", ["uniq -c a", "uniq -f 2 a", "xxd -s 4 in", "xxd -s4 in", "base64 a", "sort a"]
)
def test_plain_reads_stay_safe(command: str) -> None:
    """review-424-r2 item 1 (task 589): the readers keep their safe form."""
    assert classify_shell(command).kinds == frozenset({"safe"})


_ANCHOR = Anchor(pid=500, started_us=1_000)


@pytest.mark.parametrize(
    ("table", "expected"),
    [
        # The anchor lives (held, killed last) and everything it is
        # responsible for is named, however orphaned (ppid and pgid
        # are not read at all).
        (
            [
                ProcessEntry(500, 500, 1_000),
                ProcessEntry(901, 500, 2_000),
                ProcessEntry(902, 500, 3_000),
                ProcessEntry(77, 1, 10),
            ],
            OrphanTargets(anchor_lives=True, orphans=(901, 902)),
        ),
        # The anchor alone: nothing left to kill but the anchor.
        ([ProcessEntry(500, 500, 1_000)], OrphanTargets(anchor_lives=True, orphans=())),
        # Anchor gone: whatever still names it is named, though macOS
        # by then answers each orphan's own pid instead.
        (
            [ProcessEntry(901, 500, 2_000), ProcessEntry(78, 300, 2_500)],
            OrphanTargets(anchor_lives=False, orphans=(901,)),
        ),
        # A process started before the anchor is not the job's.
        ([ProcessEntry(903, 500, 999)], OrphanTargets(anchor_lives=False, orphans=())),
        # The anchor's pid reused by a stranger at 5000: the stranger
        # is not held, and it and what started after it are spared,
        # earlier orphans not.
        (
            [
                ProcessEntry(500, 500, 5_000),
                ProcessEntry(901, 500, 2_000),
                ProcessEntry(904, 500, 6_000),
            ],
            OrphanTargets(anchor_lives=False, orphans=(901,)),
        ),
        # maxd itself is never named.
        ([ProcessEntry(42, 500, 2_000)], OrphanTargets(anchor_lives=False, orphans=())),
    ],
)
def test_orphan_selection_by_responsible_pid(
    table: list[ProcessEntry], expected: OrphanTargets
) -> None:
    """review-424-r2 item 2 (task 589): a double fork plus setsid left
    both the parent chain and the group, so a timeout never found it;
    the responsible pid does, and a reused anchor pid names nobody new.
    On a real Mac the sweep then found nothing, because the tree kill
    had already taken the anchor and the kernel names a dead anchor
    nowhere: the live anchor is told apart, to be held until last."""
    assert orphan_targets(_ANCHOR, table, frozenset({42})) == expected


_DOUBLE_FORK = """python3 -c '
import os
if os.fork():
    os._exit(0)
os.setsid()
if os.fork():
    os._exit(0)
null = os.open("/dev/null", os.O_RDWR)
for fd in (0, 1, 2):
    os.dup2(null, fd)
with open("{marker}.tmp", "w") as out:
    out.write(str(os.getpid()))
os.rename("{marker}.tmp", "{marker}")
os.execvp("sleep", ["sleep", "300"])
'; sleep 30"""


def _running(pid: int) -> bool:
    """Alive and not a zombie (Linux reads /proc; elsewhere launchd
    reaps an orphan at once)."""
    stat_file = Path(f"/proc/{pid}/stat")
    if stat_file.parent.parent.is_dir() and Path("/proc/self").exists():
        try:
            return stat_file.read_text().rsplit(")", 1)[1].split()[0] != "Z"
        except (OSError, IndexError):
            return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def _orphan(marker: Path) -> int | None:
    return int(marker.read_text()) if marker.exists() else None


def test_a_timeout_kills_a_double_forked_setsid_orphan(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """review-424-r2 item 2 (task 589): a double fork plus setsid that
    closed its stdio survived a timeout. The runner reads the anchor at
    spawn and sweeps by responsible pid; the macOS table is stood in
    for here, naming the real orphan responsible to the anchor."""
    marker = tmp_path / "orphan.pid"
    anchor = Anchor(pid=999_999, started_us=0)

    def table() -> tuple[ProcessEntry, ...]:
        orphan = _orphan(marker)
        if orphan is None:
            return ()
        return (ProcessEntry(orphan, anchor.pid, 1),) if _running(orphan) else ()

    real_sweep = responsible_module.sweep_orphans

    def find(_pid: int) -> Anchor:
        return anchor

    def sweep(found: Anchor) -> bool:
        return real_sweep(found, table)

    monkeypatch.setattr(runner_module, "find_anchor", find)
    monkeypatch.setattr(runner_module, "sweep_orphans", sweep)
    runner = fake_helper_runner(tmp_path)

    async def scenario() -> None:
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            outcome = await runner.run(
                command=_DOUBLE_FORK.format(marker=marker),
                cwd=tmp_path,
                timeout_seconds=2,
                background=False,
                tainted=True,
                live=lambda: True,
                owner="chat",
            )
        assert outcome.timed_out

    try:
        asyncio.run(scenario())
        orphan = _orphan(marker)
        assert orphan is not None
        assert_dead(orphan)
    finally:
        orphan = _orphan(marker)
        if orphan is not None:
            with contextlib.suppress(ProcessLookupError):
                os.kill(orphan, signal.SIGKILL)


_ECHO_SHELL = """#!/bin/sh
printf 'args=%s\\n' "$*"
printf 'path=%s\\n' "$PATH"
"""


def _shell_tools(tmp_path: Path) -> ShellTools:
    base = fake_helper_runner(tmp_path)
    shell = tmp_path / "echo-shell"
    shell.write_text(_ECHO_SHELL, encoding="utf-8")
    shell.chmod(shell.stat().st_mode | stat.S_IXUSR)
    home = tmp_path / "home"
    runner = ShellRunner(
        helper_path=base.helper,
        home=home,
        data_dir=home / "data",
        shell_path=str(shell),
        sandbox_exec="/usr/bin/sandbox-exec",
        login_env={"HOME": str(home), "PATH": f"{tmp_path}/bin:/usr/bin:/bin"},
    )
    return ShellTools(FullAutoGate(), runner, home, home / "data", tainted=lambda run: False)


@pytest.mark.parametrize(
    ("command", "args", "path"),
    [
        ("ls", "-f -c ls", SAFE_PATH),
        ("python3 x.py", "-c python3 x.py", "{tmp}/bin:/usr/bin:/bin"),
    ],
)
def test_a_safe_command_reads_no_startup_file_and_a_pinned_path(
    tmp_path: Path, command: str, args: str, path: str
) -> None:
    """review-424-r2 item 3 (task 589): a safe ``ls`` ran under the
    owner's startup files and PATH, so ``~/.zshenv`` or a ``~/bin/ls``
    stood in for the reader the classification allowed."""
    tools = _shell_tools(tmp_path)
    run = RunContext("current-run", "full_auto", None, "fixture-chat", ConversationTaint(False))
    result = asyncio.run(tools.registry().call(run, "shell_run", {"command": command}))
    assert f"args={args}" in result.text
    assert f"path={path.format(tmp=tmp_path)}" in result.text


@pytest.mark.parametrize(
    "store",
    [
        ".docker",
        ".kube",
        ".git-credentials",
        ".config/op",
        ".config/gcloud",
        ".pypirc",
        ".cargo/credentials.toml",
        # review-531-r1 5: the Codex, Vault, Postgres, Copilot,
        # Terraform, Azure, RubyGems, Hub, Yarn and Maven stores.
        ".codex/auth.json",
        ".vault-token",
        ".pgpass",
        ".config/github-copilot",
        ".terraform.d/credentials.tfrc.json",
        ".azure",
        ".gem/credentials",
        ".config/hub",
        ".yarnrc.yml",
        ".m2/settings.xml",
        # review-531-r2: OpenCode, configstore, Wrangler, rclone, s3cmd.
        ".local/share/opencode/auth.json",
        ".config/configstore",
        ".wrangler",
        ".config/.wrangler",
        ".config/rclone",
        ".s3cfg",
    ],
)
def test_more_credential_stores_are_sealed(tmp_path: Path, store: str) -> None:
    """review-424-r2 item 4 (task 589) and review-531-r1 5: Docker,
    Kubernetes, git, 1Password, gcloud, PyPI, Cargo, Codex, Vault,
    Postgres, Copilot, Terraform, Azure, RubyGems, Hub, Yarn and Maven
    credentials were readable from the shell."""
    home = tmp_path / "home"
    profile = sandbox_profile(home, home / "data", (), tainted=False)
    sealed = next(line for line in profile.splitlines() if "subpath" in line)
    assert f'(subpath "{home / store}")' in sealed


def test_the_sweep_reports_an_unreadable_table() -> None:
    """review-424-r2 item 2 (task 589): without a table nothing is
    verified, so a possible survivor is reported."""
    assert responsible_module.sweep_orphans(_ANCHOR, lambda: None)
