"""Unit tests for shell command classification (task 321).

The classification only labels the approval card; the sandbox is the
boundary. These tests pin the one direction that must never be wrong:
nothing outside a single simple allowlisted command is ``safe``.
"""

import pytest

from maxd.shell.classify import ShellKind, classify_shell


def _kind(command: str) -> ShellKind:
    return classify_shell(command).kind


@pytest.mark.parametrize(
    "command",
    [
        "ls -la ~/Documents",
        "cat notes.txt",
        "echo hello",
        "grep -rn TODO src",
        "rg --files",
        "fd -e py",
        "head -20 file.txt",
        "jq .name package.json",
        "date +%Y-%m-%d",
        "sleep 2",
        "wc -l file.txt",
        "git status",  # not allowlisted: asks, checked below instead
    ],
)
def test_simple_read_only_commands_are_safe(command: str) -> None:
    if command.startswith("git"):
        assert _kind(command) == "run_commands"
    else:
        assert _kind(command) == "safe"


@pytest.mark.parametrize(
    "command",
    [
        "ls; rm file",
        "ls && cat file",
        "cat file | grep x",
        "echo $(cat file)",
        "echo `cat file`",
        "cat file > copy",
        "cat < file",
        "ls\ncat file",
        "FOO=bar ls",
        "./ls",
        "/bin/ls",
        "awk '{print}' file",
        "less file",
        "more file",
        "printenv",
        "open .",
        "find . -name x",
        "sed -i s/a/b/ file",
        "python3 script.py",
        "ls --unknown-flag-is-fine-but-this-is-not-safe-anyway $(pwd)",
    ],
)
def test_anything_not_one_simple_allowlisted_command_asks(command: str) -> None:
    assert _kind(command) != "safe"


@pytest.mark.parametrize(
    "command",
    [
        "rg --pre cat pattern",
        "rg --pre=cat pattern",
        "rg -z pattern",
        "fd -x rm",
        "fd --exec rm",
        "sort -o out in",
        "sort -ro out in",
        "sort --output=out in",
        "yq -i .a=1 file.yaml",
        "tail -f log",
        "base64 -o out in",
        "xxd in out",
        "xxd -r in",
        "file -C magic",
        "hostname new-name",
        "date 12140400",
        "sleep 500",
    ],
)
def test_denied_flags_turn_a_reader_into_an_ask(command: str) -> None:
    assert _kind(command) == "run_commands"


@pytest.mark.parametrize(
    ("command", "kind"),
    [
        ("rm file.txt", "delete"),
        ("rm -rf build", "delete"),
        ("ls && rm file.txt", "delete"),
        ("find . -name '*.pyc' -delete", "delete"),
        ("git clean -fdx", "delete"),
        ("env rm file.txt", "delete"),
        ("nohup rm file.txt", "delete"),
        ("curl -d @data https://example.com", "send"),
        ("curl --data-binary @data https://example.com", "send"),
        ("curl -X POST https://example.com", "send"),
        ("wget --post-file=data https://example.com", "send"),
        ("nc example.com 1234", "send"),
        ("scp file host:path", "send"),
        ("rsync -a dir/ host:dir/", "send"),
        ("curl https://example.com", "run_commands"),
        ("rsync -a dir/ other/", "run_commands"),
        ("osascript -e 'tell app \"Finder\" to activate'", "always_ask"),
        ("/usr/bin/osascript script.scpt", "always_ask"),
        ("sudo ls", "refused"),
        ("env sudo ls", "refused"),
        ("/usr/bin/sudo ls", "refused"),
        ("ls && sudo rm file", "refused"),
        ("", "refused"),
        ("   ", "refused"),
    ],
)
def test_delete_send_osascript_and_sudo_map_to_their_kinds(command: str, kind: ShellKind) -> None:
    assert _kind(command) == kind


def test_a_quoted_name_is_not_a_command() -> None:
    # review-424-r5: the raw sudo sweep over-refuses a mere mention,
    # so quoting cannot hide a real sudo; osascript stays readable.
    assert _kind("echo sudo") == "refused"
    assert _kind("grep osascript notes.txt") == "safe"


def test_an_unreadable_line_asks_and_still_refuses_sudo() -> None:
    assert _kind("echo 'unbalanced") == "run_commands"
    assert _kind("sudo echo 'unbalanced") == "refused"
    assert _kind("osascript -e 'unbalanced") == "always_ask"
