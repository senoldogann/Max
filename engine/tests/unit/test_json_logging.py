"""JSON log lines carry values in fields."""

import json
import logging
from pathlib import Path
from typing import cast

from maxd.json_logging import JsonFormatter, log_file_config, redact_secret_fields


def _record_with_fields(fields: dict[str, object]) -> logging.LogRecord:
    record = logging.LogRecord(
        name="maxd.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="maxd_starting",
        args=(),
        exc_info=None,
    )
    record.__dict__.update(fields)
    return record


def test_json_formatter_fields() -> None:
    record = _record_with_fields({"port": 8770})

    payload = cast(dict[str, object], json.loads(JsonFormatter().format(record)))

    assert payload["level"] == "info"
    assert payload["logger"] == "maxd.test"
    assert payload["message"] == "maxd_starting"
    assert payload["port"] == 8770
    assert "timestamp" in payload


def test_redact_secret_fields() -> None:
    payload = redact_secret_fields(
        {
            "run_id": "r1",
            "api_key": "shh",
            "Authorization": "Bearer x",
            "password": "hunter2",
            "access_token": "tok",
            "client_secret": "s3cr3t",
            "count": 3,
        }
    )

    assert payload["run_id"] == "r1"
    assert payload["count"] == 3
    assert payload["api_key"] == "[redacted]"
    assert payload["Authorization"] == "[redacted]"
    assert payload["password"] == "[redacted]"
    assert payload["access_token"] == "[redacted]"
    assert payload["client_secret"] == "[redacted]"


def test_json_formatter_redacts_secret_fields() -> None:
    record = _record_with_fields({"api_key": "shh", "run_id": "r1"})

    payload = cast(dict[str, object], json.loads(JsonFormatter().format(record)))

    assert payload["api_key"] == "[redacted]"
    assert payload["run_id"] == "r1"


def test_log_file_config(tmp_path: Path) -> None:
    config = log_file_config(tmp_path)

    assert config.path == tmp_path / "maxd.log"
    assert config.when == "midnight"
    assert config.backup_count == 14
