"""The shared problem-report fixture: one JSON file both sides parse.

The Swift report tests decode the same file into `ProblemReport`, so
the client's report shape and the engine's cannot drift apart.
"""

from pathlib import Path

from maxd.problem_reports import parse_report

FIXTURE = (
    Path(__file__).parents[3]
    / "apps"
    / "MaxKit"
    / "Tests"
    / "MaxKitTests"
    / "Fixtures"
    / "problem-report.json"
)


def test_shared_fixture_parses_as_a_problem_report() -> None:
    report = parse_report(bytearray(FIXTURE.read_bytes()))
    assert str(report.body.id) == "123e4567-e89b-42d3-a456-426614174000"
    assert report.body.platform == "ios"
    assert report.body.connection == "lost"
    assert report.body.screen == "chat"
    assert len(report.body.events) == 2
    assert len(report.body.previous_session_events) == 1
    assert report.screenshot is not None
    assert report.screenshot.startswith(b"\xff\xd8\xff")
