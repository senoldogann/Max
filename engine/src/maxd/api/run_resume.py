"""The resume route for a cut-off run (task 333)."""

from typing import cast

from fastapi import APIRouter, HTTPException

from maxd.api.not_started import not_started
from maxd.api.responses import ChatRunState, CreatedRun
from maxd.api.run_launch import RunLauncher
from maxd.engine_closing import EngineClosing
from maxd.store import RunStore


def register_run_resume(protected: APIRouter, launcher: RunLauncher) -> None:
    """Register ``POST /v1/runs/{run_id}/resume`` on the protected router."""

    @protected.post("/v1/runs/{run_id}/resume", status_code=201)
    async def resume_run(run_id: str) -> CreatedRun:
        try:
            outcome, new_run_id = launcher.resume_run(run_id)
        except EngineClosing as error:
            raise not_started(error) from None
        if outcome == "unknown":
            raise HTTPException(status_code=404, detail="run not found")
        if outcome == "provider_mismatch":
            raise HTTPException(
                status_code=409,
                detail="This run needs a different provider than Max is configured for.",
            )
        if outcome == "provider_unsupported":
            raise HTTPException(
                status_code=409, detail="Resuming a run is not available with OpenCode Go."
            )
        if outcome != "created" or new_run_id is None:
            raise HTTPException(status_code=409, detail="This run cannot be resumed.")
        run = RunStore(launcher.settings.database_path).get_run(new_run_id)
        state = cast(ChatRunState, run.status) if run else None
        return CreatedRun(run_id=new_run_id, run_state=state)
