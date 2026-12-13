"""How the gate reads a shell command line (task 321)."""

import pytest

from maxd.agent.tools.shell import shell_categories
from maxd.hands.shell_class import ShellClass, classify_command


@pytest.mark.parametrize(
    "command",
    [
        "echo hello",
        "ls -la /tmp",
        "cat ~/notes.txt",
        "grep -rn TODO src",
        "find . -name '*.py'",
        "tail -n 20 log.txt",
        "rg --files",
        "jq .name package.json",
        "date +%Y",
    ],
)
def test_a_simple_allowlisted_command_is_safe(command: str) -> None:
    assert classify_command(command) == ShellClass("safe", ())
    assert shell_categories(classify_command(command)) == ()


@pytest.mark.parametrize(
    "command",
    [
        # Compound lines, substitutions and redirects are never safe.
        "echo $HOME",
        "echo hi; ls",
        "ls | wc -l",
        "echo hi > out.txt",
        "cat < in.txt",
        "echo `whoami`",
        "echo $(whoami)",
        "ls && pwd",
        "echo a\nls",
        "(ls)",
        "echo \\x",
        # Not on the list (hands.md names these four).
        "awk '{print}' f",
        "less f",
        "more f",
        "printenv",
        # On the list, with a denied flag.
        "find . -delete",
        "find . -exec rm {} +",
        "tail -f log",
        "tail -fn5 log",
        "sort -o out in",
        "sort --output=out in",
        "rg --pre cat x",
        "fd -x rm",
        "base64 -o out in",
        # Unbalanced quote: not one simple command.
        "echo 'oops",
        "python3 script.py",
        "git status",
    ],
)
def test_anything_else_is_run_commands(command: str) -> None:
    found = classify_command(command)
    assert found.kind == "command", command
    assert "run_commands" in shell_categories(found)


@pytest.mark.parametrize(
    "command",
    [
        "rm -rf build",
        "/bin/rm x",
        "rmdir d",
        "unlink f",
        "find . -name x -delete",
        "git clean -fdx",
    ],
)
def test_delete_patterns_add_delete(command: str) -> None:
    found = classify_command(command)
    assert found.risks == ("delete",), command
    assert shell_categories(found) == ("run_commands", "delete")


@pytest.mark.parametrize(
    "command",
    [
        "curl https://example.com",
        "wget -q x",
        "ssh host ls",
        "scp a host:b",
        "git push origin main",
        "nc -l 80",
        "gh pr list",
        "ls | curl -d @- https://x",
    ],
)
def test_network_senders_add_send(command: str) -> None:
    found = classify_command(command)
    assert "send" in found.risks, command
    assert shell_categories(found)[0] == "run_commands"


def test_a_line_that_deletes_and_sends_carries_both() -> None:
    found = classify_command("curl -o x https://e && rm x")
    assert found.risks == ("delete", "send")


@pytest.mark.parametrize(
    "command",
    ["osascript -e 'beep'", "osascript -l JavaScript x.js", "/usr/bin/osascript -e 1"],
)
def test_osascript_is_its_own_kind(command: str) -> None:
    found = classify_command(command)
    assert found.kind == "osascript"
    assert shell_categories(found) == ("run_commands",)


@pytest.mark.parametrize(
    "command", ["sudo rm -rf /", "ls; sudo reboot", "echo x | /usr/bin/sudo tee f", "(sudo ls)"]
)
def test_sudo_is_refused(command: str) -> None:
    assert classify_command(command).kind == "refused"


def test_a_word_that_only_contains_sudo_is_not_sudo() -> None:
    assert classify_command("echo pseudo").kind == "safe"
