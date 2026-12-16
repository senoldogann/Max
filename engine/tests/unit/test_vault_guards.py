"""Vault guards: maxd refuses to start with password debug logging, and
Playwright tracing is never enabled (task 310, docs/vault.md section (b)).

A trace or a ``pw:`` debug namespace would carry a filled secret out of
the engine, so both are guarded here rather than trusted to review.
"""

from pathlib import Path

import pytest

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.vault.debug_guard import debug_enables_password_logging


def test_debug_with_a_pw_namespace_refuses_to_start(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEBUG", "pw:api")
    assert debug_enables_password_logging()
    monkeypatch.setenv("DEBUG", "foo,pw:browser")
    assert debug_enables_password_logging()


def test_debug_wildcards_that_match_pw_refuse_to_start(monkeypatch: pytest.MonkeyPatch) -> None:
    # The debug package enables every namespace for "*", and "pw*"
    # matches every pw: namespace; "*,-foo" still enables them, since
    # only "foo" is disabled.
    for value in ("*", "pw*", "pw:*,other", "*,-foo", "foo,*"):
        monkeypatch.setenv("DEBUG", value)
        assert debug_enables_password_logging(), value


def test_debug_that_disables_pw_is_allowed(monkeypatch: pytest.MonkeyPatch) -> None:
    # A disable pattern takes the pw: namespaces back out.
    monkeypatch.setenv("DEBUG", "*,-pw:*")
    assert not debug_enables_password_logging()
    monkeypatch.setenv("DEBUG", "pw:*,-pw:api")
    assert debug_enables_password_logging()  # pw:browser is still on


def test_pwdebug_refuses_to_start(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DEBUG", raising=False)
    monkeypatch.setenv("PWDEBUG", "1")
    assert debug_enables_password_logging()
    monkeypatch.setenv("PWDEBUG", "console")
    assert debug_enables_password_logging()
    monkeypatch.setenv("PWDEBUG", "")
    assert not debug_enables_password_logging()
    monkeypatch.delenv("PWDEBUG", raising=False)
    assert not debug_enables_password_logging()


def test_debug_without_pw_is_allowed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEBUG", "maxd:*,other")
    assert not debug_enables_password_logging()
    monkeypatch.delenv("DEBUG", raising=False)
    assert not debug_enables_password_logging()


def test_playwright_tracing_is_never_enabled() -> None:
    """No ``start_tracing`` call anywhere in the engine source."""
    src = Path(__file__).parents[2] / "src" / "maxd"
    offenders = [
        str(path)
        for path in sorted(src.rglob("*.py"))
        if "start_tracing" in path.read_text(encoding="utf-8")
        or "tracing.start" in path.read_text(encoding="utf-8")
    ]
    assert offenders == []


def test_debug_env_is_only_read_by_the_guard() -> None:
    """DEBUG is read in exactly one place, so no other path can re-enable it."""
    src = Path(__file__).parents[2] / "src" / "maxd"
    readers = [
        str(path.relative_to(src))
        for path in sorted(src.rglob("*.py"))
        if '"DEBUG"' in path.read_text(encoding="utf-8")
    ]
    assert readers == ["vault/debug_guard.py"]


def test_debug_with_every_known_pw_namespace_disabled_still_refuses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Disabling each known pw: namespace one by one must not smuggle
    # a broad pattern past the guard: "*" still enables a future
    # pw: namespace the fixed list does not know, and the made-up
    # probe namespace catches it (second review, finding 9).
    disables = ",".join(
        f"-pw:{name}"
        for name in (
            "adb",
            "android",
            "api",
            "browser",
            "channel",
            "cli",
            "dispatcher",
            "electron",
            "frame",
            "headless",
            "mcp",
            "page",
            "protocol",
            "server",
            "tools",
        )
    )
    monkeypatch.setenv("DEBUG", f"*,-pw:,{disables}")
    assert debug_enables_password_logging()
    # Disabling the whole pw: family takes the probe out too.
    monkeypatch.setenv("DEBUG", "*,-pw:*")
    assert not debug_enables_password_logging()


def test_debugp_presence_refuses_to_start(monkeypatch: pytest.MonkeyPatch) -> None:
    # Playwright's transport prints every protocol message when
    # DEBUGP is present, even empty: the fill's callFunctionOn
    # argument is the secret (third review, item 1).
    monkeypatch.delenv("DEBUG", raising=False)
    monkeypatch.delenv("PWDEBUG", raising=False)
    monkeypatch.setenv("DEBUGP", "")
    assert debug_enables_password_logging()
    monkeypatch.setenv("DEBUGP", "1")
    assert debug_enables_password_logging()
    monkeypatch.delenv("DEBUGP", raising=False)
    assert not debug_enables_password_logging()


def test_repr_of_a_run_never_shows_a_filled_secret() -> None:
    # Printing a RunContext or its activity — a pytest assertion, a
    # %r log line, a traceback with locals — must not show a filled
    # password (third review, item 2).
    run = RunContext("run-1", "full_auto", None, "fixture-chat", ConversationTaint(False))
    run.activity.add_secret("canary-password-310")
    assert "canary-password-310" not in repr(run)
    assert "canary-password-310" not in repr(run.activity)


def test_node_options_inspect_refuses_to_start(monkeypatch: pytest.MonkeyPatch) -> None:
    """Task 359: the Playwright driver is a Node process inheriting
    NODE_OPTIONS; --inspect opens its inspector, which can read the
    protocol messages carrying a filled secret, so maxd refuses to
    start with it, next to the DEBUG check."""
    monkeypatch.delenv("DEBUG", raising=False)
    monkeypatch.delenv("PWDEBUG", raising=False)
    monkeypatch.delenv("DEBUGP", raising=False)
    for value in (
        "--inspect",
        "--inspect=9229",
        "--inspect=127.0.0.1:9229",
        "--inspect-brk",
        "--inspect-brk=9229",
        "--max-old-space-size=4096 --inspect",
        # Quoted flag (security review of #516): NODE_OPTIONS='"--inspect=9229"'
        '"--inspect=9229"',
        "'--inspect'",
    ):
        monkeypatch.setenv("NODE_OPTIONS", value)
        assert debug_enables_password_logging(), value
    for value in ("", "--max-old-space-size=4096", "--require=./inspect.js"):
        monkeypatch.setenv("NODE_OPTIONS", value)
        assert not debug_enables_password_logging(), value
    monkeypatch.delenv("NODE_OPTIONS", raising=False)
    assert not debug_enables_password_logging()


def test_node_options_inspect_with_mid_token_quotes_refuses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """review-516-r2: the guard stripped quotes only at the token ends,
    while Node removes every '"' in NODE_OPTIONS and reads \\x as x
    inside quotes; '--ins"pect"' and '"--insp\\ect=9229"' reached the
    driver as --inspect and maxd still started."""
    monkeypatch.delenv("DEBUG", raising=False)
    monkeypatch.delenv("PWDEBUG", raising=False)
    monkeypatch.delenv("DEBUGP", raising=False)
    for value in ('--ins"pect"', '"--insp\\ect=9229"', '--max-old-space-size=1 "--inspect-b"rk'):
        monkeypatch.setenv("NODE_OPTIONS", value)
        assert debug_enables_password_logging(), value
    monkeypatch.setenv("NODE_OPTIONS", '--require="./in spect.js"')
    assert not debug_enables_password_logging()
