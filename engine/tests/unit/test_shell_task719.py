"""Read-only system checks run without asking (task 719).

Found by the owner on 2026-12-16: "Bilgisayarımda yük ne durumda" made
Max ask twice for the two lines below, which only read the machine's
load. Each allowlisted system check stays safe only in its read form.
"""

import pytest

from maxd.shell.classify import classify_shell


@pytest.mark.parametrize(
    "command",
    [
        # The owner's two lines, verbatim.
        "uptime; sysctl -n hw.ncpu; memory_pressure | tail -1; "
        "top -l 1 -n 8 -o cpu -stats pid,command,cpu,mem | tail -n 20",
        "ps -Ao pcpu,pmem,comm -r | head -n 12",
        "ps aux",
        "vm_stat && iostat",
        "pmset -g batt",
        "diskutil list",
        "sysctl -a | grep cpu",
        "memory_pressure -Q",
    ],
)
def test_read_only_system_checks_are_safe(command: str) -> None:
    assert classify_shell(command).kinds == frozenset({"safe"})


@pytest.mark.parametrize(
    "command",
    [
        "ps -E",  # prints every process's environment
        "ps eww",
        "ps -Ae",
        "top",  # never ends
        "top -l 0",
        "top -l 50",
        "sysctl -w kern.maxfiles=1",
        "sysctl kern.maxfiles=1",
        "memory_pressure -l critical",
        "pmset sleepnow",
        "diskutil eraseDisk APFS x disk2",
        "ps aux | sh",
        "uptime; rm x",
        "ps aux > out",
        "uptime\nrm x",
        "ps $(echo aux)",
    ],
)
def test_writing_or_endless_forms_still_ask(command: str) -> None:
    assert "safe" not in classify_shell(command).kinds
