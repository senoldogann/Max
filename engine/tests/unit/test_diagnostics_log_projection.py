"""Task 658: never copy a diagnostic JSON line straight into an export."""

from maxd.diagnostics.log_projection import project_sink_line

RUN = "9d678597abfb4dfb90113a0c11af3d9b"
AT = "2026-12-15T05:10:00Z"


def test_file_rows_do_not_get_to_supply_arbitrary_strings() -> None:
    projected = project_sink_line(
        {
            "at": AT,
            "kind": "tool_step",
            "run_id": RUN,
            "tool": "private_tool",
            "outcome": "error",
            "duration_ms": 3.0,
            "code": "transient",
            "payload": "/Users/private",
        },
        frozenset(),
        frozenset({"web_search"}),
    )
    assert projected is not None
    assert projected == {
        "at": "2026-12-15T05:10:00+00:00",
        "kind": "tool_step",
        "run_id": RUN,
        "tool": "external",
        "outcome": "error",
        "duration_ms": 3.0,
        "code": "transient",
        "model_gap_ms": None,
        "ttft_ms": None,
    }


def test_a_tool_step_error_code_survives_projection() -> None:
    projected = project_sink_line(
        {
            "at": AT,
            "kind": "tool_step",
            "run_id": RUN,
            "tool": "web_search",
            "outcome": "error",
            "duration_ms": 3.0,
            "code": "bot_check",
        },
        frozenset(),
        frozenset({"web_search"}),
    )
    assert projected is not None
    assert projected["code"] == "bot_check"


def test_invalid_known_values_and_unknown_kinds_do_not_cross_the_export_boundary() -> None:
    assert project_sink_line({"kind": "unknown", "at": AT}, frozenset(), frozenset()) is None
    assert (
        project_sink_line(
            {
                "at": AT,
                "kind": "run_finalized",
                "run_id": RUN,
                "status": "/Users/private",
                "duration_ms": 1.0,
                "code": None,
            },
            frozenset(),
            frozenset(),
        )
        is None
    )
