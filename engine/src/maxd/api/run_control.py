"""The kill switch: list the runs in flight, stop one, or stop them all.

The routes are what the Mac menu bar item reads and calls: ``GET
/v1/runs/active`` for the status line, ``POST /v1/runs/{run_id}/stop`` for one
run and ``POST /v1/runs/stop`` for the "Stop everything" button.
"""

from fastapi import APIRouter, HTTPException, Response, status
from pydantic import BaseModel

from maxd.api.run_launch import RunLauncher
from maxd.store import RunStore


class ActiveRunOut(BaseModel):
    """One run that has not reached a terminal status yet."""

    id: str
    conversation_id: str
    schedule_id: str | None
    created_at: str


class StoppedRunsOut(BaseModel):
    """The runs a stop-everything call ended, in the order they were stopped."""

    stopped: list[str]


STOP_MESSAGE = "The owner stopped this run."
"""The reason recorded on a run the owner stopped by hand."""


def _active_runs(run_store: RunStore) -> list[ActiveRunOut]:
    """Every queued or running run, oldest first."""
    return [
        ActiveRunOut(
            id=run.id,
            conversation_id=run.conversation_id,
            schedule_id=run.schedule_id,
            created_at=run.created_at,
        )
        for run in run_store.list_in_flight()
    ]


def register_run_control(router: APIRouter, launcher: RunLauncher, run_store: RunStore) -> None:
    """Register the kill switch routes on the protected router."""

    @router.get("/v1/runs/active")
    def list_active_runs() -> list[ActiveRunOut]:
        return _active_runs(run_store)

    @router.post(
        "/v1/runs/stop",
        responses={
            200: {
                "model": StoppedRunsOut,
                "description": (
                    "Every run that was in flight is stopped. An empty list "
                    "means nothing was running, which is not an error."
                ),
            }
        },
    )
    async def stop_all_runs() -> StoppedRunsOut:
        return StoppedRunsOut(stopped=await launcher.stop_all(STOP_MESSAGE))

    @router.post(
        "/v1/runs/{run_id}/stop",
        status_code=status.HTTP_204_NO_CONTENT,
        responses={
            204: {"description": "The run stopped; no body."},
            404: {"description": "No run has this id."},
            409: {"description": "The run had already finished."},
        },
    )
    async def stop_run(run_id: str) -> Response:
        outcome = await launcher.stop(run_id, STOP_MESSAGE)
        if outcome == "missing":
            raise HTTPException(status_code=404, detail="run not found")
        if outcome == "not_running":
            raise HTTPException(status_code=409, detail="run is not running")
        return Response(status_code=status.HTTP_204_NO_CONTENT)
