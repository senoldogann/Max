"""Measure the response fields task 530 re-baselines, once.

Usage, from ``engine/``: ``uv run python scripts/generate_rebaselined_fields.py``.

Compares the newest stable tag's ``engine/openapi.json`` with this
checkout's and writes every response field that reads "became required"
to ``engine/tests/support/api_compat_rebaselined.json``. Run it only to
re-baseline onto a new unstamped tag, after checking that the tag's own
models regenerated with ``ResponseModel``'s setting give the same fields
(docs/architecture/design-gate-defaulted-fields.md): the gate excuses
every listed field, so measuring against a HEAD that already makes an
omitted field required would hide that break. It refuses a tag the file
already records, and a stamped tag.
"""

import json
import sys
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent
# The gate lives with the tests, which pytest puts on the path the same way.
sys.path.insert(0, str(ENGINE / "tests"))

from maxd.json_types import JsonValue  # noqa: E402
from support import api_compat_baseline as _b  # noqa: E402
from support import api_compat_rebaseline as _rb  # noqa: E402
from support.api_compat_sent import marks_sent  # noqa: E402


def main() -> None:
    """Measure against the newest stable tag and write the list."""
    tag = _b.newest_stable_tag()
    baseline, _api = _b.baseline(tag)
    if marks_sent(baseline):
        raise SystemExit(f"{tag} carries the stamp; delete the list instead (task 530)")
    path = _b.REPO / _rb.REBASELINED_PATH
    if path.exists() and _rb.read().tag == tag:
        raise SystemExit(f"{_rb.REBASELINED_PATH} is already measured against {tag}")
    parsed: JsonValue = json.loads((_b.REPO / "engine/openapi.json").read_text(encoding="utf-8"))
    assert isinstance(parsed, dict)
    fields = _rb.measure(baseline, parsed, _b.open_fields(tag))
    path.write_text(_rb.render(tag, fields), encoding="utf-8")
    print(f"wrote {len(fields)} fields measured against {tag} to {path}")


if __name__ == "__main__":
    main()
