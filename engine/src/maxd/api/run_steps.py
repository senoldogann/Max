"""Read-only, device-authenticated Activity detail."""

from pathlib import Path

from fastapi import APIRouter, HTTPException

from maxd.store.run_steps import RunSteps, read_run_steps


def register_run_steps(router: APIRouter, database_path: Path) -> None:
    """Register the additive API 3 endpoint on the protected router."""

    @router.get(
        "/v1/runs/{run_id}/steps",
        responses={404: {"description": "Run not found."}},
        openapi_extra={"x-max-optional": True},
    )
    def run_steps(run_id: str) -> RunSteps:
        """Return the owner's run state and its stored, display-safe timeline."""
        snapshot = read_run_steps(database_path, run_id)
        if snapshot is None:
            raise HTTPException(status_code=404, detail="run not found")
        return snapshot
