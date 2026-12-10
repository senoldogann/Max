"""JSON log lines carry values in fields."""

import json
import logging
from typing import cast

from maxd.json_logging import JsonFormatter


def test_json_formatter_fields() -> None:
    record = logging.LogRecord(
        name="maxd.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="maxd_starting",
        args=(),
        exc_info=None,
    )
    record.__dict__["port"] = 8770

    payload = cast(dict[str, object], json.loads(JsonFormatter().format(record)))

    assert payload["level"] == "info"
    assert payload["logger"] == "maxd.test"
    assert payload["message"] == "maxd_starting"
    assert payload["port"] == 8770
    assert "timestamp" in payload
