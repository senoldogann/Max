"""Structured JSON logging to stdout and a rotated log file.

Log values go in fields, never interpolated into the message and never
secrets: ``logger.info("run_started", extra={"run_id": run_id})``.
"""

import json
import logging
import os
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path

LOG_FILE_NAME = "maxd.log"
ROTATION_WHEN = "midnight"
ROTATION_BACKUP_COUNT = 14
LOG_DIR_MODE = 0o700
LOG_FILE_MODE = 0o600
#: The MCP SDK's HTTP client logger, kept to critical lines only.
MCP_CLIENT_LOGGER = "mcp.client.streamable_http"
_REDACTED = "[redacted]"
_SECRET_MARKERS = ("token", "authorization", "key", "secret", "password")

_RESERVED = frozenset(
    {
        "args",
        "asctime",
        "created",
        "exc_info",
        "exc_text",
        "filename",
        "funcName",
        "levelname",
        "levelno",
        "lineno",
        "message",
        "module",
        "msecs",
        "msg",
        "name",
        "pathname",
        "process",
        "processName",
        "relativeCreated",
        "stack_info",
        "taskName",
        "thread",
        "threadName",
    }
)


def _is_secret_field(name: str) -> bool:
    lowered = name.lower()
    return any(marker in lowered for marker in _SECRET_MARKERS)


def redact_secret_fields(payload: dict[str, object]) -> dict[str, object]:
    """Replace the values of secret-looking fields with ``"[redacted]"``."""
    return {key: _REDACTED if _is_secret_field(key) else value for key, value in payload.items()}


@dataclass(frozen=True, slots=True)
class LogFileConfig:
    """Where and how the log file rotates."""

    path: Path
    when: str
    backup_count: int


def log_file_config(log_dir: Path) -> LogFileConfig:
    """Compute the rotated log file configuration for ``log_dir``."""
    return LogFileConfig(
        path=log_dir / LOG_FILE_NAME,
        when=ROTATION_WHEN,
        backup_count=ROTATION_BACKUP_COUNT,
    )


class JsonFormatter(logging.Formatter):
    """Render each log record as one JSON object."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname.lower(),
            "logger": record.name,
            "message": record.getMessage(),
        }
        for key, value in record.__dict__.items():
            if key not in _RESERVED and not key.startswith("_"):
                payload[key] = value
        if record.exc_info is not None:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(redact_secret_fields(payload), default=str)


def configure_logging(level: int, log_dir: Path) -> None:
    """Send structured JSON log lines to stdout and a rotated file in ``log_dir``."""
    config = log_file_config(log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(log_dir, LOG_DIR_MODE)
    config.path.touch(exist_ok=True)
    os.chmod(config.path, LOG_FILE_MODE)
    stdout_handler = logging.StreamHandler(sys.stdout)
    stdout_handler.setFormatter(JsonFormatter())
    file_handler = TimedRotatingFileHandler(
        config.path, when=config.when, backupCount=config.backup_count
    )
    file_handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers = [stdout_handler, file_handler]
    root.setLevel(level)
    # The MCP SDK logs every session close and request type at info, several
    # lines per tool call. Its warnings and errors still come through.
    logging.getLogger("mcp").setLevel(max(level, logging.WARNING))
    # The one MCP client maxd runs is Kiwi.com's flight search (task 616).
    # On an answer it cannot parse, the SDK's client logs the provider's raw
    # text; maxd's own Kiwi.com lines log the failure by type instead.
    logging.getLogger(MCP_CLIENT_LOGGER).setLevel(logging.CRITICAL)
