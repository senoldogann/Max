"""How the gate reads a shell command line (task 321)."""

from pathlib import Path

import pytest

from maxd.agent.tools.shell import shell_categories
from maxd.hands.shell_class import classify_command, operands_inside, untainting


@pytest.mark.parametrize(
    "command",
    [
        "echo hello",
        "ls -la notes",
        "cat notes.txt",
        "grep -rn TODO src",
        "tail -n 20 log.txt",
        "jq -r .name package.json",
        "date +%Y",
        "jq '.[0]' data.json",
        "grep -e 'a*b' notes.txt",
        "pwd",
    ],
)
def test_a_simple_allowlisted_command_is_safe(command: str) -> None:
    found = classify_command(command)
    assert found.kind == "safe", command
    assert shell_categories(found) == ()


@pytest.mark.parametrize(
    "command",
    [
        # Compound lines, substitutions, redirects, heredocs and
        # background jobs are never safe.
        "echo $HOME",
        "echo hi; ls",
        "ls | wc -l",
        "echo hi > out.txt",
        "cat < in.txt",
        "cat <<EOF",
        "echo `whoami`",
        "echo $(whoami)",
        'echo "$(whoami)"',
        "ls && pwd",
        "ls &",
        "echo a\nls",
        "(ls)",
        "{ ls }",
        "echo \\x",
        # Environment assignments and wrappers.
        "FOO=1 ls",
        "nohup ls",
        "setsid ls",
        "disown",
        "env ls",
        "=ls",
        # A quoted or pathed command name is not a bare name.
        "'ls'",
        "l''s",
        "/bin/ls",
        # Not on the list.
        "awk '{print}' f",
        "less f",
        "more f",
        "printenv",
        "python3 script.py",
        "git status",
        "find . -name x",
        "rg foo",
        # On the list, with a flag the list does not name exactly.
        "tail -f log",
        "tail -fn5 log",
        "tail --follow log",
        "tail --fol log",
        "ls --color=always",
        "cat -v f",
        "grep --context=3 x f",
        "head -n5 f",
        # A tab or another control character.
        "ls\t-la",
        "ls \x1b[2J",
        # Unbalanced quote: not one simple command.
        "echo 'oops",
    ],
)
def test_anything_else_is_run_commands(command: str) -> None:
    found = classify_command(command)
    assert found.kind in ("command", "osascript"), command
    assert "run_commands" in shell_categories(found)


@pytest.mark.parametrize(
    "command",
    [
        # Review finding 1: getopt_long abbreviations and rg's hostname-bin.
        "sort --buffer-size=100K --compress=/bin/sh -T /tmp notes.txt",
        "sort --outp=written notes.txt",
        "base64 -d -i notes.txt --out=written",
        "rg --hostname-bin=/bin/sh --hyperlink-format=default x .",
        # Review finding 8: file --compile and tree -R write files.
        "file --comp -m x",
        "tree -R",
        "find . -delete",
        "find . -exec rm {} +",
        "fd -x rm",
    ],
)
def test_review_writes_and_runs_through_flags_are_never_safe(command: str) -> None:
    assert classify_command(command).kind != "safe", command


@pytest.mark.parametrize(
    "command",
    # Review finding 6: zsh feeds a folder's file names to these as flags.
    ["sort *", "rg foo *", "cat *.txt", "grep x [a]*", "ls ~", "cat ~/notes", "ls **/x"],
)
def test_review_globs_are_never_safe(command: str) -> None:
    assert classify_command(command).kind != "safe", command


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
        "c''url https://x",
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
    [
        "osascript -e 'beep'",
        "osascript -l JavaScript x.js",
        "/usr/bin/osascript -e 1",
        # Review finding 5: quoting and globs around the name.
        "o''sascript -l JavaScript -e 1",
        '"osascript" -e 1',
        "\\osascript -e 1",
        "/usr/bin/osascr?pt -e 1",
        "/usr/bin/osa*t -e 1",
        "/usr/bin/s?do -n true",
        "$'\\x6fsascript' -e 1",
    ],
)
def test_osascript_is_its_own_kind(command: str) -> None:
    found = classify_command(command)
    assert found.kind == "osascript", command
    assert shell_categories(found) == ("run_commands",)


@pytest.mark.parametrize(
    "command",
    [
        "sudo rm -rf /",
        "ls; sudo reboot",
        "echo x | /usr/bin/sudo tee f",
        "(sudo ls)",
        # Review finding 5: quoting around the name.
        "s''udo -n true",
        "\\sudo ls",
        "s\\udo ls",
        '"sudo" ls',
        "'/usr/bin/sudo' ls",
    ],
)
def test_sudo_is_refused(command: str) -> None:
    assert classify_command(command).kind == "refused", command


def test_a_word_that_only_contains_sudo_is_not_sudo() -> None:
    assert classify_command("echo pseudo").kind == "safe"


def test_operands_must_resolve_inside_the_workspace() -> None:
    workspace = Path("/w")
    links = {"/w/link": "/etc/passwd"}

    def resolve(path: str) -> str:
        normal = str(Path(path).resolve(strict=False)) if path.startswith("/") else path
        return links.get(normal, normal)

    def inside(command: str, cwd: str) -> bool:
        found = classify_command(command)
        assert found.kind == "safe", command
        return operands_inside(found.words, Path(cwd), workspace, resolve)

    assert inside("cat notes.txt", "/w")
    assert inside("grep -rn TODO src", "/w/sub")
    assert inside("head -n 5 a", "/w")
    assert not inside("cat /etc/hosts", "/w")
    assert not inside("cat ../secret", "/w")
    assert not inside("ls", "/Users/owner")
    assert not inside("cat link", "/w")
    assert not inside("jq -r . /w/../x", "/w")


@pytest.mark.parametrize(
    ("command", "expected"),
    [("pwd", True), ("ls -la", True), ("date +%Y", True), ("cat notes", False)],
)
def test_only_a_few_auto_run_commands_leave_the_chat_untainted(
    command: str, expected: bool
) -> None:
    assert untainting(classify_command(command)) is expected
    assert not untainting(classify_command("python3 -V"))
