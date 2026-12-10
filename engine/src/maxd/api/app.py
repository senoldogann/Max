"""FastAPI application factory."""

import logging

from fastapi import APIRouter, Depends, FastAPI

from maxd import __version__
from maxd.api.auth import require_device_token
from maxd.settings import Settings
from maxd.store import DeviceTokenStore

logger = logging.getLogger(__name__)

API_VERSION = 1


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create the engine API app.

    Add every route except ``GET /v1/health`` to the protected router so the
    device-token dependency always applies.
    """
    resolved = Settings.from_env() if settings is None else settings
    token_store = DeviceTokenStore(resolved.database_path)
    token_store.initialize()

    app = FastAPI(
        title="Max engine",
        version=__version__,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.settings = resolved
    app.state.token_store = token_store

    @app.get("/v1/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    protected = APIRouter(dependencies=[Depends(require_device_token)])

    @protected.get("/v1/version")
    def version() -> dict[str, int | str]:
        return {"api_version": API_VERSION, "engine_version": __version__}

    app.include_router(protected)
    logger.info("app_created", extra={"data_dir": str(resolved.data_dir)})
    return app
