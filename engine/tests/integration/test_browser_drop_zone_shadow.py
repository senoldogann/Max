"""A drop zone inside a shadow root: the drop must be confirmed, not unconfirmed."""

import asyncio
import re
from pathlib import Path

from maxd.agent.tools.browser import BrowserTools
from maxd.agent.tools.browser_files import BrowserFileTools
from support.browser_verify import make_service, open_page, wait_pending
from support.policy_fixture import PolicyFixture

_SHADOW_PAGE = """<!doctype html><title>Shadow</title>
<div id="dropped">nothing dropped</div>
<div id="host"></div>
<script>
const root = document.getElementById('host').attachShadow({mode: 'open'});
const zone = document.createElement('div');
zone.setAttribute('role', 'button');
zone.setAttribute('aria-label', 'Drop files here');
zone.textContent = 'Drop files here';
zone.ondragover = (event) => event.preventDefault();
zone.ondrop = (event) => {
  document.getElementById('dropped').textContent =
    [...event.dataTransfer.files].map((f) => f.name + ':' + f.size).join(',');
};
root.appendChild(zone);
</script>"""


def _ref(view: str, role: str, name: str) -> str:
    match = re.search(rf'- {role} "{re.escape(name)}"[^\n]*?\[ref=((?:f\d+)?e\d+)\]', view)
    assert match is not None, view
    return match.group(1)


def test_a_drop_on_a_zone_inside_a_shadow_root_is_confirmed(tmp_path: Path) -> None:
    """Found in the PR #472 review (reports/review-472.md, F1): the drop events
    were not composed, so the record's window listener never saw a drop into a
    shadow root and a drop the page received read as unconfirmed."""

    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 5)
        service = make_service(tmp_path)
        tools = BrowserTools(service, fixture.gate)
        files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
        run = fixture.run("ask_risky")
        notes = tmp_path / "Documents" / "notes.txt"
        notes.parent.mkdir()
        notes.write_text("owner's own notes")
        page = tmp_path / "shadow.html"
        page.write_text(_SHADOW_PAGE)
        try:
            view = await open_page(service, run, page)
            zone = _ref(view, "button", "Drop files here")
            asking = asyncio.create_task(
                files.upload(run, {"files": [str(notes)], "ref": zone, "drop": True})
            )
            approval = await wait_pending(fixture)
            assert fixture.broker.decide(approval.id, True, fixture.device_id, None) is not None
            dropped = await asking
            assert not dropped.is_error, dropped.text
            assert dropped.text.startswith("Max dropped")
            assert "notes.txt:17" in (await tools.look(run, {})).text
        finally:
            await service.close()

    asyncio.run(run())
