"""Console entry point: run maxd on 127.0.0.1:8770."""

import logging

import uvicorn

from maxd.api import create_app
from maxd.json_logging import configure_logging
from maxd.settings import Settings

logger = logging.getLogger(__name__)


def main() -> None:
    """Run the engine daemon."""
    configure_logging()
    settings = Settings.from_env()
    logger.info(
        "maxd_starting",
        extra={"host": settings.host, "port": settings.port},
    )
    uvicorn.run(
        create_app(settings, None),
        host=settings.host,
        port=settings.port,
        log_config=None,
    )
