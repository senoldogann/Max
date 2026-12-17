"""Task 838: typed MetricKit summaries and chat-open timing, behind ``report_metrics``."""

import json
import subprocess
from pathlib import Path

import pytest

from maxd.api.routes import VERSION_FEATURES
from maxd.problem_reports import InvalidReport, ReportSubmission, parse_report
from support import api_compat_baseline as _b

_REPO = Path(__file__).parents[3]
_FIXTURE = _REPO / "apps/MaxKit/Tests/MaxKitTests/Fixtures/problem-report.json"


def _report(**changes: object) -> ReportSubmission:
    body = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    body.update(changes)
    return parse_report(bytearray(json.dumps(body).encode()))


def test_report_metrics_feature_is_listed() -> None:
    assert "report_metrics" in VERSION_FEATURES


def test_report_accepts_typed_app_metrics_and_chat_open_timing() -> None:
    report = _report(
        app_metrics=[
            {
                "kind": "metric",
                "period_start": "2026-12-10T19:00:00.000Z",
                "period_end": "2026-12-11T04:00:00.000Z",
                "launch_ms_mean": 420.5,
                "hang_ms_total": 160,
                "cpu_s": 2.5,
                "peak_memory_mb": 180.25,
                "crash_count": 0,
                "hang_count": 1,
                "cpu_exception_count": None,
                "disk_write_exception_count": 2,
            },
            {
                "kind": "diagnostic",
                "at": "2026-12-11T04:30:00.000Z",
                "diagnostic": "crash",
                "exception_type": "EXC_BAD_ACCESS",
                "exception_code": "1",
                "signal": "SIGSEGV",
                "termination_reason": "Namespace SIGNAL",
            },
        ],
        events=[
            {
                "at": "2026-12-11T04:59:59.000Z",
                "kind": "timing",
                "name": "chat_open",
                "ms": 180.0,
                "message_count": 42,
            }
        ],
    )
    body = report.body
    assert body.app_metrics is not None
    assert [item.kind for item in body.app_metrics] == ["metric", "diagnostic"]
    timing = body.events[-1].model_dump()
    assert timing["kind"] == "timing"
    assert timing["name"] == "chat_open"
    assert timing["message_count"] == 42


@pytest.mark.parametrize(
    "changes",
    [
        {
            "app_metrics": [
                {
                    "kind": "metric",
                    "period_start": "2026-12-11T04:00:00.000Z",
                    "period_end": "2026-12-11T05:00:00.000Z",
                    "cpu_s": -1,
                }
            ]
        },
        {
            "app_metrics": [
                {
                    "kind": "diagnostic",
                    "at": "2026-12-11T04:30:00.000Z",
                    "diagnostic": "crash",
                    "signal": "x" * 201,
                }
            ]
        },
        {
            "app_metrics": [
                {
                    "kind": "diagnostic",
                    "at": "2026-12-11T04:30:00.000Z",
                    "diagnostic": "crash",
                    "call_stack": "private",
                }
            ]
        },
        {
            "events": [
                {
                    "at": "2026-12-11T04:59:59.000Z",
                    "kind": "timing",
                    "name": "chat_open",
                    "ms": -1,
                    "message_count": 1,
                }
            ]
        },
        {
            "events": [
                {
                    "at": "2026-12-11T04:59:59.000Z",
                    "kind": "timing",
                    "name": "other",
                    "ms": 1,
                    "message_count": 1,
                }
            ]
        },
    ],
)
def test_report_refuses_bad_metrics_and_timing(changes: dict[str, object]) -> None:
    with pytest.raises(InvalidReport):
        _report(**changes)


def test_report_refuses_more_than_seven_app_metrics() -> None:
    metric = {
        "kind": "metric",
        "period_start": "2026-12-11T04:00:00.000Z",
        "period_end": "2026-12-11T05:00:00.000Z",
    }
    with pytest.raises(InvalidReport):
        _report(app_metrics=[metric] * 8)


def test_stable_app_report_still_validates_on_the_new_engine() -> None:
    """The newest stable app's own report fixture parses on this engine.

    Nothing is asserted absent on the stable side: once a stable build
    ships app_metrics or timing, its fixture may carry them (rule 8622,
    found when stable-20261217 broke such a test on main).
    """
    tag = _b.newest_stable_tag()
    shown = subprocess.run(
        ["git", "show", f"{tag}:apps/MaxKit/Tests/MaxKitTests/Fixtures/problem-report.json"],
        cwd=_REPO,
        capture_output=True,
        text=True,
        check=True,
    )
    stable = parse_report(bytearray(shown.stdout.encode()))
    assert stable.body.events
