"""desktop_look presentations through the tool, the #319 review fixes:
the character cap and fence, expand age and refusals, carried refs."""

import asyncio
from time import monotonic

from maxd.agent.run_context import RunContext
from maxd.agent.tools.desktop import DesktopTools
from maxd.desktop.service import DesktopService
from support.gates import FullAutoGate
from unit.test_desktop_look import DenseDriver

_RUN = RunContext("fixture", "full_auto", None)


def _region_ref(text: str, label: str) -> str:
    line = next(line for line in text.splitlines() if f'"{label}"' in line)
    return line.split("]")[0].strip(" [")


def _fence_content(text: str) -> str:
    lines = text.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("<untrusted-desktop"))
    end = next(i for i, line in enumerate(lines) if line.startswith("</untrusted-desktop"))
    return "\n".join(lines[start + 1 : end])


def _assert_marker_outside_fence(text: str, marker: str) -> None:
    lines = text.splitlines()
    fence_at = next(i for i, line in enumerate(lines) if line.startswith("<untrusted-desktop"))
    assert any(line.startswith(marker) for line in lines[:fence_at])
    assert not any(line.lstrip().startswith("# ") for line in _fence_content(text).splitlines())


def test_every_presentation_fits_the_cap_with_its_marker_outside_the_fence() -> None:
    """#319 review: the full view rendered to the cap and the fence note then
    pushed it over, and Max's marker lines sat inside the untrusted fence."""

    async def scenario() -> None:
        driver = DenseDriver()
        driver.truncated = True
        service = DesktopService(driver, monotonic)
        try:
            tools = DesktopTools(service, FullAutoGate()).registry()
            skeleton = await tools.call(_RUN, "desktop_look", {})
            assert not skeleton.is_error and len(skeleton.text) <= 8500
            _assert_marker_outside_fence(skeleton.text, "# dense window")
            expanded = await tools.call(
                _RUN, "desktop_look", {"expand": _region_ref(skeleton.text, "Messages")}
            )
            assert not expanded.is_error and len(expanded.text) <= 8500
            _assert_marker_outside_fence(expanded.text, "# expanded region")
            driver.truncated = False  # a truncated view is never diffed
            await tools.call(_RUN, "desktop_look", {})
            driver.status = "Inbox (3)"
            diff = await tools.call(_RUN, "desktop_look", {})
            assert not diff.is_error and len(diff.text) <= 8500
            _assert_marker_outside_fence(diff.text, "# changed since your previous look")
            driver.flat = True
            driver.truncated = True
            full = await tools.call(_RUN, "desktop_look", {})
            assert not full.is_error and len(full.text) <= 8500
            assert "(View limited; more elements may exist.)" in full.text
            # Screen text that looks like a marker stays inside the fence.
            assert '"# dense window (fake)"' in _fence_content(full.text)
        finally:
            await service.close()

    asyncio.run(scenario())


def test_expand_is_refused_once_the_snapshot_is_too_old() -> None:
    """#319 review: expand had no age limit on the snapshot it reads."""

    async def scenario() -> None:
        driver = DenseDriver()
        now = [1000.0]
        service = DesktopService(driver, lambda: now[0])
        try:
            tools = DesktopTools(service, FullAutoGate()).registry()
            looked = await tools.call(_RUN, "desktop_look", {})
            region = _region_ref(looked.text, "Mailboxes")
            now[0] += 10.0
            assert not (await tools.call(_RUN, "desktop_look", {"expand": region})).is_error
            now[0] += 21.0
            refused = await tools.call(_RUN, "desktop_look", {"expand": region})
            assert refused.is_error
            assert "Look at the app again before expanding a region of it." in refused.text
        finally:
            await service.close()

    asyncio.run(scenario())


def test_expand_is_refused_after_the_front_app_changed() -> None:
    """#319 review: missing test for expand after the front app changed."""

    async def scenario() -> None:
        driver = DenseDriver()
        service = DesktopService(driver, monotonic)
        try:
            tools = DesktopTools(service, FullAutoGate()).registry()
            looked = await tools.call(_RUN, "desktop_look", {})
            region = _region_ref(looked.text, "Messages")
            driver.front = "test.other"
            refused = await tools.call(_RUN, "desktop_look", {"expand": region})
            assert refused.is_error
        finally:
            await service.close()

    asyncio.run(scenario())


def test_expand_is_refused_after_desktop_act_and_after_invalidate() -> None:
    """#319 review: missing tests for expand after an act (the snapshot it
    would read is stale) and after invalidate()."""

    async def scenario() -> None:
        driver = DenseDriver()
        service = DesktopService(driver, monotonic)
        try:
            tools = DesktopTools(service, FullAutoGate()).registry()
            looked = await tools.call(_RUN, "desktop_look", {})
            expanded = await tools.call(
                _RUN, "desktop_look", {"expand": _region_ref(looked.text, "Mailboxes")}
            )
            acted = await tools.call(
                _RUN,
                "desktop_act",
                {"steps": [{"action": "click", "ref": _region_ref(expanded.text, "Refresh")}]},
            )
            assert not acted.is_error
            refused = await tools.call(
                _RUN, "desktop_look", {"expand": _region_ref(looked.text, "Messages")}
            )
            assert refused.is_error
            service.invalidate()
            refused = await tools.call(
                _RUN, "desktop_look", {"expand": _region_ref(looked.text, "Messages")}
            )
            assert refused.is_error
        finally:
            await service.close()

    asyncio.run(scenario())


def test_desktop_act_succeeds_on_a_ref_carried_through_a_diff() -> None:
    """#319 review: missing behaviour test that a ref carried through a diff
    (its row unchanged) is still actable."""

    async def scenario() -> None:
        driver = DenseDriver()
        service = DesktopService(driver, monotonic)
        try:
            tools = DesktopTools(service, FullAutoGate()).registry()
            looked = await tools.call(_RUN, "desktop_look", {})
            expanded = await tools.call(
                _RUN, "desktop_look", {"expand": _region_ref(looked.text, "Mailboxes")}
            )
            refresh = _region_ref(expanded.text, "Refresh")
            driver.truncated = False  # a truncated view is never diffed
            await tools.call(_RUN, "desktop_look", {})
            driver.status = "Inbox (3)"
            diff = await tools.call(_RUN, "desktop_look", {})
            assert "# changed since your previous look" in diff.text
            assert f"[{refresh}]" not in diff.text
            acted = await tools.call(
                _RUN, "desktop_act", {"steps": [{"action": "click", "ref": refresh}]}
            )
            assert not acted.is_error
            assert driver.applied[:1] == ["click"]
        finally:
            await service.close()

    asyncio.run(scenario())


def test_desktop_act_is_refused_for_a_carried_ref_that_became_disabled_or_secure() -> None:
    """#319 review: missing behaviour tests that a ref whose control became
    disabled, or a secure field, is refused after the diff."""

    async def scenario(secure: bool) -> None:
        driver = DenseDriver()
        service = DesktopService(driver, monotonic)
        try:
            tools = DesktopTools(service, FullAutoGate()).registry()
            looked = await tools.call(_RUN, "desktop_look", {})
            expanded = await tools.call(
                _RUN, "desktop_look", {"expand": _region_ref(looked.text, "Mailboxes")}
            )
            refresh = _region_ref(expanded.text, "Refresh")
            driver.status = "Inbox (3)"
            if secure:
                driver.refresh_secure = True
            else:
                driver.refresh_enabled = False
            diff = await tools.call(_RUN, "desktop_look", {})
            assert "# changed since your previous look" in diff.text
            acted = await tools.call(
                _RUN, "desktop_act", {"steps": [{"action": "click", "ref": refresh}]}
            )
            assert acted.is_error
            assert driver.applied == []
        finally:
            await service.close()

    asyncio.run(scenario(secure=False))
    asyncio.run(scenario(secure=True))
